from __future__ import annotations

import struct
from dataclasses import dataclass

from remoteid.transports import VENDOR_SPECIFIC_IE, iter_information_elements

DJI_DRONEID_OUI = bytes.fromhex("263712")
FLIGHT_REG_INFO = 0x10
HEADER_SIZE = 7
RECORD_LAYOUT = struct.Struct("<BH2s16siihhhhhhhhiiBB")
RADIANS_E7_PER_DEGREE = 174533.0
STATE_BITS = ("altitude_valid", "gps_valid", "in_air", "motor_on", "uuid_set", "home_set", "private_disabled",
              "serial_valid")


@dataclass(frozen=True)
class DjiFlightRegInfo:
    version: int
    sequence: int
    state: dict[str, bool]
    serial: str
    longitude: float | None
    latitude: float | None
    altitude_raw: int
    height_raw: int
    home_longitude: float | None
    home_latitude: float | None
    product_type: int
    uuid: str


def coordinate(raw: int) -> float | None:
    if raw == 0:
        return None
    return round(raw / RADIANS_E7_PER_DEGREE, 7)


def decode_state(raw: bytes) -> dict[str, bool]:
    return {name: bool(raw[0] & (0x80 >> index)) for index, name in enumerate(STATE_BITS)}


def decode_dji_vendor_body(body: bytes) -> DjiFlightRegInfo | None:
    if len(body) < HEADER_SIZE + RECORD_LAYOUT.size or body[:3] != DJI_DRONEID_OUI:
        return None
    if body[6] != FLIGHT_REG_INFO:
        return None
    (version, sequence, state, serial, lon, lat, altitude, height, _v_north, _v_east, _v_up, _pitch, _roll, _yaw,
     home_lon, home_lat, product_type, uuid_length) = RECORD_LAYOUT.unpack_from(body, HEADER_SIZE)
    uuid_start = HEADER_SIZE + RECORD_LAYOUT.size
    uuid = body[uuid_start:uuid_start + min(uuid_length, 20)]
    return DjiFlightRegInfo(
        version=version,
        sequence=sequence,
        state=decode_state(state),
        serial=serial.split(b"\0")[0].decode("ascii", errors="replace"),
        longitude=coordinate(lon),
        latitude=coordinate(lat),
        altitude_raw=altitude,
        height_raw=height,
        home_longitude=coordinate(home_lon),
        home_latitude=coordinate(home_lat),
        product_type=product_type,
        uuid=uuid.split(b"\0")[0].decode("ascii", errors="replace"),
    )


def find_dji_droneid(elements: bytes) -> DjiFlightRegInfo | None:
    for element_id, body in iter_information_elements(elements):
        if element_id == VENDOR_SPECIFIC_IE:
            decoded = decode_dji_vendor_body(body)
            if decoded is not None:
                return decoded
    return None


def build_dji_element(serial: str, latitude: float, longitude: float, home_latitude: float, home_longitude: float,
                      altitude_raw: int, height_raw: int, sequence: int, product_type: int = 16) -> bytes:
    state = bytes([0b11111001, 0])
    record = RECORD_LAYOUT.pack(
        2, sequence & 0xFFFF, state, serial.encode("ascii")[:16].ljust(16, b"\0"),
        round(longitude * RADIANS_E7_PER_DEGREE), round(latitude * RADIANS_E7_PER_DEGREE),
        altitude_raw, height_raw, 0, 0, 0, 0, 0, 0,
        round(home_longitude * RADIANS_E7_PER_DEGREE), round(home_latitude * RADIANS_E7_PER_DEGREE),
        product_type, 0,
    )
    body = DJI_DRONEID_OUI + bytes([0x58, 0x62, 0x13, FLIGHT_REG_INFO]) + record
    return bytes([VENDOR_SPECIFIC_IE, len(body)]) + body
