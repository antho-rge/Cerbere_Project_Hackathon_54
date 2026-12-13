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

from largebande import protocole
from largebande.protocole import MessageInvalide

TYPES_ATTENDUS = ("hello", "ping", "clock", "spectrum", "detection", "amplitude", "iq")
PLAN_BALAYAGE_HZ = [[2_400_000_000, 2_483_500_000], [5_725_000_000, 5_875_000_000], [862_900_000, 870_000_000]]
SNR_DECLENCHEMENT_DB = 10.0
LARGEUR_TACHE_HZ = 20_000_000
DUREE_AMPLITUDE_MS = 4000
DUREE_IQ_MS = 4000
REPOS_APRES_CYCLE_S = 3.0
OCTETS_PAR_ECHANTILLON = {"cu8": 2, "cs8": 2, "cs16": 4}
INTERVALLE_CAPTURES_PAR_EMETTEUR_S = 60.0
PAS_EMETTEUR_HZ = 5e6
CHAMPS_ENRICHIS = ("rangeSource", "radialSpeedMs", "emission", "isCalibrated", "analysis")
REFUS_JETON = "jeton refusé : connexion fermée"
JETON_REQUIS = "jeton requis : envoyer hello avec token d'abord"


def maintenant_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class EtatNoeud:
    nom: str = "?"
    phase: str = "scan"
    numero_tache: int = 0
    reprise_s: float = 0.0
    fin_phase_s: float = 0.0
    cible_hz: float = 0.0
    compteurs: Counter = field(default_factory=Counter)

    def nouvelle_tache(self, mode: str, centre_hz: float, largeur_hz: float, duree_ms: int) -> dict:
        self.numero_tache += 1
        self.phase = mode
        tache = {"type": "task", "taskId": f"t-{self.numero_tache}", "mode": mode, "centerHz": int(centre_hz),
                 "spanHz": int(largeur_hz), "durationMs": duree_ms}
        if mode == "scan":
            tache["scanPlanHz"] = PLAN_BALAYAGE_HZ
        return tache


