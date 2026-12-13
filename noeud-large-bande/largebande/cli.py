from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import webbrowser

from largebande.acces import AdresseInvalide, masquer
from largebande.client import Client
from largebande.config import ModeIqHackrf, ScenarioSynthetique, TypeSource, charger

DEMANDE_APPARIEMENT = "?"
RELEVE_AUTOMATIQUE = "auto"
VARIABLE_JETON = "JETON"
ANTENNE_DIRECTIVE_PAR_DEFAUT = {"antenne_ouverture_deg": 60.0, "antenne_gain_dbi": 9.0, "antenne_avant_arriere_db": 15.0}


def analyser_arguments(arguments: list[str] | None = None) -> argparse.Namespace:
    analyseur = argparse.ArgumentParser(prog="noeud-large-bande",
                                        description="Agent sdr-wide (HackRF One ou RSA306B), 2,4 et 5,8 GHz")
    groupe = analyseur.add_argument_group("serveur")
    groupe.add_argument("--config", help="fichier TOML (voir config.exemple.toml)")
    groupe.add_argument("--serveur", help="adresse de la carte copiée du navigateur (https://hote/?jeton=...) "
                                          "ou URL WebSocket (ws://192.168.1.10:8780/ws, wss://hote/ws)")
    groupe.add_argument("--jeton", help=f"jeton d'accès au serveur (sinon variable {VARIABLE_JETON}, "
                                        "clé jeton du fichier, ou ?jeton= de l'adresse)")
    groupe.add_argument("--ouvrir-carte", dest="ouvrir_carte", action="store_true",
                        help="ouvre la carte dans le navigateur au démarrage")
    groupe.add_argument("--fichier-point", dest="fichier_point_capture",
                        help="fichier où garder le point de capture (défaut : à côté de --config)")
    groupe.add_argument("--id", dest="noeud_id", help="identifiant du nœud, ex. n-hk01")
    groupe.add_argument("--nom", help="nom affiché sur la carte")
    groupe.add_argument("--apparie", help=f"nodeId du téléphone qui porte le cap ; « {DEMANDE_APPARIEMENT} » pour le saisir")
    groupe.add_argument("--position", help="position fixe du poste, « latitude,longitude » en degrés décimaux "
                                           "(ex. 48.81019,7.83826) : aucun téléphone n'est alors nécessaire")
    groupe.add_argument("--altitude", dest="altitude_m", type=float, help="altitude de l'antenne, mètres")
    groupe.add_argument("--azimut", dest="azimut_deg", type=float,
                        help="azimut de visée d'une antenne directive, degrés depuis le nord géographique")
    groupe.add_argument("--tls-non-verifie", dest="tls_non_verifie", action="store_true", default=None)

    groupe = analyseur.add_argument_group("source")
    groupe.add_argument("--source", choices=[s.value for s in TypeSource])
    groupe.add_argument("--entree", dest="entree_externe",
                        help="externe : « hackdrone » (tableau de bord pf-fusion, défaut http://127.0.0.1:8000 ; "
                             "« hackdrone:PORT » ou « hackdrone:http://hote:port »), « udp:9870 » (127.0.0.1 "
                             "seulement, défaut), « - » (entrée standard) ou chemin d'un fichier suivi")
    groupe.add_argument("--depuis-debut", dest="entree_depuis_debut", action="store_true", default=None,
                        help="externe : relit le fichier suivi depuis son début")
    groupe.add_argument("--scenario", choices=[s.value for s in ScenarioSynthetique],
                        help="synthétique : dji24 (défaut), dji58, wifi, calme")
    groupe.add_argument("--graine", type=int)
    groupe.add_argument("--rotation", dest="rotation_deg_s", type=float,
                        help="synthétique : antenne virtuelle qui tourne à N °/s (essai du relèvement)")
    groupe.add_argument("--azimut-drone", dest="azimut_drone_deg", type=float,
                        help="synthétique : azimut vrai du drone simulé")
    groupe.add_argument("--fichier", dest="fichier_rejeu", help="rejeu : .csv de hackrf_sweep ou .jsonl enregistré")
    groupe.add_argument("--une-fois", dest="rejeu_en_boucle", action="store_false", default=None)
    groupe.add_argument("--rapide", dest="rejeu_rapide", action="store_true", default=None)
    groupe.add_argument("--dossier-hackrf", dest="dossier_hackrf", help="dossier de hackrf_sweep(.exe)")
    groupe.add_argument("--serie-hackrf", dest="numero_serie_hackrf")
    groupe.add_argument("--lna", dest="hackrf_lna_db", type=int, help="HackRF : gain LNA 0 à 40 dB, pas de 8")
    groupe.add_argument("--vga", dest="hackrf_vga_db", type=int, help="HackRF : gain VGA 0 à 62 dB, pas de 2")
    groupe.add_argument("--ampli", dest="hackrf_ampli", action="store_true", default=None,
                        help="HackRF : préampli +14 dB (attention aux signaux forts)")
    groupe.add_argument("--plage-unique", dest="hackrf_plage_unique", action="store_true", default=None,
                        help="HackRF : un seul -f de 2400 à 5875 MHz si hackrf_sweep refuse plusieurs -f")
    groupe.add_argument("--iq-hackrf", dest="mode_iq_hackrf", choices=[m.value for m in ModeIqHackrf])
    groupe.add_argument("--dossier-rsa", dest="dossier_rsa", help="dossier de RSA_API.dll ou libRSA_API.so")
    groupe.add_argument("--niveau-ref", dest="niveau_reference_rsa_dbm", type=float,
                        help="RSA : niveau de référence en dBm (défaut -30)")

    groupe = analyseur.add_argument_group("mesure")
    groupe.add_argument("--bin", dest="largeur_bin_hz", type=float, help="largeur de case en Hz (défaut 250000)")
    groupe.add_argument("--toutes-bandes", dest="toutes_bandes", action="store_true", default=None,
                        help="accepte aussi 433/868 MHz si le serveur les demande")
    groupe.add_argument("--cal-dbm", dest="cal_dbm", type=float)
    groupe.add_argument("--seuil", dest="seuil_db", type=float, help="seuil d'occupation au-dessus du plancher, dB")
    groupe.add_argument("--envoyer-wifi", dest="envoyer_wifi", action="store_true", default=None,
                        help="envoie aussi les détections wifi (ouvre des pistes wifi sur la carte)")
    groupe.add_argument("--flux-spectre-hz", dest="flux_spectre_hz", type=float,
                        help="spectres envoyés par seconde et par bande (défaut : cadence de la source, 5 au plus)")
    groupe.add_argument("--sans-flux-spectre", dest="flux_spectre_hz", action="store_const", const=0.0,
                        help="n'envoie aucun spectre")
    groupe.add_argument("--amplitude-par-iq", dest="amplitude_par_iq", action="store_true", default=None)
    groupe.add_argument("--budget-iq", dest="iq_budget_octets_s", type=int, help="octets/s d'I/Q au plus")
    groupe.add_argument("--enregistrer", help="enregistre chaque balayage dans ce fichier .jsonl")

    groupe = analyseur.add_argument_group("antenne et relèvement")
    groupe.add_argument("--antenne", dest="antenne_type", choices=["omni", "directive"])
    groupe.add_argument("--gain-antenne", dest="antenne_gain_dbi", type=float)
    groupe.add_argument("--ouverture", dest="antenne_ouverture_deg", type=float, help="ouverture à -3 dB, degrés")
    groupe.add_argument("--avant-arriere", dest="antenne_avant_arriere_db", type=float)
    groupe.add_argument("--releve", help=f"mode relèvement : fréquence en Hz, ou « {RELEVE_AUTOMATIQUE} »")
    groupe.add_argument("--releve-observateur", dest="releve_observateur", action="store_true", default=None,
                        help="lit le cap du téléphone apparié sur le serveur et envoie lui-même le bearing")
    analyseur.add_argument("--verbeux", action="store_true")
    return analyseur.parse_args(arguments)


