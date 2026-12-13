from __future__ import annotations

import logging
import math
import queue
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from largebande.config import Config, ModeIqHackrf
from largebande.mesures import Balayage, BlocIq, Capacites, decoder_cs8
from largebande.recepteurs.base import IqIndisponible, Plages, Recepteur

HACKRF_FREQ_MIN_HZ = 1_000_000.0
HACKRF_FREQ_MAX_HZ = 6_000_000_000.0
HACKRF_DEBIT_MAX_HZ = 20_000_000.0
HACKRF_DEBIT_MIN_CONSEILLE_HZ = 8_000_000.0
LARGEUR_BIN_MIN_HZ = 2445.0
LARGEUR_BIN_MAX_HZ = 5_000_000.0
PLAGES_MAX = 10
DELAI_PREMIER_BALAYAGE_S = 8.0
DELAI_BALAYAGE_S = 3.0
BALAYAGES_EN_ATTENTE = 4
DELAI_ARRET_S = 3.0
ECHANTILLONS_JETES_IQ = 200_000
DELAI_IQ_S = 6.0
ECART_HORODATAGE_MAX_MS = 5000.0
OCTETS_LECTURE = 1 << 16
SANS_FENETRE = 0x08000000 if sys.platform == "win32" else 0

journal = logging.getLogger("largebande.hackrf")


class OutilIntrouvable(FileNotFoundError):
    pass


@dataclass(frozen=True)
class LigneSweep:
    t_s: float
    bas_hz: float
    haut_hz: float
    largeur_bin_hz: float
    nombre_echantillons: int
    niveaux_db: tuple[float, ...]

    def frequences(self) -> np.ndarray:
        return self.bas_hz + (np.arange(len(self.niveaux_db)) + 0.5) * self.largeur_bin_hz


def lire_instant(date: str, heure: str) -> float:
    try:
        return datetime.strptime(f"{date.strip()} {heure.strip()}", "%Y-%m-%d %H:%M:%S.%f").timestamp()
    except ValueError:
        return time.time()


def analyser_ligne(texte: str) -> LigneSweep | None:
    champs = [champ.strip() for champ in texte.strip().split(",")]
    if len(champs) < 7:
        return None
    try:
        bas = float(champs[2])
        haut = float(champs[3])
        largeur = float(champs[4])
        nombre = int(float(champs[5]))
        niveaux = tuple(float(valeur) for valeur in champs[6:] if valeur)
    except ValueError:
        return None
    if largeur <= 0 or haut <= bas or not niveaux or not all(math.isfinite(v) for v in niveaux):
        return None
    return LigneSweep(lire_instant(champs[0], champs[1]), bas, haut, largeur, nombre, niveaux)


class AssembleurBalayages:
    def __init__(self) -> None:
        self._lignes: dict[float, LigneSweep] = {}
        self._debut_s: float | None = None

    def ajouter(self, ligne: LigneSweep) -> Balayage | None:
        complet = None
        if ligne.bas_hz in self._lignes:
            complet = self.vider()
        if not self._lignes:
            self._debut_s = ligne.t_s
        self._lignes[ligne.bas_hz] = ligne
        return complet

    def vider(self) -> Balayage | None:
        if not self._lignes:
            return None
        lignes = [self._lignes[cle] for cle in sorted(self._lignes)]
        frequences = np.concatenate([ligne.frequences() for ligne in lignes])
        niveaux = np.concatenate([np.asarray(ligne.niveaux_db) for ligne in lignes])
        ordre = np.argsort(frequences, kind="stable")
        balayage = Balayage(self._debut_s * 1000.0, frequences[ordre], niveaux[ordre], lignes[0].largeur_bin_hz)
        self._lignes = {}
        return balayage


def assembler_texte(lignes_texte) -> list[Balayage]:
    assembleur = AssembleurBalayages()
    balayages = []
    for texte in lignes_texte:
        ligne = analyser_ligne(texte)
        if ligne is None:
            continue
        complet = assembleur.ajouter(ligne)
        if complet is not None:
            balayages.append(complet)
    dernier = assembleur.vider()
    if dernier is not None:
        balayages.append(dernier)
    return balayages


def garder_plages(balayage: Balayage, plages: Plages) -> Balayage:
    masque = np.zeros(len(balayage.frequences_hz), dtype=bool)
    for bas, haut in plages:
        masque |= (balayage.frequences_hz >= bas) & (balayage.frequences_hz <= haut)
    return Balayage(balayage.t_ms, balayage.frequences_hz[masque], balayage.niveaux_db[masque], balayage.rbw_hz)


def trouver_outil(nom: str, dossier: str) -> str:
    if dossier:
        for candidat in (Path(dossier) / nom, Path(dossier) / f"{nom}.exe"):
            if candidat.exists():
                return str(candidat)
    chemin = shutil.which(nom)
    if chemin is None:
        raise OutilIntrouvable(
            f"{nom} introuvable. Windows : dézipper la version HackRF et passer --dossier-hackrf C:\\chemin\\vers\\bin ; "
            f"Linux : sudo apt install hackrf ; macOS : brew install hackrf")
    return chemin


