from __future__ import annotations

import argparse
import subprocess
import sys
import time

import numpy as np

from largebande.config import PLAGE_24, PLAGE_58, TypeSource, charger
from largebande.recepteurs.fabrique import creer_recepteur
from largebande.recepteurs.hackrf import OutilIntrouvable, trouver_outil

FENETRE_24 = (2_430_000_000.0, 2_450_000_000.0)
FENETRE_58 = (5_790_000_000.0, 5_810_000_000.0)
DELAI_INFO_S = 15


def verifier_hackrf(dossier: str) -> bool:
    print("1. HackRF vu par le système ?")
    try:
        info = trouver_outil("hackrf_info", dossier)
    except OutilIntrouvable as erreur:
        print(f"   NON : {erreur}")
        return False
    try:
        sortie = subprocess.run([info], capture_output=True, text=True, timeout=DELAI_INFO_S)
    except subprocess.TimeoutExpired:
        print("   NON : hackrf_info ne répond pas")
        return False
    texte = (sortie.stdout + sortie.stderr).strip()
    for ligne in texte.splitlines():
        if any(cle in ligne for cle in ("Found", "Serial", "Firmware", "Board ID", "hackrf_info version", "No HackRF")):
            print(f"   {ligne.strip()}")
    vu = "Serial number" in texte or "Found HackRF" in texte
    print("   OUI" if vu else "   NON : branché ? pilote WinUSB installé avec Zadig ? (voir README)")
    return vu


def verifier_rsa(dossier: str) -> bool:
    print("1. RSA306B vu par l'API Tektronix ?")
    try:
        from largebande.recepteurs.rsa import ApiRsa, charger_bibliotheque
        api = ApiRsa(charger_bibliotheque(dossier))
        print(f"   API chargée, version {api.version()}")
        appareils = api.chercher()
    except Exception as erreur:
        print(f"   NON : {erreur}")
        return False
    for identifiant, numero, modele in appareils:
        print(f"   appareil {identifiant} : {modele} n° {numero}")
    print("   OUI" if appareils else "   NON : aucun appareil (USB 3 ? SignalVu-PC ouvert ?)")
    return bool(appareils)


def mesurer_niveau(recepteur, fenetre: tuple[float, float], nombre: int) -> tuple[float, float, float]:
    niveaux = []
    for _ in range(nombre):
        niveaux.append(recepteur.balayer((fenetre,)).niveaux_db)
    tout = np.vstack([n[: min(len(x) for x in niveaux)] for n in niveaux])
    return float(np.median(tout)), float(np.percentile(tout, 90)), float(tout.max())


def mesurer_cadence(recepteur, plages, secondes: float) -> tuple[float, int]:
    recepteur.balayer(plages)
    debut = time.monotonic()
    nombre = 0
    points = 0
    while time.monotonic() - debut < secondes:
        points = len(recepteur.balayer(plages).niveaux_db)
        nombre += 1
    return nombre / (time.monotonic() - debut), points


def principal(arguments: list[str] | None = None) -> None:
    analyseur = argparse.ArgumentParser(description="Diagnostic : récepteur vu ? bruit à 2,44 et 5,8 GHz ? cadence ?")
    analyseur.add_argument("--source", default=TypeSource.HACKRF.value, choices=[s.value for s in TypeSource])
    analyseur.add_argument("--dossier-hackrf", default="")
    analyseur.add_argument("--dossier-rsa", default="")
    analyseur.add_argument("--lna", type=int, default=24)
    analyseur.add_argument("--vga", type=int, default=20)
    analyseur.add_argument("--ampli", action="store_true")
    analyseur.add_argument("--bin", type=float, default=250_000)
    analyseur.add_argument("--secondes", type=float, default=5)
    analyseur.add_argument("--fichier", default="")
    options = analyseur.parse_args(arguments)
    source = TypeSource(options.source)
    config = charger(None, {"source": source, "dossier_hackrf": options.dossier_hackrf,
                            "dossier_rsa": options.dossier_rsa, "hackrf_lna_db": options.lna,
                            "hackrf_vga_db": options.vga, "hackrf_ampli": options.ampli,
                            "largeur_bin_hz": options.bin, "fichier_rejeu": options.fichier,
                            "balayages_par_s_synthetique": 50.0})
    if source is TypeSource.HACKRF and not verifier_hackrf(options.dossier_hackrf):
        sys.exit(1)
    if source is TypeSource.RSA and not verifier_rsa(options.dossier_rsa):
        sys.exit(1)
    recepteur = creer_recepteur(config)
    unite = "dBm" if recepteur.capacites.cal_dbm is not None or source is TypeSource.RSA else "dB (non étalonné)"
    try:
        print(f"2. Bruit par case de {options.bin / 1e3:.0f} kHz, antenne branchée, sans émetteur proche ({unite})")
        print("   fenêtre               médiane   90e centile   max")
        for nom, fenetre in (("2,43 à 2,45 GHz", FENETRE_24), ("5,79 à 5,81 GHz", FENETRE_58)):
            mediane, centile, maxi = mesurer_niveau(recepteur, fenetre, 10)
            print(f"   {nom:<20} {mediane:8.1f} {centile:12.1f} {maxi:7.1f}")
        print(f"3. Cadence de balayage sur {options.secondes:.0f} s")
        for nom, plages in (("2,4 GHz seule", (PLAGE_24,)), ("5,8 GHz seule", (PLAGE_58,)),
                            ("2,4 + 5,8 GHz", (PLAGE_24, PLAGE_58))):
            cadence, points = mesurer_cadence(recepteur, plages, options.secondes)
            print(f"   {nom:<15} {cadence:6.1f} balayages/s, {points} cases par balayage")
    finally:
        recepteur.fermer()
    print("Lecture : un bloc DJI à 1 km doit dépasser la médiane de 10 dB au moins. "
          "Si le 90e centile est très au-dessus de la médiane sans émetteur, il y a du Wi-Fi autour : normal.")


if __name__ == "__main__":
    principal()
