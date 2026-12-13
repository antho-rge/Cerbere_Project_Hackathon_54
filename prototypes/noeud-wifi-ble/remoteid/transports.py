from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from enum import StrEnum

from remoteid.astm import DecodeError, Message, decode_messages

ASTM_SERVICE_UUID16 = 0xFFFA
ASTM_SERVICE_UUID128 = "0000fffa-0000-1000-8000-00805f9b34fb"
ASTM_APP_CODE = 0x0D
ASTM_WIFI_OUI = bytes.fromhex("fa0bbc")
ASTM_WIFI_OUI_TYPE = 0x0D
VENDOR_SPECIFIC_IE = 221
SSID_IE = 0
DS_PARAMETER_IE = 3
MAC_HEADER_SIZE = 24
BEACON_FIXED_SIZE = 12
BEACON_FRAME_CONTROL = 0x80
ACTION_FRAME_CONTROL = 0xD0
PUBLIC_ACTION_CATEGORY = 0x04
VENDOR_SPECIFIC_ACTION = 0x09
WFA_OUI = bytes.fromhex("506f9a")
NAN_OUI_TYPE = 0x13
NAN_SERVICE_DESCRIPTOR_ATTRIBUTE = 0x03
NAN_SERVICE_INFO_PRESENT = 0x10
NAN_SERVICE_ID = hashlib.sha256(b"org.opendroneid.remoteid").digest()[:6]


class Transport(StrEnum):
    BLE_LEGACY = "ble4"
    BLE_LONG_RANGE = "ble5lr"
    WIFI_BEACON = "wifi-beacon"
    WIFI_NAN = "wifi-nan"


@dataclass(frozen=True)
class Frame:
    transport: Transport
    counter: int
    messages: list[Message]
    mac: str | None = None
    ssid: str | None = None
    channel: int | None = None


def decode_ble_service_data(payload: bytes, transport: Transport = Transport.BLE_LEGACY) -> Frame:
    if len(payload) < 2 or payload[0] != ASTM_APP_CODE:
        raise DecodeError("service data 0xFFFA sans code application 0x0D")
    return Frame(transport=transport, counter=payload[1], messages=decode_messages(payload[2:]))


def build_ble_service_data(counter: int, message: bytes) -> bytes:
    return bytes([ASTM_APP_CODE, counter & 0xFF]) + message


def iter_information_elements(data: bytes):
    offset = 0
    while offset + 2 <= len(data):
        element_id, length = data[offset], data[offset + 1]
        body = data[offset + 2:offset + 2 + length]
        if len(body) < length:
            return
        yield element_id, body
        offset += 2 + length


def decode_information_elements(data: bytes, mac: str | None = None) -> Frame | None:
    ssid, channel, frame = None, None, None
    for element_id, body in iter_information_elements(data):
        if element_id == SSID_IE:
            ssid = body.decode("utf-8", errors="replace")
        elif element_id == DS_PARAMETER_IE and body:
            channel = body[0]
        elif element_id == VENDOR_SPECIFIC_IE and is_astm_vendor_element(body):
            frame = Frame(Transport.WIFI_BEACON, body[4], decode_messages(body[5:]), mac)
    if frame is None:
        return None
    return Frame(frame.transport, frame.counter, frame.messages, mac, ssid, channel)


def is_astm_vendor_element(body: bytes) -> bool:
    return len(body) > 5 and body[:3] == ASTM_WIFI_OUI and body[3] == ASTM_WIFI_OUI_TYPE


def build_vendor_element(counter: int, pack: bytes) -> bytes:
    body = ASTM_WIFI_OUI + bytes([ASTM_WIFI_OUI_TYPE, counter & 0xFF]) + pack
    return bytes([VENDOR_SPECIFIC_IE, len(body)]) + body


def format_mac(raw: bytes) -> str:
    return ":".join(f"{b:02x}" for b in raw)


def decode_wifi_frame(frame: bytes) -> Frame | None:
    if len(frame) < MAC_HEADER_SIZE:
        return None
    source = format_mac(frame[10:16])
    if frame[0] == BEACON_FRAME_CONTROL:
        return decode_information_elements(frame[MAC_HEADER_SIZE + BEACON_FIXED_SIZE:], source)
    if frame[0] == ACTION_FRAME_CONTROL:
        return decode_nan_action(frame[MAC_HEADER_SIZE:], source)
    return None


def decode_nan_action(body: bytes, mac: str | None = None) -> Frame | None:
    if len(body) < 6 or body[0] != PUBLIC_ACTION_CATEGORY or body[1] != VENDOR_SPECIFIC_ACTION:
        return None
    if body[2:5] != WFA_OUI or body[5] != NAN_OUI_TYPE:
        return None
    for attribute_id, attribute in iter_nan_attributes(body[6:]):
        if attribute_id == NAN_SERVICE_DESCRIPTOR_ATTRIBUTE and attribute[:6] == NAN_SERVICE_ID:
            return decode_service_descriptor(attribute, mac)
    return None


def iter_nan_attributes(data: bytes):
    offset = 0
    while offset + 3 <= len(data):
        attribute_id = data[offset]
        length = struct.unpack_from("<H", data, offset + 1)[0]
        attribute = data[offset + 3:offset + 3 + length]
        if len(attribute) < length:
            return
        yield attribute_id, attribute
        offset += 3 + length


def decode_service_descriptor(attribute: bytes, mac: str | None) -> Frame | None:
    control = attribute[8]
    if not control & NAN_SERVICE_INFO_PRESENT:
        return None
    info_length = attribute[9]
    info = attribute[10:10 + info_length]
    return Frame(Transport.WIFI_NAN, info[0], decode_messages(info[1:]), mac)