class ServeurBouchon:
    def __init__(self, avec_scenario: bool = True, bavard: bool = False, jeton: str | None = None,
                 point: dict | None = None, types_attendus: tuple[str, ...] = TYPES_ATTENDUS,
                 exige_dji: bool = True) -> None:
        self.avec_scenario = avec_scenario
        self.bavard = bavard
        self.jeton = jeton
        self.point = point
        self.types_attendus = types_attendus
        self.exige_dji = exige_dji
        self.refus = 0
        self.points_envoyes = 0
        self.compteurs: Counter = Counter()
        self.signatures: Counter = Counter()
        self.invalides = 0
        self.hellos: list[dict] = []
        self.noeuds: dict[str, EtatNoeud] = defaultdict(EtatNoeud)
        self.enrichissements: Counter = Counter()
        self.familles: Counter = Counter()
        self.octets_captures = 0
        self.captures_trop_rapprochees = 0
        self.spectres_par_bande: Counter = Counter()
        self.reperes_par_bande: Counter = Counter()
        self.spectres_sans_bande = 0
        self.derniere_capture: dict[tuple[str, int], float] = {}

    async def accueillir(self, prise) -> None:
        identifiant = "?"
        est_autorise = self.jeton is None
        try:
            async for texte in prise:
                try:
                    message = protocole.decoder(texte)
                except (MessageInvalide, json.JSONDecodeError) as erreur:
                    self.invalides += 1
                    print(f"!! message invalide : {erreur}")
                    continue
                if not est_autorise:
                    if message["type"] != "hello":
                        await prise.send(json.dumps({"type": "error", "reason": JETON_REQUIS}))
                        continue
                    if message.get("token") != self.jeton:
                        self.refus += 1
                        print(f"!! hello {message.get('nodeId')} refusé : jeton absent ou faux")
                        await prise.send(json.dumps({"type": "error", "reason": REFUS_JETON}))
                        await prise.close()
                        return
                    est_autorise = True
                self.compteurs[message["type"]] += 1
                identifiant = message.get("nodeId", identifiant)
                for reponse in self.traiter(identifiant, message):
                    await prise.send(json.dumps(reponse, ensure_ascii=False))
        except websockets.ConnectionClosed:
            pass
        print(f"-- {identifiant} déconnecté")

    def point_pour(self, identifiant: str) -> dict | None:
        if self.point is None:
            return None
        self.points_envoyes += 1
        point = {"targetNodeId": identifiant, "markedBy": "t-bouchon", "markedT": maintenant_ms(), **self.point}
        print(f">> capturePoint pour {identifiant} : « {point['name']} » {point['lat']}, {point['lon']}")
        return {"type": "capturePoint", "point": point}

    def traiter(self, identifiant: str, message: dict) -> list[dict]:
        type_message = message["type"]
        etat = self.noeuds[identifiant]
        etat.compteurs[type_message] += 1
        if type_message == "ping":
            t = maintenant_ms()
            return [{"type": "pong", "t0": message["t0"], "t1": t, "t2": t}]
        if type_message == "hello":
            self.hellos.append(message)
            etat.nom = message["name"]
            print(f"<< hello {identifiant} « {etat.nom} » kind={message['kind']} agentClass={message.get('agentClass')}"
                  f" pairedWith={message.get('pairedWith')} caps={json.dumps(message['caps'], ensure_ascii=False)}")
            reponses = [etat.nouvelle_tache("scan", 868_000_000, 2_400_000, 0)] if self.avec_scenario else []
            point = self.point_pour(identifiant)
            return reponses + ([point] if point else [])
        if type_message == "detection":
            self.signatures[message["signature"]] += 1
            self.compter_enrichissements(message)
        if type_message == "capture":
            self.compter_capture(identifiant, message)
        if type_message == "spectrum":
            self.compter_spectre(identifiant, message)
        afficheur = getattr(self, f"afficher_{type_message}", None)
        if afficheur:
            afficheur(identifiant, message, etat)
        return self.faire_avancer(etat, message)

    def compter_enrichissements(self, message: dict) -> None:
        for champ in CHAMPS_ENRICHIS:
            if champ in message:
                self.enrichissements[champ] += 1
        if "rangeSource" in message:
            self.enrichissements[f"rangeSource={message['rangeSource']}"] += 1
        if "analysis" in message:
            self.familles[message["analysis"]["family"]] += 1

    def compter_spectre(self, identifiant: str, message: dict) -> None:
        bande = message.get("band")
        if bande is None:
            self.spectres_sans_bande += 1
            return
        self.spectres_par_bande[f"{identifiant}/{bande}"] += 1
        self.reperes_par_bande[f"{identifiant}/{bande}"] += len(message.get("marks") or [])

    def compter_capture(self, identifiant: str, message: dict) -> None:
        self.octets_captures += len(base64.b64decode(message["dataB64"]))
        cle = (identifiant, round(message.get("freqHz", message["centerHz"]) / PAS_EMETTEUR_HZ))
        maintenant = time.monotonic()
        if maintenant - self.derniere_capture.get(cle, -INTERVALLE_CAPTURES_PAR_EMETTEUR_S) < INTERVALLE_CAPTURES_PAR_EMETTEUR_S:
            self.captures_trop_rapprochees += 1
            print(f"!! capture {message['captureId']} : moins de 60 s après la précédente sur le même émetteur")
        self.derniere_capture[cle] = maintenant

    def faire_avancer(self, etat: EtatNoeud, message: dict) -> list[dict]:
        if not self.avec_scenario:
            return []
        maintenant = time.monotonic()
        if (message["type"] == "detection" and etat.phase == "scan" and maintenant > etat.reprise_s
                and message["signature"] == "dji" and message["snrDb"] >= SNR_DECLENCHEMENT_DB):
            etat.cible_hz = message["freqHz"]
            etat.fin_phase_s = maintenant + DUREE_AMPLITUDE_MS / 1000
            tache = etat.nouvelle_tache("amplitude", etat.cible_hz, LARGEUR_TACHE_HZ, DUREE_AMPLITUDE_MS)
            print(f">> tâche {tache['taskId']} amplitude sur {etat.cible_hz / 1e6:.1f} MHz")
            return [tache]
        if etat.phase == "amplitude" and maintenant >= etat.fin_phase_s:
            etat.fin_phase_s = maintenant + DUREE_IQ_MS / 1000
            tache = etat.nouvelle_tache("iq", etat.cible_hz, LARGEUR_TACHE_HZ, DUREE_IQ_MS)
            print(f">> tâche {tache['taskId']} iq sur {etat.cible_hz / 1e6:.1f} MHz")
            return [tache]
        if etat.phase == "iq" and maintenant >= etat.fin_phase_s:
            etat.reprise_s = maintenant + REPOS_APRES_CYCLE_S
            tache = etat.nouvelle_tache("scan", 868_000_000, 2_400_000, 0)
            print(f">> tâche {tache['taskId']} retour au balayage")
            return [tache]
        return []

    def afficher_spectrum(self, identifiant: str, message: dict, etat: EtatNoeud) -> None:
        if etat.compteurs["spectrum"] % 4 != 1 and not self.bavard:
            return
        crete = max(message.get("maxDb") or message["binsDb"])
        reperes = ", ".join(f"{marque['label']} {marque['freqHz'] / 1e6:.0f}" for marque in message.get("marks") or [])
        print(f"<< spectrum {identifiant} bande {message.get('band')} [{reperes}] {len(message['binsDb'])} points de "
              f"{message.get('rbwHz', 0) / 1e3:.0f} kHz, {message['centerHz'] / 1e6:.0f} MHz ± {message['spanHz'] / 2e6:.0f} MHz, "
              f"plancher {message['noiseFloorDb']} dB, crête {crete} dB")

    def afficher_detection(self, identifiant: str, message: dict, etat: EtatNoeud) -> None:
        print(f"<< detection {identifiant} {message['signature']} ({message.get('hint')}) {message['freqHz'] / 1e6:.1f} MHz"
              f" largeur {message['bwHz'] / 1e6:.1f} MHz snr {message['snrDb']} dB conf {message['confidence']}"
              f" occupation {message.get('dutyCycle')} sauts {message.get('hops')}"
              + "".join(f" {champ}={message[champ]}" for champ in ("rangeSource", "radialSpeedMs", "emission")
                        if champ in message)
              + (f" analyse={message['analysis']['family']}" if "analysis" in message else ""))

    def afficher_capture(self, identifiant: str, message: dict, etat: EtatNoeud) -> None:
        octets = len(base64.b64decode(message["dataB64"]))
        famille = (message.get("analysis") or {}).get("family")
        print(f"<< capture {identifiant} {message['captureId']} {message['centerHz'] / 1e6:.1f} MHz, "
              f"{message['rateHz'] / 1e6:g} MS/s {message['format']}, {octets // 1024} Kio, analyse {famille}")

    def afficher_amplitude(self, identifiant: str, message: dict, etat: EtatNoeud) -> None:
        if etat.compteurs["amplitude"] % 5 != 1 and not self.bavard:
            return
        valeurs = message["samplesDb"]
        print(f"<< amplitude {identifiant} {len(valeurs)} × {message['dtMs']} ms sur {message['freqHz'] / 1e6:.1f} MHz,"
              f" max {max(valeurs)} dB, plancher {message.get('noiseFloorDb')} dB")

    def afficher_iq(self, identifiant: str, message: dict, etat: EtatNoeud) -> None:
        octets = base64.b64decode(message["dataB64"])
        nombre = len(octets) // OCTETS_PAR_ECHANTILLON[message["format"]]
        print(f"<< iq {identifiant} seq {message.get('seq')} {nombre} éch. {message['format']} à {message['rateHz'] / 1e6:.2f} MS/s"
              f" ({nombre / message['rateHz'] * 1000:.1f} ms, {len(message['dataB64']) / 1024:.0f} Ko en base64)")

    def afficher_bearing(self, identifiant: str, message: dict, etat: EtatNoeud) -> None:
        print(f"<< bearing {identifiant} {message['azimuthDeg']}° ± {message['sigmaDeg']}° sur {message['freqHz'] / 1e6:.1f} MHz")

    def est_complet(self) -> bool:
        return (all(self.compteurs[t] > 0 for t in self.types_attendus) and self.invalides == 0
                and self.captures_trop_rapprochees == 0 and (self.signatures["dji"] > 0 or not self.exige_dji))

    def bilan(self) -> bool:
        print("\n=== bilan du serveur bouchon ===")
        for type_message in self.types_attendus:
            print(f"  {type_message:<10} {self.compteurs[type_message]}")
        print(f"  signatures {dict(self.signatures)}")
        print(f"  invalides  {self.invalides}")
        if self.enrichissements:
            print(f"  détections enrichies {dict(self.enrichissements)}")
            print(f"  familles analysées {dict(self.familles)}")
        if self.spectres_par_bande or self.spectres_sans_bande:
            print(f"  spectres par bande {dict(self.spectres_par_bande)}, sans bande {self.spectres_sans_bande}")
            print(f"  repères reçus par bande {dict(self.reperes_par_bande)}")
        if self.compteurs["capture"]:
            print(f"  captures {self.compteurs['capture']} ({self.octets_captures // 1024} Kio), "
                  f"trop rapprochées {self.captures_trop_rapprochees}")
        if self.jeton is not None:
            print(f"  hellos refusés (jeton) {self.refus}")
        if self.point is not None:
            print(f"  points de capture envoyés {self.points_envoyes}")
        complet = self.est_complet()
        conclusion = "OK, tous les types reçus et valides" + (", détection dji vue" if self.exige_dji else "")
        print("  RÉSULTAT :", conclusion if complet else "INCOMPLET")
        return complet


