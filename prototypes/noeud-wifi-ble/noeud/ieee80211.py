from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from remoteid.transports import format_mac

MANAGEMENT_HEADER_SIZE = 24
BEACON_FIXED_SIZE = 12
CONTROL_WITH_TRANSMITTER = {8, 9, 10, 11, 14, 15}


class FrameKind(IntEnum):
    MANAGEMENT = 0
    CONTROL = 1
    DATA = 2


class ManagementSubtype(IntEnum):
    PROBE_RESPONSE = 5
    BEACON = 8
    ACTION = 13


@dataclass(frozen=True)
class FrameHeader:
    kind: int
    subtype: int
    receiver: str
    transmitter: str | None
    bssid: str | None

    @property
    def carries_beacon_elements(self) -> bool:
        return self.kind == FrameKind.MANAGEMENT and self.subtype in (ManagementSubtype.BEACON,
                                                                       ManagementSubtype.PROBE_RESPONSE)

    @property
    def is_action(self) -> bool:
        return self.kind == FrameKind.MANAGEMENT and self.subtype == ManagementSubtype.ACTION


def parse_header(frame: bytes) -> FrameHeader | None:
    if len(frame) < 10:
        return None
    kind = (frame[0] >> 2) & 0x3
    subtype = (frame[0] >> 4) & 0xF
    receiver = format_mac(frame[4:10])
    if kind == FrameKind.CONTROL:
        has_transmitter = subtype in CONTROL_WITH_TRANSMITTER and len(frame) >= 16
        return FrameHeader(kind, subtype, receiver, format_mac(frame[10:16]) if has_transmitter else None, None)
    if len(frame) < MANAGEMENT_HEADER_SIZE:
        return None
    transmitter = format_mac(frame[10:16])
    return FrameHeader(kind, subtype, receiver, transmitter, data_bssid(frame) if kind == FrameKind.DATA
                       else format_mac(frame[16:22]))


def data_bssid(frame: bytes) -> str | None:
    to_ds, from_ds = frame[1] & 0x1, frame[1] & 0x2
    if to_ds and from_ds:
        return None
    if to_ds:
        return format_mac(frame[4:10])
    if from_ds:
        return format_mac(frame[10:16])
    return format_mac(frame[16:22])


def beacon_elements(frame: bytes) -> bytes:
    return frame[MANAGEMENT_HEADER_SIZE + BEACON_FIXED_SIZE:]


def mac_bytes(mac: str) -> bytes:
    return bytes.fromhex(mac.replace(":", "").replace("-", ""))


def build_beacon(transmitter: str, elements: bytes, subtype: int = ManagementSubtype.BEACON) -> bytes:
    header = bytes([subtype << 4, 0, 0, 0]) + b"\xff" * 6 + mac_bytes(transmitter) * 2 + bytes(2)
    fixed = bytes(8) + (100).to_bytes(2, "little") + (0x0421).to_bytes(2, "little")
    return header + fixed + elements


def build_data(transmitter: str, receiver: str, payload: bytes, from_ds: bool = True) -> bytes:
    flags = 0x2 if from_ds else 0x1
    bssid = transmitter if from_ds else receiver
    return bytes([0x08, flags, 0, 0]) + mac_bytes(receiver) + mac_bytes(transmitter) + mac_bytes(bssid) + bytes(2) + payload


def build_control(subtype: int, receiver: str, transmitter: str | None) -> bytes:
    body = bytes([(subtype << 4) | (FrameKind.CONTROL << 2), 0, 0, 0]) + mac_bytes(receiver)
    return body + (mac_bytes(transmitter) if transmitter else b"")
