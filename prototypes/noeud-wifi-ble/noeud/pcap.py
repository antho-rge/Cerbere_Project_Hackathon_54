from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import BinaryIO, Iterator

LINKTYPE_IEEE802_11 = 105
LINKTYPE_RADIOTAP = 127
PCAP_MAGIC_MICRO = 0xA1B2C3D4
PCAP_MAGIC_NANO = 0xA1B23C4D
PCAPNG_SECTION_HEADER = 0x0A0D0D0A
PCAPNG_INTERFACE = 0x00000001
PCAPNG_SIMPLE_PACKET = 0x00000003
PCAPNG_ENHANCED_PACKET = 0x00000006
PCAPNG_BYTE_ORDER_MAGIC = 0x1A2B3C4D
PCAPNG_TSRESOL_OPTION = 9


class PcapError(ValueError):
    pass


@dataclass(frozen=True)
class CapturedPacket:
    t_ms: float
    linktype: int
    data: bytes


def read_packets(stream: BinaryIO) -> Iterator[CapturedPacket]:
    head = stream.read(4)
    if len(head) < 4:
        return
    if struct.unpack("<I", head)[0] == PCAPNG_SECTION_HEADER:
        yield from read_pcapng(stream, head)
    else:
        yield from read_classic(stream, head)


def read_classic(stream: BinaryIO, magic: bytes) -> Iterator[CapturedPacket]:
    for order in ("<", ">"):
        value = struct.unpack(order + "I", magic)[0]
        if value in (PCAP_MAGIC_MICRO, PCAP_MAGIC_NANO):
            break
    else:
        raise PcapError("ni pcap ni pcapng")
    divisor = 1e6 if value == PCAP_MAGIC_NANO else 1e3
    rest = stream.read(20)
    linktype = struct.unpack(order + "I", rest[16:20])[0] & 0x0FFFFFFF
    while len(record := stream.read(16)) == 16:
        seconds, fraction, captured, _ = struct.unpack(order + "IIII", record)
        data = stream.read(captured)
        if len(data) < captured:
            return
        yield CapturedPacket(seconds * 1000 + fraction / divisor, linktype, data)


def read_pcapng(stream: BinaryIO, first: bytes) -> Iterator[CapturedPacket]:
    order = "<"
    interfaces: list[tuple[int, float]] = []
    block_type_raw = first
    while True:
        length_raw = stream.read(4)
        if len(length_raw) < 4:
            return
        if struct.unpack("<I", block_type_raw)[0] == PCAPNG_SECTION_HEADER:
            byte_order = stream.read(4)
            order = "<" if struct.unpack("<I", byte_order)[0] == PCAPNG_BYTE_ORDER_MAGIC else ">"
            length = struct.unpack(order + "I", length_raw)[0]
            stream.read(length - 12)
            interfaces = []
        else:
            block_type = struct.unpack(order + "I", block_type_raw)[0]
            length = struct.unpack(order + "I", length_raw)[0]
            body = stream.read(length - 8)
            if len(body) < length - 8:
                return
            packet = pcapng_block(block_type, body[:-4], order, interfaces)
            if packet is not None:
                yield packet
        block_type_raw = stream.read(4)
        if len(block_type_raw) < 4:
            return


def pcapng_block(block_type: int, body: bytes, order: str, interfaces: list[tuple[int, float]]) -> CapturedPacket | None:
    if block_type == PCAPNG_INTERFACE:
        linktype = struct.unpack_from(order + "H", body, 0)[0]
        interfaces.append((linktype, timestamp_unit_ms(body[8:], order)))
        return None
    if block_type == PCAPNG_ENHANCED_PACKET:
        interface, high, low, captured, _ = struct.unpack_from(order + "IIIII", body, 0)
        linktype, unit_ms = interfaces[interface] if interface < len(interfaces) else (LINKTYPE_RADIOTAP, 1e-3)
        return CapturedPacket(((high << 32) | low) * unit_ms, linktype, body[20:20 + captured])
    if block_type == PCAPNG_SIMPLE_PACKET and interfaces:
        captured = struct.unpack_from(order + "I", body, 0)[0]
        return CapturedPacket(0.0, interfaces[0][0], body[4:4 + captured])
    return None


def timestamp_unit_ms(options: bytes, order: str) -> float:
    offset = 0
    while offset + 4 <= len(options):
        code, length = struct.unpack_from(order + "HH", options, offset)
        if code == 0:
            break
        if code == PCAPNG_TSRESOL_OPTION and length >= 1:
            resolution = options[offset + 4]
            seconds = 2.0 ** -(resolution & 0x7F) if resolution & 0x80 else 10.0 ** -resolution
            return seconds * 1000
        offset += 4 + (length + 3) // 4 * 4
    return 1e-3


class PcapWriter:
    def __init__(self, stream: BinaryIO, linktype: int = LINKTYPE_RADIOTAP):
        self.stream = stream
        stream.write(struct.pack("<IHHiIII", PCAP_MAGIC_MICRO, 2, 4, 0, 0, 65535, linktype))

    def write(self, t_ms: float, data: bytes) -> None:
        microseconds = round(t_ms * 1000)
        self.stream.write(struct.pack("<IIII", microseconds // 1_000_000, microseconds % 1_000_000, len(data), len(data)))
        self.stream.write(data)
        self.stream.flush()

    def close(self) -> None:
        self.stream.close()
