from __future__ import annotations

import os
import shutil
import socket
import struct
import subprocess
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from noeud.config import Config, TypeSource
from noeud.dsp import DECODEURS, decoder_cs8, decoder_cu8
from noeud.synthetique import Monde, construire_scenario

BRUIT_SYNTHETIQUE_DB = -45.0
RTLTCP_ENTETE_OCTETS = 12
RTLTCP_DELAI_S = 5.0
RTL_FREQ_MIN_HZ = 24_000_000
RTL_FREQ_MAX_HZ = 1_766_000_000
HACKRF_FREQ_MIN_HZ = 1_000_000
HACKRF_FREQ_MAX_HZ = 6_000_000_000
BIBLIOTHEQUES_HOMEBREW = "/opt/homebrew/lib:/usr/local/lib"


class CommandeRtlTcp:
    FREQUENCE = 0x01
    DEBIT = 0x02
    MODE_GAIN = 0x03
    GAIN = 0x04
    CORRECTION_PPM = 0x05
    AGC_RTL = 0x08


@dataclass(frozen=True)
class Capacites:
    nom_sdr: str
    freq_min_hz: int
    freq_max_hz: int
    debit_max_hz: int
    accordable: bool


class SourceEchantillons(ABC):
    debit_hz: float
    centre_hz: float
    capacites: Capacites

    @abstractmethod
    def accorder(self, centre_hz: float) -> None: ...

    @abstractmethod
    def lire(self, nombre: int) -> np.ndarray: ...

    def fermer(self) -> None:
        return None

    def instant_dernier_bloc_s(self) -> float | None:
        return None


class Cadenceur:
    def __init__(self, debit_hz: float, actif: bool) -> None:
        self.debit_hz = debit_hz
        self.actif = actif
        self._depart = time.monotonic()
        self._depart_horloge_s = time.time()
        self._lus = 0
        self.instant_dernier_bloc_s = self._depart_horloge_s

    def attendre(self, nombre: int) -> None:
        self.instant_dernier_bloc_s = self._depart_horloge_s + self._lus / self.debit_hz
        self._lus += nombre
        if not self.actif:
            return
        avance_s = self._lus / self.debit_hz - (time.monotonic() - self._depart)
        if avance_s > 0:
            time.sleep(avance_s)


class SourceSynthetique(SourceEchantillons):
    def __init__(self, config: Config) -> None:
        graine = config.graine if config.graine is not None else int(time.time())
        self.monde = Monde(construire_scenario(config.scenario, graine), BRUIT_SYNTHETIQUE_DB, graine)
        self.debit_hz = config.debit_hz
        self.centre_hz = config.scan_centre_hz
        self.capacites = Capacites("synthetique", RTL_FREQ_MIN_HZ, RTL_FREQ_MAX_HZ, int(config.debit_hz), True)
        self._cadenceur = Cadenceur(config.debit_hz, config.temps_reel)
        self._lus = 0

    def accorder(self, centre_hz: float) -> None:
        self.centre_hz = centre_hz

    def lire(self, nombre: int) -> np.ndarray:
        debut_s = self._lus / self.debit_hz
        bloc = self.monde.echantillons(debut_s, nombre, self.centre_hz, self.debit_hz)
        self._lus += nombre
        self._cadenceur.attendre(nombre)
        return bloc

    def instant_dernier_bloc_s(self) -> float | None:
        return self._cadenceur.instant_dernier_bloc_s


class SourceFichier(SourceEchantillons):
    def __init__(self, config: Config) -> None:
        chemin = Path(config.fichier)
        if config.format_fichier not in DECODEURS:
            raise ValueError(f"Format de fichier inconnu : {config.format_fichier}")
        self._octets = np.memmap(chemin, dtype=np.uint8, mode="r")
        self._decoder = DECODEURS[config.format_fichier]
        self._position = 0
        self._en_boucle = config.lecture_en_boucle
        self.debit_hz = config.debit_hz
        self.centre_hz = config.centre_fichier_hz
        self.capacites = Capacites(f"fichier-{config.format_fichier}", int(self.centre_hz - self.debit_hz / 2),
                                   int(self.centre_hz + self.debit_hz / 2), int(self.debit_hz), False)
        self._cadenceur = Cadenceur(config.debit_hz, config.temps_reel)

    def accorder(self, centre_hz: float) -> None:
        return None

    def lire(self, nombre: int) -> np.ndarray:
        voulus = 2 * nombre
        morceaux = []
        while voulus > 0:
            if self._position >= len(self._octets):
                if not self._en_boucle:
                    raise EOFError("Fin du fichier I/Q")
                self._position = 0
            morceau = self._octets[self._position : self._position + voulus]
            morceaux.append(np.asarray(morceau))
            self._position += len(morceau)
            voulus -= len(morceau)
        self._cadenceur.attendre(nombre)
        return self._decoder(np.concatenate(morceaux))

    def instant_dernier_bloc_s(self) -> float | None:
        return self._cadenceur.instant_dernier_bloc_s


