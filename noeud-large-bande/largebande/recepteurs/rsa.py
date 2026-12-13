from __future__ import annotations

import ctypes
import logging
import math
import os
import sys
import time
from ctypes import byref, c_bool, c_char, c_double, c_float, c_int
from pathlib import Path
from typing import Any

import numpy as np

from largebande.config import Config
from largebande.mesures import Balayage, BlocIq, Capacites
from largebande.recepteurs.base import Plages, Recepteur

RSA_FREQ_MIN_HZ = 9_000.0
RSA_FREQ_MAX_HZ = 6_200_000_000.0
RSA_BANDE_MAX_HZ = 40_000_000.0
RSA_DEBIT_IQ_MAX_HZ = 56_000_000.0
NOMBRE_MAX_APPAREILS = 20
LONGUEUR_NUMERO_SERIE = 100
LONGUEUR_TYPE = 20
LONGUEUR_INFO = 100
PAS_ATTENTE_MS = 100
ATTENTE_MAX_S = 3.0
FENETRE_KAISER = 0
UNITE_DBM = 0
TRACE_1 = 0
DOSSIER_WINDOWS = r"C:\Tektronix\RSA_API\lib\x64"
DOSSIERS_LINUX = ("/opt/tekrsa", "/usr/local/lib", "/usr/lib")
NOM_DLL = "RSA_API.dll"
NOM_SO = "libRSA_API.so"
NOM_CYUSB = "libcyusb_shared.so"
ATTENTES_SPECTRE = ("SPECTRUM_WaitForTraceReady", "SPECTRUM_WaitForDataReady")

journal = logging.getLogger("largebande.rsa")


class Spectrum_Settings(ctypes.Structure):
    _fields_ = [
        ("span", c_double),
        ("rbw", c_double),
        ("enableVBW", c_bool),
        ("vbw", c_double),
        ("traceLength", c_int),
        ("window", c_int),
        ("verticalUnit", c_int),
        ("actualStartFreq", c_double),
        ("actualStopFreq", c_double),
        ("actualFreqStepSize", c_double),
        ("actualRBW", c_double),
        ("actualVBW", c_double),
        ("actualNumIQSamples", c_int),
    ]


class ErreurRsa(RuntimeError):
    pass


def candidats_bibliotheque(dossier: str) -> list[Path]:
    nom = NOM_DLL if sys.platform == "win32" else NOM_SO
    dossiers = [dossier] if dossier else []
    dossiers += [os.environ.get("RSA_API_DIR", "")]
    dossiers += [DOSSIER_WINDOWS] if sys.platform == "win32" else list(DOSSIERS_LINUX)
    return [Path(d) / nom for d in dossiers if d]


def charger_bibliotheque(dossier: str) -> Any:
    if sys.platform == "darwin":
        raise ErreurRsa("Tektronix ne fournit pas d'API RSA pour macOS : utiliser un PC Windows ou Linux")
    essais = candidats_bibliotheque(dossier)
    for chemin in essais:
        if not chemin.exists():
            continue
        if sys.platform == "win32":
            os.add_dll_directory(str(chemin.parent))
            return ctypes.CDLL(str(chemin))
        cyusb = chemin.parent / NOM_CYUSB
        if cyusb.exists():
            ctypes.CDLL(str(cyusb), mode=ctypes.RTLD_GLOBAL)
        return ctypes.CDLL(str(chemin), mode=ctypes.RTLD_GLOBAL)
    raise ErreurRsa("API RSA introuvable. Cherché : " + ", ".join(str(c) for c in essais)
                    + ". Passer --dossier-rsa vers le dossier qui contient la DLL ou la .so")


def plan_pas(bas_hz: float, haut_hz: float, portee_hz: float) -> list[float]:
    nombre = max(int(math.ceil((haut_hz - bas_hz) / portee_hz)), 1)
    pas = (haut_hz - bas_hz) / nombre
    return [bas_hz + pas * (rang + 0.5) for rang in range(nombre)]


