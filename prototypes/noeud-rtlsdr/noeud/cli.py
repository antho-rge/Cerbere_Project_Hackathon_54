from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from noeud.config import ScenarioSynthetique, TypeSource, charger
from noeud.client import Client

DEMANDE_APPARIEMENT = "?"


def analyser_arguments(arguments: list[str] | None = None) -> argparse.Namespace:
    analyseur = argparse.ArgumentParser(prog="noeud-sdr", description="Nœud SDR du hackathon (protocole v1)")
    analyseur.add_argument("--config", help="fichier TOML (voir config.exemple.toml)")
    analyseur.add_argument("--serveur", help="URL WebSocket, ex. ws://192.168.1.10:8765/ws ou wss://hote/ws")
    analyseur.add_argument("--id", dest="noeud_id", help="identifiant du nœud, ex. n-3f2a")
    analyseur.add_argument("--nom", help="nom affiché, ex. Alpha")
    analyseur.add_argument("--apparie", help=f"nodeId du téléphone ; « {DEMANDE_APPARIEMENT} » pour le saisir")
    analyseur.add_argument("--tls-non-verifie", dest="tls_non_verifie", action="store_true", default=None,
                           help="accepte un certificat auto-signé (wss)")
    analyseur.add_argument("--source", choices=[s.value for s in TypeSource])
    analyseur.add_argument("--index", dest="index_rtlsdr", type=int, help="index du RTL-SDR (rtl_test le liste)")
    analyseur.add_argument("--hote", dest="hote_rtltcp", help="hôte rtl_tcp")
    analyseur.add_argument("--port", dest="port_rtltcp", type=int, help="port rtl_tcp")
    analyseur.add_argument("--fichier", help="fichier I/Q à rejouer")
    analyseur.add_argument("--format", dest="format_fichier", choices=["cu8", "cs8"])
    analyseur.add_argument("--centre-fichier", dest="centre_fichier_hz", type=float,
                           help="fréquence centrale de l'enregistrement, en Hz")
    analyseur.add_argument("--une-fois", dest="lecture_en_boucle", action="store_false", default=None,
                           help="lit le fichier une seule fois puis s'arrête")
    analyseur.add_argument("--rapide", dest="temps_reel", action="store_false", default=None,
                           help="ne cadence pas les sources fichier et synthétique sur le temps réel")
    analyseur.add_argument("--gain", dest="gain_db", type=float, help="gain manuel en dB (AGC coupé)")
    analyseur.add_argument("--ppm", type=int, help="correction de fréquence en ppm")
    analyseur.add_argument("--debit", dest="debit_hz", type=float, help="débit d'échantillonnage en Hz")
    analyseur.add_argument("--lna", dest="hackrf_lna_db", type=int, help="HackRF : gain LNA (0 à 40, pas de 8)")
    analyseur.add_argument("--vga", dest="hackrf_vga_db", type=int, help="HackRF : gain VGA (0 à 62, pas de 2)")
    analyseur.add_argument("--cal-dbm", dest="cal_dbm", type=float, help="décalage dBFS vers dBm si étalonné")
    analyseur.add_argument("--centre", dest="scan_centre_hz", type=float, help="centre du balayage par défaut, Hz")
    analyseur.add_argument("--largeur", dest="scan_largeur_hz", type=float, help="largeur du balayage par défaut, Hz")
    analyseur.add_argument("--seuil", dest="seuil_db", type=float, help="seuil de détection au-dessus du plancher, dB")
    analyseur.add_argument("--fenetre-signature", dest="fenetre_signature_s", type=float,
                           help="durée d'historique des rafales pour la signature, s (3 par défaut)")
    analyseur.add_argument("--budget-iq", dest="iq_budget_octets_s", type=int, help="débit I/Q maximal, octets/s")
    analyseur.add_argument("--scenario", choices=[s.value for s in ScenarioSynthetique])
    analyseur.add_argument("--graine", type=int, help="graine du générateur synthétique")
    analyseur.add_argument("--journal-rafales", dest="journal_rafales", help="CSV où noter chaque rafale vue")
    analyseur.add_argument("--verbeux", action="store_true")
    return analyseur.parse_args(arguments)


def principal(arguments: list[str] | None = None) -> None:
    options = vars(analyser_arguments(arguments))
    chemin = options.pop("config")
    verbeux = options.pop("verbeux")
    logging.basicConfig(level=logging.DEBUG if verbeux else logging.INFO,
                        format="%(asctime)s %(levelname).1s %(name)s : %(message)s", datefmt="%H:%M:%S")
    if options.get("apparie") == DEMANDE_APPARIEMENT:
        options["apparie"] = input("nodeId du téléphone à lier (affiché dans l'app) : ").strip() or None
    config = charger(chemin, options)
    logging.getLogger("noeud").info("nœud %s « %s », source %s, serveur %s%s", config.identifiant, config.nom,
                                    config.source.value, config.serveur,
                                    f", lié à {config.apparie}" if config.apparie else "")
    try:
        asyncio.run(Client(config).executer())
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    principal()