def plages_en_mhz(plages: Plages) -> list[tuple[int, int]]:
    return [(int(math.floor(bas / 1e6)), int(math.ceil(haut / 1e6))) for bas, haut in plages][:PLAGES_MAX]


def plages_demandees(plages: Plages, plage_unique: bool) -> Plages:
    if not plage_unique or len(plages) < 2:
        return plages
    return ((min(bas for bas, _ in plages), max(haut for _, haut in plages)),)


def commande_sweep(executable: str, plages: Plages, config: Config) -> list[str]:
    largeur = min(max(config.largeur_bin_hz, LARGEUR_BIN_MIN_HZ), LARGEUR_BIN_MAX_HZ)
    commande = [executable]
    for bas, haut in plages_en_mhz(plages_demandees(plages, config.hackrf_plage_unique)):
        commande += ["-f", f"{bas}:{haut}"]
    commande += ["-w", str(int(largeur)), "-l", str(config.hackrf_lna_db), "-g", str(config.hackrf_vga_db),
                 "-a", "1" if config.hackrf_ampli else "0"]
    if config.numero_serie_hackrf:
        commande += ["-d", config.numero_serie_hackrf]
    return commande


def commande_transfer(executable: str, centre_hz: float, debit_hz: float, nombre: int, config: Config) -> list[str]:
    commande = [executable, "-r", "-", "-f", str(int(centre_hz)), "-s", str(int(debit_hz)),
                "-n", str(int(nombre)), "-l", str(config.hackrf_lna_db), "-g", str(config.hackrf_vga_db),
                "-a", "1" if config.hackrf_ampli else "0"]
    if config.numero_serie_hackrf:
        commande += ["-d", config.numero_serie_hackrf]
    return commande


class ProcessusSweep:
    def __init__(self, commande: list[str]) -> None:
        self.commande = commande
        self.balayages: queue.Queue[Balayage] = queue.Queue(maxsize=BALAYAGES_EN_ATTENTE)
        self.erreurs: list[str] = []
        self._processus = subprocess.Popen(commande, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                           bufsize=1, creationflags=SANS_FENETRE)
        self._lecteur = threading.Thread(target=self._lire, name="hackrf_sweep", daemon=True)
        self._lecteur.start()
        threading.Thread(target=self._lire_erreurs, name="hackrf_sweep-err", daemon=True).start()

    def _lire(self) -> None:
        assembleur = AssembleurBalayages()
        for texte in self._processus.stdout:
            ligne = analyser_ligne(texte)
            if ligne is None:
                continue
            complet = assembleur.ajouter(ligne)
            if complet is None:
                continue
            if self.balayages.full():
                try:
                    self.balayages.get_nowait()
                except queue.Empty:
                    pass
            self.balayages.put(complet)

    def _lire_erreurs(self) -> None:
        for texte in self._processus.stderr:
            texte = texte.strip()
            if texte:
                self.erreurs = (self.erreurs + [texte])[-20:]
                journal.debug("hackrf_sweep : %s", texte)

    def est_vivant(self) -> bool:
        return self._processus.poll() is None

    def prendre(self, delai_s: float) -> Balayage:
        try:
            return self.balayages.get(timeout=delai_s)
        except queue.Empty:
            etat = "arrêté" if not self.est_vivant() else "muet"
            detail = " | ".join(self.erreurs[-3:]) or "aucun message"
            raise ConnectionError(f"hackrf_sweep {etat} ({detail})") from None

    def arreter(self) -> None:
        if self._processus.poll() is None:
            self._processus.terminate()
            try:
                self._processus.wait(timeout=DELAI_ARRET_S)
            except subprocess.TimeoutExpired:
                self._processus.kill()
                self._processus.wait(timeout=DELAI_ARRET_S)


class CaptureTransfer:
    def __init__(self, executable: str, config: Config) -> None:
        self.executable = executable
        self.config = config

    def capturer(self, centre_hz: float, debit_hz: float, nombre: int) -> BlocIq:
        total = nombre + ECHANTILLONS_JETES_IQ
        commande = commande_transfer(self.executable, centre_hz, debit_hz, total, self.config)
        debut_ms = time.time() * 1000.0
        resultat = subprocess.run(commande, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=DELAI_IQ_S,
                                  creationflags=SANS_FENETRE)
        octets = resultat.stdout
        if len(octets) < 2 * total:
            message = resultat.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["rien"]
            raise ConnectionError(f"hackrf_transfer : {len(octets) // 2} échantillons sur {total} ({message[0]})")
        utiles = decoder_cs8(octets[2 * ECHANTILLONS_JETES_IQ: 2 * total])
        t_ms = debut_ms + ECHANTILLONS_JETES_IQ / debit_hz * 1000.0
        return BlocIq(t_ms, centre_hz, debit_hz, utiles)

    def fermer(self) -> None:
        return None


