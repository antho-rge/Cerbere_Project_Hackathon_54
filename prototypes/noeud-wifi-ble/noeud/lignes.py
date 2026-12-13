from __future__ import annotations

import json
from dataclasses import replace

from noeud.agregateur import Agregateur
from remoteid.astm import DecodeError
from remoteid.transports import Transport, decode_ble_service_data, decode_wifi_frame

LEGACY_SERVICE_DATA_MAX = 27


def ble_transport(payload: bytes) -> Transport:
    return Transport.BLE_LONG_RANGE if len(payload) > LEGACY_SERVICE_DATA_MAX else Transport.BLE_LEGACY


def handle_line(agregateur: Agregateur, line: str, t: int) -> list[dict]:
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return []
    if not isinstance(event, dict):
        return []
    try:
        return dispatch(agregateur, event, t)
    except (DecodeError, ValueError, KeyError, IndexError):
        return []


def dispatch(agregateur: Agregateur, event: dict, t: int) -> list[dict]:
    source = event.get("src")
    rssi = float(event.get("rssi", -100))
    if source == "ble":
        payload = bytes.fromhex(event["hex"])
        frame = replace(decode_ble_service_data(payload, ble_transport(payload)), mac=event.get("mac"))
        return agregateur.remote_id_frame(frame, rssi, t)
    if source == "wifi":
        frame = decode_wifi_frame(bytes.fromhex(event["hex"]))
        if frame is None:
            return []
        return agregateur.remote_id_frame(replace(frame, channel=event.get("ch") or frame.channel), rssi, t)
    if source == "ap":
        return agregateur.access_point(event["mac"], event.get("ssid"), event.get("ch"), rssi, t)
    return []
