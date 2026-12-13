from __future__ import annotations

import struct
from dataclasses import dataclass

TSFT = 0
FLAGS = 1
RATE = 2
CHANNEL = 3
DBM_ANTENNA_SIGNAL = 5
DBM_ANTENNA_NOISE = 6
EXTENDED_PRESENCE = 31
FLAG_FCS_AT_END = 0x10
FLAG_BAD_FCS = 0x40
FCS_SIZE = 4
FIELD_ALIGN_AND_SIZE = {
    0: (8, 8), 1: (1, 1), 2: (1, 1), 3: (2, 4), 4: (2, 2), 5: (1, 1), 6: (1, 1), 7: (2, 2),
    8: (2, 2), 9: (2, 2), 10: (1, 1), 11: (1, 1), 12: (1, 1), 13: (1, 1), 14: (2, 2),
}


class RadiotapError(ValueError):
    pass


@dataclass(frozen=True)
class RadiotapPacket:
    frame: bytes
    freq_mhz: int | None
    rssi_dbm: float | None
    noise_dbm: float | None
    is_fcs_bad: bool


def presence_words(packet: bytes) -> list[int]:
    words = []
    offset = 4
    while True:
        if offset + 4 > len(packet):
            raise RadiotapError("mot de présence tronqué")
        word = struct.unpack_from("<I", packet, offset)[0]
        words.append(word)
        offset += 4
        if not word & (1 << EXTENDED_PRESENCE):
            return words


def parse_radiotap(packet: bytes) -> RadiotapPacket:
    if len(packet) < 8 or packet[0] != 0:
        raise RadiotapError("en-tête radiotap absent")
    header_length = struct.unpack_from("<H", packet, 2)[0]
    if header_length > len(packet):
        raise RadiotapError("en-tête radiotap plus long que le paquet")
    words = presence_words(packet)
    fields = read_first_namespace(packet, words[0], 4 + 4 * len(words), header_length)
    flags = fields.get(FLAGS, 0)
    frame = packet[header_length:]
    if flags & FLAG_FCS_AT_END and len(frame) >= FCS_SIZE:
        frame = frame[:-FCS_SIZE]
    return RadiotapPacket(
        frame=frame,
        freq_mhz=fields.get(CHANNEL),
        rssi_dbm=float(fields[DBM_ANTENNA_SIGNAL]) if DBM_ANTENNA_SIGNAL in fields else None,
        noise_dbm=float(fields[DBM_ANTENNA_NOISE]) if DBM_ANTENNA_NOISE in fields else None,
        is_fcs_bad=bool(flags & FLAG_BAD_FCS),
    )


def read_first_namespace(packet: bytes, word: int, offset: int, header_length: int) -> dict[int, int]:
    fields: dict[int, int] = {}
    for bit in range(EXTENDED_PRESENCE):
        if not word & (1 << bit):
            continue
        if bit not in FIELD_ALIGN_AND_SIZE:
            return fields
        align, size = FIELD_ALIGN_AND_SIZE[bit]
        offset = (offset + align - 1) // align * align
        if offset + size > header_length:
            return fields
        if bit == FLAGS:
            fields[FLAGS] = packet[offset]
        elif bit == CHANNEL:
            fields[CHANNEL] = struct.unpack_from("<H", packet, offset)[0]
        elif bit in (DBM_ANTENNA_SIGNAL, DBM_ANTENNA_NOISE):
            fields[bit] = struct.unpack_from("<b", packet, offset)[0]
        offset += size
    return fields


def build_radiotap(frame: bytes, freq_mhz: int, rssi_dbm: int, with_tsft: bool = False) -> bytes:
    present = (1 << FLAGS) | (1 << CHANNEL) | (1 << DBM_ANTENNA_SIGNAL)
    body = b""
    if with_tsft:
        present |= 1 << TSFT
        body += bytes(8)
    body += bytes([0, 0]) + struct.pack("<HH", freq_mhz, channel_flags(freq_mhz)) + struct.pack("<b", rssi_dbm)
    header = struct.pack("<BBHI", 0, 0, 8 + len(body), present)
    return header + body + frame


def channel_flags(freq_mhz: int) -> int:
    return 0x00A0 if freq_mhz < 3000 else 0x0140
