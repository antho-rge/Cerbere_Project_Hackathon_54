from __future__ import annotations

import argparse
import asyncio
import base64
import json
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import websockets

from noeud import protocole
from noeud.protocole import MessageInvalide

TYPES_ATTENDUS = ("hello", "ping", "spectrum", "detection", "amplitude", "iq")
SCAN_CENTRE_HZ = 866_500_000
SCAN_LARGEUR_HZ = 7_000_000
SNR_DECLENCHEMENT_DB = 10.0
DUREE_AMPLITUDE_MS = 4000
DUREE_IQ_MS = 2000
LARGEUR_IQ_MAX_HZ = 2_000_000
REPOS_APRES_CYCLE_S = 3.0
OCTETS_PAR_ECHANTILLON = {"cu8": 2, "cs8": 2, "cs16": 4}


def maintenant_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class EtatNoeud:
    nom: str = "?"
    phase: str = "scan"
    numero_tache: int = 0
    reprise_s: float = 0.0
    compteurs: Counter = field(default_factory=Counter)

    def nouvelle_tache(self, mode: str, centre_hz: float, largeur_hz: float, duree_ms: int) -> dict:
        self.numero_tache += 1
        self.phase = mode
        return {"type": "task", "taskId": f"t-{self.numero_tache}", "mode": mode, "centerHz": int(centre_hz),
                "spanHz": int(largeur_hz), "durationMs": duree_ms}