def traduire_releve(options: dict) -> None:
    valeur = options.pop("releve", None)
    if valeur is None:
        return
    if valeur == RELEVE_AUTOMATIQUE:
        options["releve_auto"] = True
    else:
        options["releve_hz"] = float(valeur)
    if options.get("antenne_type") is None:
        options["antenne_type"] = "directive"


def configurer_journal(verbeux: bool) -> None:
    logging.basicConfig(level=logging.DEBUG if verbeux else logging.INFO,
                        format="%(asctime)s %(levelname).1s %(name)s : %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("websockets").setLevel(logging.INFO)


def ouvrir_carte(adresse: str) -> None:
    try:
        webbrowser.open(adresse)
    except webbrowser.Error as erreur:
        logging.getLogger("largebande").warning("navigateur introuvable (%s)", erreur)


def principal(arguments: list[str] | None = None) -> None:
    options = vars(analyser_arguments(arguments))
    chemin = options.pop("config")
    verbeux = options.pop("verbeux")
    doit_ouvrir_carte = options.pop("ouvrir_carte")
    if options.get("jeton") is None:
        options["jeton"] = os.environ.get(VARIABLE_JETON) or None
    traduire_releve(options)
    configurer_journal(verbeux)
    if options.get("apparie") == DEMANDE_APPARIEMENT:
        options["apparie"] = input("nodeId du téléphone à lier (affiché dans l'app) : ").strip() or None
    if options.get("antenne_type") == "directive":
        for cle, valeur in ANTENNE_DIRECTIVE_PAR_DEFAUT.items():
            if options.get(cle) is None:
                options[cle] = valeur
    try:
        config = charger(chemin, options)
    except (AdresseInvalide, ValueError, OSError) as erreur:
        sys.exit(f"configuration refusée : {erreur}")
    logging.getLogger("largebande").info(
        "nœud %s « %s », source %s, serveur %s, jeton %s%s%s", config.identifiant, config.nom, config.source.value,
        config.serveur, masquer(config.jeton), f", lié à {config.apparie}" if config.apparie else "",
        ", MODE RELÈVEMENT" if config.en_releve else "")
    if doit_ouvrir_carte:
        ouvrir_carte(config.acces.adresse_carte)
    try:
        asyncio.run(Client(config, chemin).executer())
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    principal()
