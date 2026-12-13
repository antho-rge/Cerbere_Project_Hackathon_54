from __future__ import annotations

import base64
import json
import math
import re
from enum import StrEnum
from typing import Any

from largebande.detection import Classement
from largebande.flux_spectre import CASES_MAX, REPERES_MAX, arrondi_demi_db


class TypeMessage(StrEnum):
    HELLO = "hello"
    PING = "ping"
    PONG = "pong"
    POSE = "pose"
    SPECTRUM = "spectrum"
    DETECTION = "detection"
    AMPLITUDE = "amplitude"
    IQ = "iq"
    BEARING = "bearing"
    CLOCK = "clock"
    TASK = "task"
    STATE = "state"
    WELCOME = "welcome"
    ERROR = "error"
    FEED = "feed"
    SPECTRUM_RELAY = "spectrumRelay"
    CAPTURE_POINT = "capturePoint"
    CAPTURE = "capture"


class ModeTache(StrEnum):
    SCAN = "scan"
    AMPLITUDE = "amplitude"
    IQ = "iq"


NOMBRE = (int, float)
CHAMPS_OBLIGATOIRES: dict[TypeMessage, dict[str, type | tuple[type, ...]]] = {
    TypeMessage.HELLO: {"nodeId": str, "name": str, "kind": str, "caps": dict},
    TypeMessage.PING: {"t0": NOMBRE},
    TypeMessage.PONG: {"t0": NOMBRE, "t1": NOMBRE, "t2": NOMBRE},
    TypeMessage.SPECTRUM: {"nodeId": str, "t": int, "centerHz": NOMBRE, "spanHz": NOMBRE, "binsDb": list,
                           "noiseFloorDb": NOMBRE},
    TypeMessage.DETECTION: {"nodeId": str, "t": int, "freqHz": NOMBRE, "bwHz": NOMBRE, "rssiDb": NOMBRE,
                            "snrDb": NOMBRE, "signature": str, "confidence": NOMBRE},
    TypeMessage.AMPLITUDE: {"nodeId": str, "t0": int, "dtMs": NOMBRE, "freqHz": NOMBRE, "bwHz": NOMBRE,
                            "samplesDb": list},
    TypeMessage.IQ: {"nodeId": str, "t0": int, "centerHz": NOMBRE, "rateHz": NOMBRE, "format": str, "dataB64": str},
    TypeMessage.BEARING: {"nodeId": str, "t": int, "freqHz": NOMBRE, "azimuthDeg": NOMBRE, "sigmaDeg": NOMBRE,
                          "method": str},
    TypeMessage.CLOCK: {"nodeId": str, "offsetMs": NOMBRE, "delayMs": NOMBRE},
    TypeMessage.CAPTURE: {"nodeId": str, "t": int, "captureId": str, "centerHz": NOMBRE, "rateHz": NOMBRE,
                          "format": str, "dataB64": str},
    TypeMessage.TASK: {"taskId": str, "mode": str, "centerHz": NOMBRE, "spanHz": NOMBRE, "durationMs": NOMBRE},
}

SIGNATURES = {"elrs", "crossfire", "dji", "wifi", "analog-video", "unknown"}
FORMATS_IQ = {"cu8", "cs8", "cs16"}
KINDS = {"phone", "sdr", "central", "sim", "ui"}
METHODES_RELEVEMENT = {"sweep", "antenna"}
CHAMPS_LISTE_NOMBRES = {"binsDb", "samplesDb", "maxDb"}
SOURCES_DISTANCE = {"passive", "radar", "fused"}
RYTHMES_EMISSION = {"continuous", "bursty"}
FAMILLES_SIGNAL = {"dji-ocusync", "wifi", "analog-video", "fhss-chirp", "fhss-fsk", "ofdm", "unknown"}
MOTIF_IDENTIFIANT_CAPTURE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
OCTETS_MAX_CAPTURE = 1_048_576


class MessageInvalide(ValueError):
    pass