class CaptureSoapy:
    def __init__(self, config: Config) -> None:
        import SoapySDR

        self._soapy = SoapySDR
        arguments = {"driver": "hackrf"}
        if config.numero_serie_hackrf:
            arguments["serial"] = config.numero_serie_hackrf
        self._appareil = SoapySDR.Device(arguments)
        self._appareil.setGain(SoapySDR.SOAPY_SDR_RX, 0, "LNA", float(config.hackrf_lna_db))
        self._appareil.setGain(SoapySDR.SOAPY_SDR_RX, 0, "VGA", float(config.hackrf_vga_db))
        self._appareil.setGain(SoapySDR.SOAPY_SDR_RX, 0, "AMP", 14.0 if config.hackrf_ampli else 0.0)

    def capturer(self, centre_hz: float, debit_hz: float, nombre: int) -> BlocIq:
        soapy = self._soapy
        self._appareil.setSampleRate(soapy.SOAPY_SDR_RX, 0, debit_hz)
        self._appareil.setFrequency(soapy.SOAPY_SDR_RX, 0, centre_hz)
        flux = self._appareil.setupStream(soapy.SOAPY_SDR_RX, soapy.SOAPY_SDR_CF32)
        self._appareil.activateStream(flux)
        try:
            tampon = np.empty(OCTETS_LECTURE, dtype=np.complex64)
            jetes = 0
            while jetes < ECHANTILLONS_JETES_IQ:
                lus = self._appareil.readStream(flux, [tampon], len(tampon)).ret
                if lus <= 0:
                    raise ConnectionError(f"SoapySDR readStream : code {lus}")
                jetes += lus
            debut_ms = time.time() * 1000.0
            sortie = np.empty(nombre, dtype=np.complex64)
            remplis = 0
            while remplis < nombre:
                lus = self._appareil.readStream(flux, [sortie[remplis:]], nombre - remplis).ret
                if lus <= 0:
                    raise ConnectionError(f"SoapySDR readStream : code {lus}")
                remplis += lus
        finally:
            self._appareil.deactivateStream(flux)
            self._appareil.closeStream(flux)
        return BlocIq(debut_ms, centre_hz, debit_hz, sortie)

    def fermer(self) -> None:
        self._appareil = None


class RecepteurHackrf(Recepteur):
    def __init__(self, config: Config) -> None:
        self.config = config
        self._executable_sweep = trouver_outil("hackrf_sweep", config.dossier_hackrf)
        self._capture = self._ouvrir_capture()
        self.capacites = Capacites("hackrf", HACKRF_FREQ_MIN_HZ, HACKRF_FREQ_MAX_HZ, HACKRF_DEBIT_MAX_HZ,
                                   HACKRF_DEBIT_MAX_HZ, self._capture is not None, "cs8", config.cal_dbm)
        self._sweep: ProcessusSweep | None = None
        self._plages: Plages = ()

    def _ouvrir_capture(self):
        if self.config.mode_iq_hackrf is ModeIqHackrf.SOAPY:
            try:
                return CaptureSoapy(self.config)
            except Exception as erreur:
                journal.warning("SoapySDR indisponible (%s), repli sur hackrf_transfer", erreur)
        try:
            return CaptureTransfer(trouver_outil("hackrf_transfer", self.config.dossier_hackrf), self.config)
        except OutilIntrouvable as erreur:
            journal.warning("pas d'I/Q : %s", erreur)
            return None

    def balayer(self, plages: Plages) -> Balayage:
        premier = False
        if self._sweep is None or plages != self._plages or not self._sweep.est_vivant():
            self._arreter_sweep()
            commande = commande_sweep(self._executable_sweep, plages, self.config)
            journal.info("lancement : %s", " ".join(commande))
            self._sweep = ProcessusSweep(commande)
            self._plages = plages
            premier = True
        balayage = garder_plages(self._sweep.prendre(DELAI_PREMIER_BALAYAGE_S if premier else DELAI_BALAYAGE_S), plages)
        maintenant_ms = time.time() * 1000.0
        if abs(maintenant_ms - balayage.t_ms) <= ECART_HORODATAGE_MAX_MS:
            return balayage
        return Balayage(maintenant_ms, balayage.frequences_hz, balayage.niveaux_db, balayage.rbw_hz)

    def capturer_iq(self, centre_hz: float, debit_hz: float, nombre: int) -> BlocIq:
        if self._capture is None:
            raise IqIndisponible("ni hackrf_transfer ni SoapySDR")
        self._arreter_sweep()
        return self._capture.capturer(centre_hz, debit_hz, nombre)

    def _arreter_sweep(self) -> None:
        if self._sweep is not None:
            self._sweep.arreter()
            self._sweep = None

    def fermer(self) -> None:
        self._arreter_sweep()
        if self._capture is not None:
            self._capture.fermer()