class SourceRtlSdr(SourceEchantillons):
    def __init__(self, config: Config) -> None:
        if sys.platform == "darwin":
            os.environ.setdefault("DYLD_FALLBACK_LIBRARY_PATH", BIBLIOTHEQUES_HOMEBREW)
        from rtlsdr import RtlSdr

        self._sdr = RtlSdr(device_index=config.index_rtlsdr)
        self._sdr.sample_rate = config.debit_hz
        self._sdr.center_freq = config.scan_centre_hz
        if config.ppm:
            self._sdr.freq_correction = config.ppm
        self._sdr.set_agc_mode(False)
        self._sdr.gain = config.gain_db
        self.debit_hz = self._sdr.sample_rate
        self.centre_hz = config.scan_centre_hz
        self.capacites = Capacites("rtlsdr", RTL_FREQ_MIN_HZ, RTL_FREQ_MAX_HZ, 3_200_000, True)

    def accorder(self, centre_hz: float) -> None:
        if centre_hz != self.centre_hz:
            self._sdr.center_freq = centre_hz
            self.centre_hz = centre_hz

    def lire(self, nombre: int) -> np.ndarray:
        return decoder_cu8(bytes(self._sdr.read_bytes(2 * nombre)))

    def fermer(self) -> None:
        self._sdr.close()


class SourceRtlTcp(SourceEchantillons):
    def __init__(self, config: Config) -> None:
        self._prise = socket.create_connection((config.hote_rtltcp, config.port_rtltcp), timeout=RTLTCP_DELAI_S)
        entete = self._recevoir_exactement(RTLTCP_ENTETE_OCTETS)
        if entete[:4] != b"RTL0":
            raise ConnectionError("Le serveur ne parle pas rtl_tcp (en-tête RTL0 absent)")
        self.type_tuner, self.nombre_gains = struct.unpack(">II", entete[4:])
        self.debit_hz = config.debit_hz
        self.centre_hz = config.scan_centre_hz
        self._commander(CommandeRtlTcp.DEBIT, int(config.debit_hz))
        self._commander(CommandeRtlTcp.FREQUENCE, int(config.scan_centre_hz))
        self._commander(CommandeRtlTcp.CORRECTION_PPM, config.ppm & 0xFFFFFFFF)
        self._commander(CommandeRtlTcp.AGC_RTL, 0)
        self._commander(CommandeRtlTcp.MODE_GAIN, 1)
        self._commander(CommandeRtlTcp.GAIN, int(round(config.gain_db * 10)))
        self.capacites = Capacites("rtlsdr-tcp", RTL_FREQ_MIN_HZ, RTL_FREQ_MAX_HZ, 3_200_000, True)

    def _commander(self, commande: int, valeur: int) -> None:
        self._prise.sendall(struct.pack(">BI", commande, valeur))

    def _recevoir_exactement(self, nombre: int) -> bytes:
        tampon = bytearray(nombre)
        vue = memoryview(tampon)
        recus = 0
        while recus < nombre:
            lus = self._prise.recv_into(vue[recus:], nombre - recus)
            if lus == 0:
                raise ConnectionError("rtl_tcp a fermé la connexion")
            recus += lus
        return bytes(tampon)

    def accorder(self, centre_hz: float) -> None:
        if centre_hz != self.centre_hz:
            self._commander(CommandeRtlTcp.FREQUENCE, int(centre_hz))
            self.centre_hz = centre_hz

    def lire(self, nombre: int) -> np.ndarray:
        return decoder_cu8(self._recevoir_exactement(2 * nombre))

    def fermer(self) -> None:
        self._prise.close()


class SourceHackrf(SourceEchantillons):
    def __init__(self, config: Config) -> None:
        if shutil.which("hackrf_transfer") is None:
            raise FileNotFoundError("hackrf_transfer introuvable : brew install hackrf (ou apt install hackrf)")
        self._config = config
        self.debit_hz = config.debit_hz
        self.centre_hz = config.scan_centre_hz
        self.capacites = Capacites("hackrf", HACKRF_FREQ_MIN_HZ, HACKRF_FREQ_MAX_HZ, 20_000_000, True)
        self._processus: subprocess.Popen | None = None
        self._demarrer()

    def _demarrer(self) -> None:
        self.fermer()
        commande = [
            "hackrf_transfer", "-r", "-",
            "-f", str(int(self.centre_hz)),
            "-s", str(int(self.debit_hz)),
            "-l", str(self._config.hackrf_lna_db),
            "-g", str(self._config.hackrf_vga_db),
            "-a", "0",
        ]
        self._processus = subprocess.Popen(commande, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def accorder(self, centre_hz: float) -> None:
        if centre_hz != self.centre_hz:
            self.centre_hz = centre_hz
            self._demarrer()

    def lire(self, nombre: int) -> np.ndarray:
        octets = self._processus.stdout.read(2 * nombre)
        if len(octets) < 2 * nombre:
            raise ConnectionError("hackrf_transfer s'est arrêté")
        return decoder_cs8(octets)

    def fermer(self) -> None:
        if self._processus is not None:
            self._processus.terminate()
            self._processus.wait(timeout=2)
            self._processus = None


FABRIQUES = {
    TypeSource.SYNTHETIQUE: SourceSynthetique,
    TypeSource.FICHIER: SourceFichier,
    TypeSource.RTLSDR: SourceRtlSdr,
    TypeSource.RTLTCP: SourceRtlTcp,
    TypeSource.HACKRF: SourceHackrf,
}


def creer_source(config: Config) -> SourceEchantillons:
    return FABRIQUES[config.source](config)
