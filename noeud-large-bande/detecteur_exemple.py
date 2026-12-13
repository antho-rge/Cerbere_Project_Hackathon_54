from __future__ import annotations

import argparse
import json
import random
import socket
import sys
import time
from datetime import datetime, timezone
from typing import Callable

SAUTS_DJI_HZ = (2_414_500_000, 2_429_500_000, 2_444_500_000, 2_459_500_000, 2_474_500_000)
LIGNE_ABIMEE = '{"freq": 2437, "snr": '

Envoyer = Callable[[str], None]


def detection_dji(rang: int, alea: random.Random) -> dict:
    return {"freqHz": SAUTS_DJI_HZ[(rang // 6) % len(SAUTS_DJI_HZ)], "bwHz": 9_000_000,
            "rssi": round(-55 + alea.gauss(0, 2), 1), "snr": round(28 + alea.gauss(0, 2), 1),
            "label": "DJI OcuSync 2", "confidence": 0.82, "time": time.time()}


def detection_elrs(alea: random.Random) -> dict:
    return {"freq_mhz": round(2440 + alea.uniform(-30, 30), 3), "bw_khz": 500,
            "power_dbm": round(-71 + alea.gauss(0, 3), 1), "noise_dbm": -98, "type": "elrs", "score": 74,
            "timestamp": datetime.now(timezone.utc).isoformat()}


def detection_inconnue(alea: random.Random) -> dict:
    return {"frequency": "5.785 GHz", "width": 20, "level": round(-80 + alea.gauss(0, 2), 1),
            "name": "FHSS 5.8 non classé"}


def lignes_du_tour(rang: int, alea: random.Random, avec_erreurs: bool) -> list[str]:
    lignes = [json.dumps(detection_dji(rang, alea))]
    if rang % 3 == 0:
        lignes.append(json.dumps(detection_elrs(alea)))
    if rang % 5 == 0:
        lignes.append(json.dumps(detection_inconnue(alea), ensure_ascii=False))
    if avec_erreurs and rang % 7 == 3:
        lignes.append(LIGNE_ABIMEE)
        lignes.append(json.dumps({"snr": 20, "label": "dji"}))
    return lignes


def envoi_udp(port: int) -> Envoyer:
    prise = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    return lambda ligne: prise.sendto(ligne.encode("utf-8"), ("127.0.0.1", port))


def envoi_sortie(ligne: str) -> None:
    sys.stdout.write(ligne + "\n")
    sys.stdout.flush()


def principal() -> None:
    analyseur = argparse.ArgumentParser(
        description="Détecteur factice : émet des détections au format d'entrée de la source externe")
    analyseur.add_argument("--udp", type=int, help="envoie en UDP sur 127.0.0.1:PORT (sinon sortie standard)")
    analyseur.add_argument("--duree", type=float, default=20.0, help="secondes, 0 pour sans fin")
    analyseur.add_argument("--cadence", type=float, default=2.0, help="tours par seconde")
    analyseur.add_argument("--avec-erreurs", action="store_true", help="glisse des lignes illisibles")
    analyseur.add_argument("--graine", type=int, default=1)
    options = analyseur.parse_args()
    envoyer = envoi_udp(options.udp) if options.udp else envoi_sortie
    alea = random.Random(options.graine)
    debut = time.monotonic()
    rang = 0
    try:
        while options.duree <= 0 or time.monotonic() - debut < options.duree:
            for ligne in lignes_du_tour(rang, alea, options.avec_erreurs):
                envoyer(ligne)
            rang += 1
            time.sleep(1.0 / options.cadence)
    except (KeyboardInterrupt, BrokenPipeError):
        pass
    print(f"{rang} tours émis", file=sys.stderr)


if __name__ == "__main__":
    principal()
