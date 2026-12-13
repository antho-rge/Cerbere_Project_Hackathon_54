import argparse
import sys
from pathlib import Path

from droneid_outils.iq import FORMATS, ajouter_bruit, decaler, ecrire_cf32, lire_iq, quantifier, reechantillonner


def commande_convertir(arguments: argparse.Namespace) -> int:
    echantillons = lire_iq(arguments.entree, arguments.format)
    if arguments.decalage:
        echantillons = decaler(echantillons, arguments.decalage, arguments.debit)
    ecrire_cf32(echantillons, arguments.sortie)
    print(f"{arguments.sortie} : {len(echantillons)} échantillons cf32, débit {arguments.debit:g} éch/s inchangé")
    return 0


def commande_degrader(arguments: argparse.Namespace) -> int:
    echantillons = lire_iq(arguments.entree, "cf32")
    echantillons = decaler(echantillons, arguments.decalage, arguments.debit)
    echantillons = reechantillonner(echantillons, arguments.debit, arguments.debit_cible)
    if arguments.snr is not None:
        echantillons = ajouter_bruit(echantillons, arguments.snr, arguments.graine)
    if arguments.bits:
        echantillons = quantifier(echantillons, arguments.bits, arguments.crete_dbfs)
    ecrire_cf32(echantillons, arguments.sortie)
    print(f"{arguments.sortie} : {len(echantillons)} échantillons à {arguments.debit_cible:g} éch/s, "
          f"SNR {arguments.snr} dB, {arguments.bits or 'sans'} bits, crête {arguments.crete_dbfs} dBFS")
    return 0


def analyseur() -> argparse.ArgumentParser:
    racine = argparse.ArgumentParser(prog="droneid-outils", description="Préparer des fichiers I/Q pour le décodeur DroneID de RUB-SysSec (cf32 entrelacé).")
    sous = racine.add_subparsers(dest="commande", required=True)

    convertir = sous.add_parser("convertir", help="convertir une capture HackRF (cs8), RTL (cu8) ou int16 (cs16) en cf32")
    convertir.add_argument("entree", type=Path)
    convertir.add_argument("sortie", type=Path)
    convertir.add_argument("--format", choices=FORMATS, default="cs8")
    convertir.add_argument("--debit", type=float, default=20e6)
    convertir.add_argument("--decalage", type=float, default=0.0, help="décalage en Hz à retirer")
    convertir.set_defaults(action=commande_convertir)

    degrader = sous.add_parser("degrader", help="simuler un récepteur plus modeste à partir d'un enregistrement cf32")
    degrader.add_argument("entree", type=Path)
    degrader.add_argument("sortie", type=Path)
    degrader.add_argument("--debit", type=float, default=50e6, help="débit du fichier d'entrée")
    degrader.add_argument("--decalage", type=float, default=0.0, help="position de la rafale en Hz par rapport au centre")
    degrader.add_argument("--debit-cible", type=float, default=20e6)
    degrader.add_argument("--snr", type=float, default=None, help="SNR visé dans la bande, en dB, sur la puissance des rafales")
    degrader.add_argument("--bits", type=int, default=0, help="quantification, par exemple 8 pour le HackRF")
    degrader.add_argument("--crete-dbfs", type=float, default=-3.0, help="niveau de crête avant quantification")
    degrader.add_argument("--graine", type=int, default=0)
    degrader.set_defaults(action=commande_degrader)
    return racine


def main(argv: list[str] | None = None) -> int:
    arguments = analyseur().parse_args(argv)
    return arguments.action(arguments)


if __name__ == "__main__":
    sys.exit(main())
