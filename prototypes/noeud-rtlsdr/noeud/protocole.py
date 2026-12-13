from __future__ import annotations

import base64
import json
from enum import StrEnum
from typing import Any

from noeud.signature import Candidat


class TypeMessage(StrEnum):
    HELLO = "hello"
    PING = "ping"
    PONG = "pong"
    POSE = "pose"
    SPECTRUM = "spectrum"
    DETECTION = "detection"
    AMPLITUDE = "amplitude"
    IQ = "iq"
    TASK = "task"
    STATE = "state"
    CLOCK = "clock"


class ModeTache(StrEnum):
    SCAN = "scan"
    AMPLITUDE = "amplitude"
    IQ = "iq"


CHAMPS_OBLIGATOIRES: dict[TypeMessage, dict[str, type | tuple[type, ...]]] = {
    TypeMessage.HELLO: {"nodeId": str, "name": str, "kind": str, "caps": dict},
    TypeMessage.PING: {"t0": (int, float)},
    TypeMessage.PONG: {"t0": (int, float), "t1": (int, float), "t2": (int, float)},
    TypeMessage.SPECTRUM: {"nodeId": str, "t": int, "centerHz": (int, float), "spanHz": (int, float),
                           "binsDb": list, "noiseFloorDb": (int, float)},
    TypeMessage.DETECTION: {"nodeId": str, "t": int, "freqHz": (int, float), "bwHz": (int, float),
                            "rssiDb": (int, float), "snrDb": (int, float), "signature": str,
                            "confidence": (int, float)},
    TypeMessage.AMPLITUDE: {"nodeId": str, "t0": int, "dtMs": (int, float), "freqHz": (int, float),
                            "bwHz": (int, float), "samplesDb": list},
    TypeMessage.IQ: {"nodeId": str, "t0": int, "centerHz": (int, float), "rateHz": (int, float),
                     "format": str, "dataB64": str},
    TypeMessage.CLOCK: {"nodeId": str, "offsetMs": (int, float), "delayMs": (int, float)},
    TypeMessage.TASK: {"taskId": str, "mode": str, "centerHz": (int, float), "spanHz": (int, float),
                       "durationMs": (int, float)},
}

SIGNATURES = {"elrs", "crossfire", "dji", "wifi", "analog-video", "unknown"}
FORMATS_IQ = {"cu8", "cs8", "cs16"}
KINDS = {"phone", "sdr", "central", "sim", "ui"}


class MessageInvalide(ValueError):
    pass


def valider(message: dict[str, Any]) -> dict[str, Any]:
    try:
        type_message = TypeMessage(message.get("type"))
    except ValueError as erreur:
        raise MessageInvalide(f"type inconnu : {message.get('type')!r}") from erreur
    for champ, types in CHAMPS_OBLIGATOIRES.get(type_message, {}).items():
        if champ not in message:
            raise MessageInvalide(f"{type_message} : champ {champ} absent")
        valeur = message[champ]
        if isinstance(valeur, bool) or not isinstance(valeur, types):
            raise MessageInvalide(f"{type_message} : champ {champ} de type {type(valeur).__name__}")
    if type_message is TypeMessage.DETECTION and message["signature"] not in SIGNATURES:
        raise MessageInvalide(f"signature inconnue : {message['signature']}")
    if type_message is TypeMessage.IQ and message["format"] not in FORMATS_IQ:
        raise MessageInvalide(f"format I/Q inconnu : {message['format']}")
    if type_message is TypeMessage.HELLO and message["kind"] not in KINDS:
        raise MessageInvalide(f"kind inconnu : {message['kind']}")
    if type_message is TypeMessage.TASK and message["mode"] not in set(ModeTache):
        raise MessageInvalide(f"mode de tâche inconnu : {message['mode']}")
    return message


def encoder(message: dict[str, Any]) -> str:
    return json.dumps(valider(message), separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def decoder(texte: str) -> dict[str, Any]:
    message = json.loads(texte)
    if not isinstance(message, dict):
        raise MessageInvalide("le message n'est pas un objet JSON")
    return valider(message)


def arrondir(valeurs, decimales: int = 1) -> list[float]:
    return [round(float(v), decimales) for v in valeurs]


def hello(noeud_id: str, nom: str, apparie: str | None, caps: dict[str, Any]) -> dict[str, Any]:
    message = {"type": TypeMessage.HELLO.value, "nodeId": noeud_id, "name": nom, "kind": "sdr", "caps": caps}
    if apparie:
        message["pairedWith"] = apparie
    return message


def ping(t0: int) -> dict[str, Any]:
    return {"type": TypeMessage.PING.value, "t0": t0}


def horloge(noeud_id: str, decalage_ms: float, aller_retour_ms: float) -> dict[str, Any]:
    return {"type": TypeMessage.CLOCK.value, "nodeId": noeud_id, "offsetMs": round(decalage_ms, 1),
            "delayMs": round(aller_retour_ms, 1)}


def spectre(noeud_id: str, t: int, centre_hz: float, largeur_hz: float, bins_db, plancher_db: float,
            max_db=None) -> dict[str, Any]:
    message = {"type": TypeMessage.SPECTRUM.value, "nodeId": noeud_id, "t": t, "centerHz": int(centre_hz),
               "spanHz": int(largeur_hz), "binsDb": arrondir(bins_db), "noiseFloorDb": round(float(plancher_db), 1)}
    if max_db is not None:
        message["maxDb"] = arrondir(max_db)
    return message


def detection(noeud_id: str, t: int, candidat: Candidat) -> dict[str, Any]:
    return {
        "type": TypeMessage.DETECTION.value, "nodeId": noeud_id, "t": t,
        "freqHz": int(candidat.freq_hz), "bwHz": int(candidat.largeur_hz),
        "rssiDb": round(candidat.rssi_db, 1), "snrDb": round(candidat.snr_db, 1),
        "signature": candidat.signature.value, "confidence": candidat.confiance,
        "hint": candidat.indice.value, "hopping": candidat.saut_de_frequence, "channels": candidat.canaux,
        "burstMs": round(candidat.duree_rafale_ms, 2),
        "periodMs": None if candidat.periode_ms is None else round(candidat.periode_ms, 2),
        "bursts": candidat.nombre_rafales,
    }


def amplitude(noeud_id: str, t0: int, dt_ms: float, freq_hz: float, largeur_hz: float, echantillons_db,
              plancher_db: float | None = None) -> dict[str, Any]:
    message = {"type": TypeMessage.AMPLITUDE.value, "nodeId": noeud_id, "t0": t0, "dtMs": dt_ms,
               "freqHz": int(freq_hz), "bwHz": int(largeur_hz), "samplesDb": arrondir(echantillons_db)}
    if plancher_db is not None:
        message["noiseFloorDb"] = round(float(plancher_db), 1)
    return message


def iq(noeud_id: str, t0: int, centre_hz: float, debit_hz: float, format_iq: str, octets: bytes,
       sequence: int) -> dict[str, Any]:
    return {"type": TypeMessage.IQ.value, "nodeId": noeud_id, "t0": t0, "centerHz": int(centre_hz),
            "rateHz": int(debit_hz), "format": format_iq, "dataB64": base64.b64encode(octets).decode("ascii"),
            "seq": sequence}
