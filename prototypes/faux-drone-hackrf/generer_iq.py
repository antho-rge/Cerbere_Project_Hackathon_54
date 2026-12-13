from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from noeud.dsp import encoder_cs8
from noeud.synthetique import (
    ELRS_EU868_DERNIER_CANAL_HZ,
    ELRS_EU868_PREMIER_CANAL_HZ,
    ELRS_EU868_NOMBRE_CANAUX,
    EmetteurContinu,
    EmetteurSaut,
    Modulation,
    Monde,
)

SANS_BRUIT_DB = -300.0
CRETE_MAX = 0.9
ECHANTILLONS_PAR_BLOC = 1_000_000
DECALAGE_BALISE_HZ = 150e3


class Mode(StrEnum):
    SAUT = "saut"
    BALISE = "balise"


@dataclass
class EmetteurSautEspace(EmetteurSaut):
    garder_un_paquet_sur: int = 1

    def rafales_entre(self, debut_s, fin_s):
        return [r for r in super().rafales_entre(debut_s, fin_s)
                if int(round(r.debut_s / self.periode_s)) % self.garder_un_paquet_sur == 0]


def construire_saut(options: argparse.Namespace) -> EmetteurSautEspace:
    paquets_gardes = max(int(np.ceil(options.rafale_ms / options.periode_ms / options.rapport_cyclique)), 1) \
        if options.rapport_cyclique else 1
    return EmetteurSautEspace(
        canaux_hz=np.linspace(options.premier_canal, options.dernier_canal, options.canaux),
        periode_s=options.periode_ms / 1000,
        duree_rafale_s=options.rafale_ms / 1000,
        paquets_par_saut=options.paquets_par_saut,
        largeur_hz=options.largeur,
        puissance_db=20 * np.log10(options.amplitude),
        modulation=Modulation(options.modulation),
        facteur_etalement=options.sf,
        graine=options.graine,
        evanouissement_db=0.0,
        garder_un_paquet_sur=paquets_gardes,
    )


def construire_balise(options: argparse.Namespace) -> EmetteurContinu:
    return EmetteurContinu(options.freq_balise, 20 * np.log10(options.amplitude))


def verifier_bande(options: argparse.Namespace, emetteur) -> None:
    if options.mode is Mode.BALISE:
        bas = haut = options.freq_balise
        if abs(options.freq_balise - options.centre) < 100e3:
            sys.exit("La balise doit être décalée d'au moins 100 kHz du centre (fuite d'oscillateur local du HackRF).")
    else:
        bas = options.premier_canal - options.largeur / 2
        haut = options.dernier_canal + options.largeur / 2
    if bas - options.centre < -options.debit / 2 * 0.8 or haut - options.centre > options.debit / 2 * 0.8:
        sys.exit("Des canaux sortent de 80 % de la bande échantillonnée : augmente --debit ou recentre --centre.")


def generer(options: argparse.Namespace) -> tuple[int, float]:
    emetteur = construire_balise(options) if options.mode is Mode.BALISE else construire_saut(options)
    verifier_bande(options, emetteur)
    monde = Monde([emetteur], SANS_BRUIT_DB, options.graine)
    total = int(options.duree * options.debit)
    actifs = 0
    with open(options.sortie, "wb") as fichier:
        for debut in range(0, total, ECHANTILLONS_PAR_BLOC):
            nombre = min(ECHANTILLONS_PAR_BLOC, total - debut)
            bloc = monde.echantillons(debut / options.debit, nombre, options.centre, options.debit)
            crete = np.abs(bloc).max(initial=0.0)
            if crete > CRETE_MAX:
                bloc *= CRETE_MAX / crete
            actifs += int(np.count_nonzero(np.abs(bloc) > options.amplitude / 4))
            fichier.write(encoder_cs8(bloc))
    return total, actifs / total


def analyser_arguments() -> argparse.Namespace:
    analyseur = argparse.ArgumentParser(description="Fichier I/Q cs8 pour hackrf_transfer -t")
    analyseur.add_argument("--mode", type=Mode, default=Mode.SAUT, choices=list(Mode))
    analyseur.add_argument("--sortie", default="faux-elrs.cs8")
    analyseur.add_argument("--duree", type=float, default=2.0, help="secondes ; hackrf_transfer -R rejoue en boucle")
    analyseur.add_argument("--debit", type=float, default=10e6, help="Hz ; 8 MS/s minimum conseillé pour le HackRF")
    analyseur.add_argument("--centre", type=float, default=None,
                           help="fréquence passée à hackrf_transfer -f (défaut : milieu des canaux, ou balise − 150 kHz)")
    analyseur.add_argument("--canaux", type=int, default=ELRS_EU868_NOMBRE_CANAUX)
    analyseur.add_argument("--premier-canal", type=float, default=ELRS_EU868_PREMIER_CANAL_HZ)
    analyseur.add_argument("--dernier-canal", type=float, default=ELRS_EU868_DERNIER_CANAL_HZ)
    analyseur.add_argument("--periode-ms", type=float, default=10.0, help="période des paquets (100 Hz = 10 ms)")
    analyseur.add_argument("--rafale-ms", type=float, default=8.77, help="durée à l'antenne d'un paquet")
    analyseur.add_argument("--paquets-par-saut", type=int, default=4)
    analyseur.add_argument("--largeur", type=float, default=500e3, help="largeur de bande d'une rafale, Hz")
    analyseur.add_argument("--modulation", default="lora", choices=["lora", "fsk"])
    analyseur.add_argument("--sf", type=int, default=7, help="facteur d'étalement LoRa")
    analyseur.add_argument("--rapport-cyclique", type=float, default=None,
                           help="ex. 0.01 : ne garde qu'assez de paquets pour rester sous 1 %% d'occupation")
    analyseur.add_argument("--freq-balise", type=float, default=869.9e6, help="869,7 à 870 MHz : 5 mW sans rapport cyclique")
    analyseur.add_argument("--amplitude", type=float, default=0.7, help="crête en fraction du plein échelle")
    analyseur.add_argument("--graine", type=int, default=1)
    options = analyseur.parse_args()
    if options.centre is None:
        options.centre = (options.freq_balise - DECALAGE_BALISE_HZ if options.mode is Mode.BALISE
                          else (options.premier_canal + options.dernier_canal) / 2)
    return options


def principal() -> None:
    options = analyser_arguments()
    total, occupation = generer(options)
    taille_mo = 2 * total / 1e6
    print(f"{options.sortie} : {total} échantillons cs8, {taille_mo:.0f} Mo, {options.duree} s à {options.debit / 1e6:g} MS/s")
    print(f"occupation temporelle mesurée : {occupation * 100:.1f} %")
    print("commande d'émission (gain bas, ampli coupé) :")
    print(f"  hackrf_transfer -t {options.sortie} -f {int(options.centre)} -s {int(options.debit)} -x 0 -a 0 -R")


if __name__ == "__main__":
    principal()