def verifier_nombres(message: dict[str, Any]) -> None:
    for champ, valeur in message.items():
        if champ in CHAMPS_LISTE_NOMBRES and isinstance(valeur, list):
            if not all(isinstance(v, NOMBRE) and not isinstance(v, bool) and math.isfinite(v) for v in valeur):
                raise MessageInvalide(f"{message['type']} : {champ} contient une valeur non finie")
        elif isinstance(valeur, float) and not math.isfinite(valeur):
            raise MessageInvalide(f"{message['type']} : {champ} non fini")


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
    if type_message is TypeMessage.HELLO and not isinstance(message.get("token", ""), str):
        raise MessageInvalide("hello : token doit être une chaîne")
    if type_message is TypeMessage.BEARING and message["method"] not in METHODES_RELEVEMENT:
        raise MessageInvalide(f"méthode de relèvement inconnue : {message['method']}")
    if type_message is TypeMessage.CAPTURE_POINT and not isinstance(message.get("point", False), (dict, type(None))):
        raise MessageInvalide("capturePoint : champ point absent, ni objet ni null")
    if type_message is TypeMessage.TASK and message["mode"] not in set(ModeTache):
        raise MessageInvalide(f"mode de tâche inconnu : {message['mode']}")
    if type_message is TypeMessage.DETECTION:
        verifier_complements_detection(message)
    if type_message is TypeMessage.CAPTURE:
        verifier_capture(message)
    if type_message is TypeMessage.SPECTRUM:
        verifier_spectre(message)
    verifier_nombres(message)
    return message


def verifier_analyse(analyse: Any, contexte: str) -> None:
    if not isinstance(analyse, dict):
        raise MessageInvalide(f"{contexte} : analysis doit être un objet")
    if analyse.get("family") not in FAMILLES_SIGNAL:
        raise MessageInvalide(f"{contexte} : famille inconnue {analyse.get('family')!r}")
    if not isinstance(analyse.get("label"), str):
        raise MessageInvalide(f"{contexte} : analysis.label absent")
    for champ in ("t", "confidence"):
        valeur = analyse.get(champ)
        if isinstance(valeur, bool) or not isinstance(valeur, NOMBRE):
            raise MessageInvalide(f"{contexte} : analysis.{champ} absent ou non numérique")


def verifier_complements_detection(message: dict[str, Any]) -> None:
    if "rangeSource" in message and message["rangeSource"] not in SOURCES_DISTANCE:
        raise MessageInvalide(f"detection : rangeSource inconnu {message['rangeSource']!r}")
    if "emission" in message and message["emission"] not in RYTHMES_EMISSION:
        raise MessageInvalide(f"detection : emission inconnue {message['emission']!r}")
    if "isCalibrated" in message and not isinstance(message["isCalibrated"], bool):
        raise MessageInvalide("detection : isCalibrated doit être un booléen")
    for champ in ("radialSpeedMs", "radialSpeedSigmaMs", "rangeM", "rangeSigmaM"):
        valeur = message.get(champ)
        if champ in message and (isinstance(valeur, bool) or not isinstance(valeur, NOMBRE)):
            raise MessageInvalide(f"detection : {champ} non numérique")
    if "analysis" in message:
        verifier_analyse(message["analysis"], "detection")


def verifier_spectre(message: dict[str, Any]) -> None:
    if len(message["binsDb"]) > CASES_MAX:
        raise MessageInvalide(f"spectrum : {len(message['binsDb'])} cases ({CASES_MAX} au plus)")
    if "band" in message and (not isinstance(message["band"], str) or not message["band"]):
        raise MessageInvalide("spectrum : band doit être une chaîne non vide")
    reperes = message.get("marks", [])
    if not isinstance(reperes, list) or len(reperes) > REPERES_MAX:
        raise MessageInvalide(f"spectrum : marks doit être une liste de {REPERES_MAX} repères au plus")
    for marque in reperes:
        frequence = marque.get("freqHz") if isinstance(marque, dict) else None
        if isinstance(frequence, bool) or not isinstance(frequence, NOMBRE) or not isinstance(marque.get("label"), str):
            raise MessageInvalide("spectrum : repère sans freqHz numérique ni label")


def verifier_capture(message: dict[str, Any]) -> None:
    if not MOTIF_IDENTIFIANT_CAPTURE.match(message["captureId"]):
        raise MessageInvalide(f"capture : captureId invalide {message['captureId']!r}")
    if message["format"] not in FORMATS_IQ:
        raise MessageInvalide(f"capture : format I/Q inconnu {message['format']}")
    try:
        octets = len(base64.b64decode(message["dataB64"], validate=True))
    except ValueError as erreur:
        raise MessageInvalide("capture : dataB64 n'est pas du base64") from erreur
    if octets == 0 or octets > OCTETS_MAX_CAPTURE:
        raise MessageInvalide(f"capture : {octets} octets de données (1 Mio au plus)")
    if "analysis" in message:
        verifier_analyse(message["analysis"], "capture")