class ApiRsa:
    def __init__(self, bibliotheque: Any) -> None:
        self.bib = bibliotheque
        try:
            self.bib.DEVICE_GetErrorString.restype = ctypes.c_char_p
        except AttributeError:
            pass

    def verifier(self, code: int, fonction: str) -> None:
        if code == 0:
            return
        try:
            texte = self.bib.DEVICE_GetErrorString(code)
            texte = texte.decode(errors="replace") if isinstance(texte, bytes) else str(texte)
        except Exception:
            texte = "?"
        raise ErreurRsa(f"{fonction} : erreur {code} ({texte})")

    def appeler(self, fonction: str, *arguments) -> None:
        self.verifier(getattr(self.bib, fonction)(*arguments), fonction)

    def version(self) -> str:
        tampon = ctypes.create_string_buffer(LONGUEUR_INFO)
        self.appeler("DEVICE_GetAPIVersion", tampon)
        return tampon.value.decode(errors="replace")

    def chercher(self) -> list[tuple[int, str, str]]:
        nombre = c_int(0)
        identifiants = (c_int * NOMBRE_MAX_APPAREILS)()
        numeros = ((c_char * LONGUEUR_NUMERO_SERIE) * NOMBRE_MAX_APPAREILS)()
        types = ((c_char * LONGUEUR_TYPE) * NOMBRE_MAX_APPAREILS)()
        self.appeler("DEVICE_Search", byref(nombre), identifiants, numeros, types)
        return [(identifiants[rang], numeros[rang].value.decode(errors="replace"),
                 types[rang].value.decode(errors="replace")) for rang in range(nombre.value)]

    def premiere_existante(self, noms: tuple[str, ...]) -> str:
        for nom in noms:
            try:
                getattr(self.bib, nom)
                return nom
            except AttributeError:
                continue
        raise ErreurRsa(f"aucune de ces fonctions dans l'API : {', '.join(noms)}")

    def attendre(self, fonction: str) -> None:
        pret = c_bool(False)
        limite = time.monotonic() + ATTENTE_MAX_S
        while not pret.value:
            self.appeler(fonction, c_int(PAS_ATTENTE_MS), byref(pret))
            if time.monotonic() > limite:
                raise ErreurRsa(f"{fonction} : aucune donnée après {ATTENTE_MAX_S:.0f} s")


