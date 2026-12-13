from __future__ import annotations

import argparse
import sys
from collections import Counter

import numpy as np

from noeud.config import Config, TypeSource
from noeud.horloge import Horloge
from noeud.moteur import Moteur
from noeud.sources import SourceFichier

PALIERS_PAR_SECONDE = 10


class ReceptionSimulee(SourceFichier):
    def __init__(self, config: Config, attenuation_db: float, bruit_db: float) -> None:
        super().__init__(config)
        self._gain = 10 ** (-attenuation_db / 20)
        self._ecart_type = np.sqrt(10 ** (bruit_db / 10) / 2)
        self._generateur = np.random.default_rng(0)

    def lire(self, nombre: int) -> np.ndarray:
        bruit = self._ecart_type * (self._generateur.standard_normal(nombre)
                                    + 1j * self._generateur.standard_normal(nombre))
        return (super().lire(nombre) * self._gain + bruit).astype(np.complex64)


def verifier(options: argparse.Namespace) -> list[dict]:
    config = Config(source=TypeSource.FICHIER, fichier=options.fichier, format_fichier="cs8",
                    debit_hz=options.debit, centre_fichier_hz=options.centre, temps_reel=False,
                    lecture_en_boucle=True, scan_centre_hz=options.centre, scan_largeur_hz=options.largeur,
                    taille_fft=options.taille_fft, fenetre_signature_s=options.fenetre)
    messages: list[dict] = []
    moteur = Moteur(config, lambda: ReceptionSimulee(config, options.attenuation, options.bruit), messages.append,
                    Horloge())
    moteur._assurer_source()
    for _ in range(int(options.secondes * PALIERS_PAR_SECONDE)):
        moteur._balayer(moteur.tache_courante())
    return [m for m in messages if m["type"] == "detection"]


def principal() -> None:
    analyseur = argparse.ArgumentParser(description="Relit un fichier cs8 avec le nœud et affiche ce qu'il détecte")
    analyseur.add_argument("fichier")
    analyseur.add_argument("--debit", type=float, default=10e6)
    analyseur.add_argument("--centre", type=float, default=866.425e6)
    analyseur.add_argument("--largeur", type=float, default=7e6)
    analyseur.add_argument("--taille-fft", type=int, default=2048)
    analyseur.add_argument("--fenetre", type=float, default=3.0, help="fenêtre d'historique des rafales, s")
    analyseur.add_argument("--secondes", type=float, default=4.0)
    analyseur.add_argument("--attenuation", type=float, default=30.0, help="perte simulée entre HackRF et nœud, dB")
    analyseur.add_argument("--bruit", type=float, default=-45.0, help="bruit de réception simulé, dBFS")
    analyseur.add_argument("--attendu", default=None, help="signature attendue ; code de sortie 1 si absente")
    options = analyseur.parse_args()
    detections = verifier(options)
    for d in detections:
        print(f"{d['signature']:<8} {d['hint']:<12} {d['freqHz'] / 1e6:9.3f} MHz  bw {d['bwHz'] / 1e3:6.0f} kHz"
              f"  snr {d['snrDb']:5.1f} dB  canaux {d['channels']:2d}  rafale {d['burstMs']} ms  période {d['periodMs']} ms")
    signatures = Counter(d["signature"] for d in detections)
    print(f"bilan : {dict(signatures) or 'aucune détection'}")
    if options.attendu and not signatures[options.attendu]:
        sys.exit(1)


if __name__ == "__main__":
    principal()