def lire_point(texte: str | None) -> dict | None:
    if not texte:
        return None
    lat, lon, *reste = [morceau.strip() for morceau in texte.split(",")]
    return {"name": reste[0] if reste else "Point bouchon", "lat": float(lat), "lon": float(lon), "altM": 160,
            "accM": 3.5, "aimAzimuthDeg": None,
            "antenna": {"kind": "omni", "gainDbi": 3, "beamwidthDeg": 360, "frontBackDb": 0},
            "antennaLabel": "Omni large bande (bouchon)"}


async def servir(hote: str, port: int, duree_s: float | None, avec_scenario: bool, bavard: bool,
                 jeton: str | None = None, point: dict | None = None,
                 types_attendus: tuple[str, ...] = TYPES_ATTENDUS) -> bool:
    serveur = ServeurBouchon(avec_scenario, bavard, jeton, point, types_attendus,
                             exige_dji=types_attendus == TYPES_ATTENDUS)
    async with websockets.serve(serveur.accueillir, hote, port, max_size=None):
        print(f"serveur bouchon à l'écoute sur ws://{hote}:{port}/ws")
        if duree_s is None:
            await asyncio.Future()
        await asyncio.sleep(duree_s)
    return serveur.bilan()


def principal() -> None:
    analyseur = argparse.ArgumentParser(description="Serveur bouchon du protocole, cycle scan → amplitude → iq")
    analyseur.add_argument("--hote", default="0.0.0.0")
    analyseur.add_argument("--port", type=int, default=8765)
    analyseur.add_argument("--duree", type=float)
    analyseur.add_argument("--sans-scenario", action="store_true")
    analyseur.add_argument("--bavard", action="store_true")
    analyseur.add_argument("--jeton", help="exige ce jeton dans hello.token, comme le serveur lancé avec JETON")
    analyseur.add_argument("--point", help="envoie un capturePoint après chaque hello : « lat,lon[,nom] »")
    analyseur.add_argument("--attendus", help="types attendus pour le bilan, séparés par des virgules")
    options = analyseur.parse_args()
    types_attendus = tuple(options.attendus.split(",")) if options.attendus else TYPES_ATTENDUS
    try:
        complet = asyncio.run(servir(options.hote, options.port, options.duree, not options.sans_scenario,
                                     options.bavard, options.jeton, lire_point(options.point), types_attendus))
    except KeyboardInterrupt:
        sys.exit(0)
    sys.exit(0 if complet else 1)


if __name__ == "__main__":
    principal()