class ServeurBouchon:
    def __init__(self, avec_scenario: bool, bavard: bool) -> None:
        self.avec_scenario = avec_scenario
        self.bavard = bavard
        self.compteurs: Counter = Counter()
        self.invalides = 0
        self.noeuds: dict[str, EtatNoeud] = defaultdict(EtatNoeud)

    async def accueillir(self, prise) -> None:
        identifiant = "?"
        try:
            async for texte in prise:
                try:
                    message = protocole.decoder(texte)
                except (MessageInvalide, json.JSONDecodeError) as erreur:
                    self.invalides += 1
                    print(f"!! message invalide : {erreur}")
                    continue
                self.compteurs[message["type"]] += 1
                identifiant = message.get("nodeId", identifiant)
                for reponse in self.traiter(identifiant, message):
                    await prise.send(protocole.encoder(reponse))
        except websockets.ConnectionClosed:
            pass
        print(f"-- {identifiant} déconnecté")

    def traiter(self, identifiant: str, message: dict) -> list[dict]:
        type_message = message["type"]
        etat = self.noeuds[identifiant]
        etat.compteurs[type_message] += 1
        if type_message == "ping":
            t = maintenant_ms()
            return [{"type": "pong", "t0": message["t0"], "t1": t, "t2": t}]
        if type_message == "hello":
            etat.nom = message["name"]
            print(f"<< hello {identifiant} « {etat.nom} » kind={message['kind']} pairedWith={message.get('pairedWith')}"
                  f" caps={json.dumps(message['caps'])}")
            return [etat.nouvelle_tache("scan", SCAN_CENTRE_HZ, SCAN_LARGEUR_HZ, 0)] if self.avec_scenario else []
        afficheur = getattr(self, f"afficher_{type_message}", None)
        if afficheur:
            afficheur(identifiant, message, etat)
        return self.faire_avancer(etat, message)

    def faire_avancer(self, etat: EtatNoeud, message: dict) -> list[dict]:
        if not self.avec_scenario:
            return []
        if message["type"] == "detection" and etat.phase == "scan" and time.monotonic() > etat.reprise_s \
                and message["snrDb"] >= SNR_DECLENCHEMENT_DB:
            etat.cible = (message["freqHz"], message["bwHz"])
            etat.fin_phase_s = time.monotonic() + DUREE_AMPLITUDE_MS / 1000
            tache = etat.nouvelle_tache("amplitude", message["freqHz"], message["bwHz"], DUREE_AMPLITUDE_MS)
            print(f">> tâche {tache['taskId']} amplitude sur {message['freqHz'] / 1e6:.3f} MHz, {message['bwHz'] / 1e3:.0f} kHz")
            return [tache]
        if etat.phase == "amplitude" and time.monotonic() >= etat.fin_phase_s:
            freq, largeur = etat.cible
            etat.fin_phase_s = time.monotonic() + DUREE_IQ_MS / 1000
            tache = etat.nouvelle_tache("iq", freq, min(largeur, LARGEUR_IQ_MAX_HZ), DUREE_IQ_MS)
            print(f">> tâche {tache['taskId']} iq sur {freq / 1e6:.3f} MHz, {tache['spanHz'] / 1e3:.0f} kHz")
            return [tache]
        if etat.phase == "iq" and time.monotonic() >= etat.fin_phase_s:
            etat.reprise_s = time.monotonic() + REPOS_APRES_CYCLE_S
            tache = etat.nouvelle_tache("scan", SCAN_CENTRE_HZ, SCAN_LARGEUR_HZ, 0)
            print(f">> tâche {tache['taskId']} retour au balayage")
            return [tache]
        return []

    def afficher_spectrum(self, identifiant: str, message: dict, etat: EtatNoeud) -> None:
        if etat.compteurs["spectrum"] % 5 != 1 and not self.bavard:
            return
        crete = max(message.get("maxDb") or message["binsDb"])
        print(f"<< spectrum {identifiant} {len(message['binsDb'])} points, plancher {message['noiseFloorDb']} dB,"
              f" crête max-hold {crete} dB")

    def afficher_detection(self, identifiant: str, message: dict, etat: EtatNoeud) -> None:
        print(f"<< detection {identifiant} {message['signature']} ({message.get('hint')}) {message['freqHz'] / 1e6:.3f} MHz"
              f" bw {message['bwHz'] / 1e3:.0f} kHz rssi {message['rssiDb']} dB snr {message['snrDb']} dB"
              f" conf {message['confidence']} canaux {message.get('channels')} rafale {message.get('burstMs')} ms"
              f" période {message.get('periodMs')} ms")

    def afficher_amplitude(self, identifiant: str, message: dict, etat: EtatNoeud) -> None:
        valeurs = message["samplesDb"]
        print(f"<< amplitude {identifiant} {len(valeurs)} × {message['dtMs']} ms, min {min(valeurs)} max {max(valeurs)} dB,"
              f" plancher {message.get('noiseFloorDb')} dB")

    def afficher_iq(self, identifiant: str, message: dict, etat: EtatNoeud) -> None:
        octets = base64.b64decode(message["dataB64"])
        nombre = len(octets) // OCTETS_PAR_ECHANTILLON[message["format"]]
        print(f"<< iq {identifiant} seq {message.get('seq')} {nombre} éch. à {message['rateHz'] / 1e6:.3f} MS/s"
              f" ({nombre / message['rateHz'] * 1000:.1f} ms, {len(message['dataB64']) / 1024:.0f} Ko en base64)")

    def bilan(self) -> bool:
        print("\n=== bilan du serveur bouchon ===")
        for type_message in TYPES_ATTENDUS:
            print(f"  {type_message:<10} {self.compteurs[type_message]}")
        print(f"  invalides  {self.invalides}")
        complet = all(self.compteurs[t] > 0 for t in TYPES_ATTENDUS) and self.invalides == 0
        print("  RÉSULTAT :", "OK, tous les types de message reçus et valides" if complet else "INCOMPLET")
        return complet


async def servir(hote: str, port: int, duree_s: float | None, avec_scenario: bool, bavard: bool) -> bool:
    serveur = ServeurBouchon(avec_scenario, bavard)
    async with websockets.serve(serveur.accueillir, hote, port, max_size=None):
        print(f"serveur bouchon à l'écoute sur ws://{hote}:{port}/ws")
        if duree_s is None:
            await asyncio.Future()
        await asyncio.sleep(duree_s)
    return serveur.bilan()


def principal() -> None:
    analyseur = argparse.ArgumentParser(description="Serveur bouchon qui parle le protocole v1")
    analyseur.add_argument("--hote", default="0.0.0.0")
    analyseur.add_argument("--port", type=int, default=8765)
    analyseur.add_argument("--duree", type=float, help="s'arrête après N secondes et affiche le bilan")
    analyseur.add_argument("--sans-scenario", action="store_true", help="écoute seulement, n'envoie aucune tâche")
    analyseur.add_argument("--bavard", action="store_true", help="affiche chaque spectre")
    options = analyseur.parse_args()
    try:
        complet = asyncio.run(servir(options.hote, options.port, options.duree, not options.sans_scenario,
                                     options.bavard))
    except KeyboardInterrupt:
        sys.exit(0)
    sys.exit(0 if complet else 1)


if __name__ == "__main__":
    principal()