class RecepteurRsa(Recepteur):
    def __init__(self, config: Config, bibliotheque: Any | None = None) -> None:
        self.config = config
        self.api = ApiRsa(bibliotheque if bibliotheque is not None else charger_bibliotheque(config.dossier_rsa))
        appareils = self.api.chercher()
        if not appareils:
            raise ErreurRsa("aucun RSA trouvé (câble USB 3, alimentation, SignalVu-PC fermé ?)")
        identifiant, numero, modele = appareils[0]
        self.api.appeler("DEVICE_Connect", c_int(identifiant))
        self.api.appeler("CONFIG_Preset")
        self.api.appeler("CONFIG_SetReferenceLevel", c_double(config.niveau_reference_rsa_dbm))
        self.description = f"{modele} n° {numero}"
        journal.info("RSA connecté : %s", self.description)
        self.capacites = Capacites("rsa306b", RSA_FREQ_MIN_HZ, RSA_FREQ_MAX_HZ, RSA_DEBIT_IQ_MAX_HZ,
                                   RSA_BANDE_MAX_HZ, True, "cs16", 0.0 if config.cal_dbm is None else config.cal_dbm)
        self._reglages = self._configurer_spectre()

    def _configurer_spectre(self) -> Spectrum_Settings:
        self.api.appeler("SPECTRUM_SetEnable", c_bool(True))
        self.api.appeler("SPECTRUM_SetDefault")
        reglages = Spectrum_Settings()
        self.api.appeler("SPECTRUM_GetSettings", byref(reglages))
        reglages.span = RSA_BANDE_MAX_HZ
        reglages.rbw = self.config.largeur_bin_hz
        reglages.enableVBW = False
        reglages.window = FENETRE_KAISER
        reglages.verticalUnit = UNITE_DBM
        reglages.traceLength = int(RSA_BANDE_MAX_HZ / self.config.largeur_bin_hz) + 1
        self.api.appeler("SPECTRUM_SetSettings", reglages)
        self.api.appeler("SPECTRUM_GetSettings", byref(reglages))
        return reglages

    def _trace(self, centre_hz: float) -> tuple[np.ndarray, np.ndarray]:
        self.api.appeler("CONFIG_SetCenterFreq", c_double(centre_hz))
        longueur = int(self._reglages.traceLength)
        trace = (c_float * longueur)()
        sortie = c_int(0)
        self.api.appeler("DEVICE_Run")
        try:
            self.api.appeler("SPECTRUM_AcquireTrace")
            self.api.attendre(self.api.premiere_existante(ATTENTES_SPECTRE))
            self.api.appeler("SPECTRUM_GetTrace", c_int(TRACE_1), c_int(longueur), trace, byref(sortie))
        finally:
            self.api.appeler("DEVICE_Stop")
        reglages = Spectrum_Settings()
        self.api.appeler("SPECTRUM_GetSettings", byref(reglages))
        nombre = sortie.value or longueur
        debut = reglages.actualStartFreq or centre_hz - RSA_BANDE_MAX_HZ / 2
        pas = reglages.actualFreqStepSize or RSA_BANDE_MAX_HZ / max(nombre - 1, 1)
        frequences = debut + np.arange(nombre) * pas
        return frequences, np.frombuffer(trace, dtype=np.float32, count=nombre).astype(np.float64)

    def balayer(self, plages: Plages) -> Balayage:
        debut_ms = time.time() * 1000.0
        frequences, niveaux = [], []
        for bas, haut in plages:
            for centre in plan_pas(bas, haut, RSA_BANDE_MAX_HZ):
                f, n = self._trace(centre)
                garde = (f >= max(bas, centre - RSA_BANDE_MAX_HZ / 2)) & (f < min(haut, centre + RSA_BANDE_MAX_HZ / 2))
                frequences.append(f[garde])
                niveaux.append(n[garde])
        f = np.concatenate(frequences)
        n = np.concatenate(niveaux)
        ordre = np.argsort(f, kind="stable")
        rbw = float(self._reglages.actualRBW or self.config.largeur_bin_hz)
        return Balayage(debut_ms, f[ordre], n[ordre], rbw)

    def capturer_iq(self, centre_hz: float, debit_hz: float, nombre: int) -> BlocIq:
        self.api.appeler("CONFIG_SetCenterFreq", c_double(centre_hz))
        self.api.appeler("IQBLK_SetIQBandwidth", c_double(min(debit_hz / 1.28, RSA_BANDE_MAX_HZ)))
        self.api.appeler("IQBLK_SetIQRecordLength", c_int(int(nombre)))
        debit_reel = c_double(0)
        self.api.appeler("IQBLK_GetIQSampleRate", byref(debit_reel))
        voies_i = (c_float * int(nombre))()
        voies_q = (c_float * int(nombre))()
        sortie = c_int(0)
        debut_ms = time.time() * 1000.0
        self.api.appeler("DEVICE_Run")
        try:
            self.api.appeler("IQBLK_AcquireIQData")
            self.api.attendre("IQBLK_WaitForIQDataReady")
            self.api.appeler("IQBLK_GetIQDataDeinterleaved", voies_i, voies_q, byref(sortie), c_int(int(nombre)))
        finally:
            self.api.appeler("DEVICE_Stop")
        compte = sortie.value or int(nombre)
        echantillons = (np.frombuffer(voies_i, dtype=np.float32, count=compte)
                        + 1j * np.frombuffer(voies_q, dtype=np.float32, count=compte)).astype(np.complex64)
        return BlocIq(debut_ms, centre_hz, float(debit_reel.value or debit_hz), echantillons)

    def fermer(self) -> None:
        try:
            self.api.appeler("DEVICE_Stop")
            self.api.appeler("DEVICE_Disconnect")
        except ErreurRsa as erreur:
            journal.warning("fermeture du RSA : %s", erreur)