def encoder(message: dict[str, Any]) -> str:
    return json.dumps(valider(message), separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def decoder(texte: str) -> dict[str, Any]:
    message = json.loads(texte)
    if not isinstance(message, dict):
        raise MessageInvalide("le message n'est pas un objet JSON")
    return valider(message)


def arrondir(valeurs, decimales: int = 1) -> list[float]:
    return [round(float(v), decimales) for v in valeurs]


def hello(noeud_id: str, nom: str, apparie: str | None, caps: dict[str, Any],
          jeton: str | None = None) -> dict[str, Any]:
    message = {"type": TypeMessage.HELLO.value, "nodeId": noeud_id, "name": nom, "kind": "sdr",
               "agentClass": "sdr-wide", "caps": caps}
    if apparie:
        message["pairedWith"] = apparie
    if jeton:
        message["token"] = jeton
    return message


def ping(t0: int) -> dict[str, Any]:
    return {"type": TypeMessage.PING.value, "t0": t0}


def horloge(noeud_id: str, decalage_ms: float, aller_retour_ms: float) -> dict[str, Any]:
    return {"type": TypeMessage.CLOCK.value, "nodeId": noeud_id, "offsetMs": round(decalage_ms, 1),
            "delayMs": round(aller_retour_ms, 1)}


def arrondir_demi(valeurs) -> list[float]:
    return [arrondi_demi_db(valeur) for valeur in valeurs]


def spectre(noeud_id: str, t: int, bas_hz: float, haut_hz: float, bins_db, plancher_db: float, max_db,
            rbw_hz: float, bande: str, reperes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"type": TypeMessage.SPECTRUM.value, "nodeId": noeud_id, "t": t, "centerHz": int((bas_hz + haut_hz) / 2),
            "spanHz": int(haut_hz - bas_hz), "binsDb": arrondir_demi(bins_db),
            "noiseFloorDb": round(float(plancher_db), 1), "maxDb": arrondir_demi(max_db),
            "rbwHz": round(float(rbw_hz), 1), "band": bande, "marks": (reperes or [])[:REPERES_MAX]}


def detection(noeud_id: str, t: int, classement: Classement) -> dict[str, Any]:
    bloc = classement.bloc
    return {
        "type": TypeMessage.DETECTION.value, "nodeId": noeud_id, "t": t,
        "freqHz": int(bloc.centre_hz), "bwHz": int(bloc.largeur_hz),
        "rssiDb": round(bloc.puissance_db, 1), "snrDb": round(bloc.snr_db, 1),
        "signature": classement.signature.value, "confidence": classement.confiance,
        "source": "sdr", "hint": classement.indice, "dutyCycle": round(bloc.occupation, 2),
        "hops": classement.sauts, "wifiGridOffsetHz": int(classement.ecart_grille_hz),
        "widthClassMhz": classement.classe_largeur_mhz, "scores": classement.scores,
    }


def amplitude(noeud_id: str, t0: int, dt_ms: float, freq_hz: float, largeur_hz: float, echantillons_db,
              plancher_db: float | None, suivi_hz: float | None = None,
              signature_suivie: str | None = None) -> dict[str, Any]:
    message = {"type": TypeMessage.AMPLITUDE.value, "nodeId": noeud_id, "t0": t0, "dtMs": round(dt_ms, 2),
               "freqHz": int(freq_hz), "bwHz": int(largeur_hz), "samplesDb": arrondir(echantillons_db)}
    if plancher_db is not None and math.isfinite(plancher_db):
        message["noiseFloorDb"] = round(float(plancher_db), 1)
    if suivi_hz is not None:
        message["followedHz"] = int(suivi_hz)
        message["followedSignature"] = signature_suivie
    return message


def iq(noeud_id: str, t0: int, centre_hz: float, debit_hz: float, format_iq: str, octets: bytes, sequence: int,
       echelle: float) -> dict[str, Any]:
    return {"type": TypeMessage.IQ.value, "nodeId": noeud_id, "t0": t0, "centerHz": int(centre_hz),
            "rateHz": int(debit_hz), "format": format_iq, "dataB64": base64.b64encode(octets).decode("ascii"),
            "seq": sequence, "scale": echelle}


def relevement(noeud_id: str, t: int, freq_hz: float, azimut_deg: float, sigma_deg: float,
               details: dict[str, Any]) -> dict[str, Any]:
    return {"type": TypeMessage.BEARING.value, "nodeId": noeud_id, "t": t, "freqHz": int(freq_hz),
            "azimuthDeg": round(azimut_deg % 360.0, 1), "sigmaDeg": round(sigma_deg, 1), "method": "antenna",
            **details}
