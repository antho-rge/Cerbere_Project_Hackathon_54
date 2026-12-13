import argparse
import json
import sys

from identifier.catalogue import fiche_par_id, fiches
from identifier.classement import avertissements, classer
from identifier.observation import Observation, normaliser_oui, normaliser_transport, observation_depuis_detection

FORMES = ("ofdm-continu", "ofdm-rafales", "fm-continu", "rafales-saut", "wifi", "ble")


def lire_observation(arguments: argparse.Namespace) -> Observation:
    if arguments.detection:
        return observation_depuis_detection(json.loads(arguments.detection))
    return Observation(
        freq_mhz=arguments.freq,
        largeur_mhz=arguments.largeur,
        cadence_ms=arguments.cadence,
        duree_rafale_ms=arguments.duree,
        forme=arguments.forme,
        mac=arguments.mac,
        ssid=arguments.ssid,
        elements_vendeur=tuple(normaliser_oui(element) for element in arguments.element),
        transport_remote_id=normaliser_transport(arguments.remoteid),
        uuid_ble=arguments.uuid,
    )


def commande_observer(arguments: argparse.Namespace) -> int:
    observation = lire_observation(arguments)
    if observation.est_vide():
        print("Observation vide : donnez au moins une mesure (voir --help).", file=sys.stderr)
        return 2
    candidats = classer(observation, limite=arguments.limite)
    notes = avertissements(observation, candidats)
    if arguments.json:
        print(json.dumps({"candidats": [candidat.vers_dict() for candidat in candidats], "avertissements": notes}, ensure_ascii=False))
        return 0
    for rang, candidat in enumerate(candidats, start=1):
        print(f"{rang}. {candidat.id:<26} {candidat.confiance:.2f} ({candidat.niveau})  {candidat.nom}")
        for raison in candidat.raisons:
            print(f"     - {raison}")
    for note in notes:
        print(f"! {note}")
    return 0


def commande_fiche(arguments: argparse.Namespace) -> int:
    fiche = fiche_par_id(arguments.id)
    if fiche is None:
        print(f"Fiche inconnue : {arguments.id}", file=sys.stderr)
        return 1
    if arguments.json:
        print(json.dumps(fiche, ensure_ascii=False, indent=1))
        return 0
    print(f"{fiche['nom']} [{fiche['id']}], confiance {fiche['confiance']}")
    print(f"Statut : {fiche['statut']['etat']} depuis {fiche['statut']['depuis']}. {fiche['statut']['description']}")
    print(f"Chiffrement : {fiche['chiffrement']}")
    for decodage in fiche["decodable"]:
        print(f"Décodable : {decodage['quoi']} | {decodage['outil']} | {decodage['verification']}")
    for faiblesse in fiche["faiblesses"]:
        print(f"Faiblesse : {faiblesse['titre']} ({faiblesse['annee']}, corrigé : {faiblesse['corrige']}, {faiblesse['verification']}) {faiblesse['source']}")
    for point in fiche["nonVerifie"]:
        print(f"Non vérifié : {point}")
    return 0


def commande_liste(arguments: argparse.Namespace) -> int:
    for fiche in fiches():
        print(f"{fiche['id']:<28} {fiche['statut']['etat']:<10} {len(fiche['faiblesses'])} faiblesse(s)  {fiche['nom']}")
    return 0


def analyseur() -> argparse.ArgumentParser:
    racine = argparse.ArgumentParser(prog="identifier", description="Classement grossier d'une observation radio contre le catalogue des protocoles de drones.")
    sous = racine.add_subparsers(dest="commande", required=True)

    observer = sous.add_parser("observer", help="classer une observation")
    observer.add_argument("--freq", type=float, help="fréquence centrale en MHz")
    observer.add_argument("--largeur", type=float, help="largeur occupée en MHz")
    observer.add_argument("--cadence", type=float, help="période de répétition des rafales en ms")
    observer.add_argument("--duree", type=float, help="durée d'une rafale en ms")
    observer.add_argument("--forme", choices=FORMES)
    observer.add_argument("--mac")
    observer.add_argument("--ssid")
    observer.add_argument("--element", action="append", default=[], help="OUI d'un élément vendeur 221 vu dans la balise")
    observer.add_argument("--remoteid", help="transport Remote ID : ble4, ble5-lr, wifi-beacon, wifi-nan, fr-signalement")
    observer.add_argument("--uuid", help="UUID de service BLE, par exemple 0xFFFA")
    observer.add_argument("--detection", help="message detection du protocole, en JSON")
    observer.add_argument("--limite", type=int, default=5)
    observer.add_argument("--json", action="store_true")
    observer.set_defaults(action=commande_observer)

    detail = sous.add_parser("fiche", help="afficher une fiche")
    detail.add_argument("id")
    detail.add_argument("--json", action="store_true")
    detail.set_defaults(action=commande_fiche)

    sous.add_parser("liste", help="lister les fiches").set_defaults(action=commande_liste)
    return racine


def main(argv: list[str] | None = None) -> int:
    arguments = analyseur().parse_args(argv)
    return arguments.action(arguments)


if __name__ == "__main__":
    sys.exit(main())
