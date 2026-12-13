from __future__ import annotations

import struct
from dataclasses import dataclass, field
from enum import IntEnum

MESSAGE_SIZE = 25
PROTOCOL_VERSION = 2
PACK_HEADER_SIZE = 3
PACK_MAX_MESSAGES = 9
LATLON_SCALE = 1e-7
ALTITUDE_STEP_M = 0.5
ALTITUDE_OFFSET_M = 1000.0
SPEED_SLOW_STEP = 0.25
SPEED_FAST_STEP = 0.75
SPEED_SLOW_MAX_RAW = 255
VERTICAL_SPEED_STEP = 0.5
INVALID_SPEED_HORIZONTAL_RAW = 255
INVALID_SPEED_VERTICAL_RAW = 126
INVALID_DIRECTION_DEG = 361
INVALID_TIMESTAMP_RAW = 0xFFFF
AREA_RADIUS_STEP_M = 10
EPOCH_2019_UNIX_S = 1546300800


class MessageType(IntEnum):
    BASIC_ID = 0
    LOCATION = 1
    AUTH = 2
    SELF_ID = 3
    SYSTEM = 4
    OPERATOR_ID = 5
    PACK = 0xF


class IdType(IntEnum):
    NONE = 0
    SERIAL_NUMBER = 1
    CAA_REGISTRATION = 2
    UTM_UUID = 3
    SPECIFIC_SESSION = 4


class OperatorLocationType(IntEnum):
    TAKEOFF = 0
    LIVE_GNSS = 1
    FIXED = 2


class Status(IntEnum):
    UNDECLARED = 0
    GROUND = 1
    AIRBORNE = 2
    EMERGENCY = 3
    REMOTE_ID_FAILURE = 4


class DecodeError(ValueError):
    pass


@dataclass(frozen=True)
class BasicId:
    id_type: int
    ua_type: int
    uas_id: str


@dataclass(frozen=True)
class Location:
    status: int
    direction_deg: float | None
    speed_horizontal_ms: float | None
    speed_vertical_ms: float | None
    latitude: float | None
    longitude: float | None
    altitude_baro_m: float | None
    altitude_geo_m: float | None
    height_m: float | None
    height_over_ground: bool
    timestamp_s: float | None
    horizontal_accuracy: int = 0
    vertical_accuracy: int = 0
    baro_accuracy: int = 0
    speed_accuracy: int = 0
    timestamp_accuracy: int = 0


@dataclass(frozen=True)
class SelfId:
    description_type: int
    description: str


@dataclass(frozen=True)
class System:
    operator_location_type: int
    classification_type: int
    operator_latitude: float | None
    operator_longitude: float | None
    area_count: int
    area_radius_m: int
    category_eu: int
    class_eu: int
    operator_altitude_geo_m: float | None
    timestamp_unix_s: int
    area_ceiling_m: float | None = None
    area_floor_m: float | None = None


@dataclass(frozen=True)
class OperatorId:
    operator_id_type: int
    operator_id: str


@dataclass(frozen=True)
class Auth:
    auth_type: int
    page: int


Message = BasicId | Location | SelfId | System | OperatorId | Auth


@dataclass
class RemoteIdRecord:
    basic_ids: list[BasicId] = field(default_factory=list)
    location: Location | None = None
    self_id: SelfId | None = None
    system: System | None = None
    operator_id: OperatorId | None = None

    def absorb(self, message: Message) -> None:
        match message:
            case BasicId():
                if message not in self.basic_ids:
                    self.basic_ids.append(message)
            case Location():
                self.location = message
            case SelfId():
                self.self_id = message
            case System():
                self.system = message
            case OperatorId():
                self.operator_id = message

    def absorb_all(self, messages: list[Message]) -> None:
        for message in messages:
            self.absorb(message)

    @property
    def primary_id(self) -> str | None:
        serials = [b.uas_id for b in self.basic_ids if b.id_type == IdType.SERIAL_NUMBER]
        if serials:
            return serials[0]
        return self.basic_ids[0].uas_id if self.basic_ids else None


def decode_messages(data: bytes) -> list[Message]:
    if len(data) < MESSAGE_SIZE:
        raise DecodeError(f"message trop court: {len(data)} octets")
    if message_type_of(data[0]) == MessageType.PACK:
        return decode_pack(data)
    return [decode_single(data[:MESSAGE_SIZE])]


def decode_pack(data: bytes) -> list[Message]:
    single_size, count = data[1], data[2]
    if single_size != MESSAGE_SIZE:
        raise DecodeError(f"taille de message annoncée invalide: {single_size}")
    if count > PACK_MAX_MESSAGES:
        raise DecodeError(f"pack trop grand: {count}")
    end = PACK_HEADER_SIZE + count * MESSAGE_SIZE
    if len(data) < end:
        raise DecodeError("pack tronqué")
    chunks = (data[i:i + MESSAGE_SIZE] for i in range(PACK_HEADER_SIZE, end, MESSAGE_SIZE))
    return [decode_single(chunk) for chunk in chunks]


def message_type_of(header: int) -> int:
    return header >> 4


def decode_single(message: bytes) -> Message:
    if len(message) < MESSAGE_SIZE:
        raise DecodeError(f"message trop court: {len(message)} octets")
    kind = message_type_of(message[0])
    decoder = DECODERS.get(kind)
    if decoder is None:
        raise DecodeError(f"type de message inconnu: {kind}")
    return decoder(message)


def decode_basic_id(message: bytes) -> BasicId:
    return BasicId(id_type=message[1] >> 4, ua_type=message[1] & 0x0F, uas_id=ascii_field(message[2:22]))


def decode_location(message: bytes) -> Location:
    flags = message[1]
    is_fast_speed = bool(flags & 0x01)
    is_west_half = bool(flags & 0x02)
    height_over_ground = bool(flags & 0x04)
    direction_raw, speed_raw = message[2], message[3]
    vertical_raw = struct.unpack_from("<b", message, 4)[0]
    lat_raw, lon_raw, baro_raw, geo_raw, height_raw = struct.unpack_from("<iiHHH", message, 5)
    accuracy_vh, accuracy_bs = message[19], message[20]
    timestamp_raw = struct.unpack_from("<H", message, 21)[0]
    return Location(
        status=flags >> 4,
        direction_deg=decode_direction(direction_raw, is_west_half),
        speed_horizontal_ms=decode_horizontal_speed(speed_raw, is_fast_speed),
        speed_vertical_ms=None if vertical_raw == INVALID_SPEED_VERTICAL_RAW else vertical_raw * VERTICAL_SPEED_STEP,
        latitude=decode_latlon(lat_raw),
        longitude=decode_latlon(lon_raw),
        altitude_baro_m=decode_altitude(baro_raw),
        altitude_geo_m=decode_altitude(geo_raw),
        height_m=decode_altitude(height_raw),
        height_over_ground=height_over_ground,
        timestamp_s=None if timestamp_raw == INVALID_TIMESTAMP_RAW else timestamp_raw / 10,
        horizontal_accuracy=accuracy_vh & 0x0F,
        vertical_accuracy=accuracy_vh >> 4,
        baro_accuracy=accuracy_bs >> 4,
        speed_accuracy=accuracy_bs & 0x0F,
        timestamp_accuracy=message[23] & 0x0F,
    )


def decode_self_id(message: bytes) -> SelfId:
    return SelfId(description_type=message[1], description=ascii_field(message[2:25]))


def decode_system(message: bytes) -> System:
    flags = message[1]
    lat_raw, lon_raw, area_count, radius_raw, ceiling_raw, floor_raw, class_byte, alt_raw, timestamp = struct.unpack_from(
        "<iiHBHHBHI", message, 2
    )
    return System(
        operator_location_type=flags & 0x03,
        classification_type=(flags >> 2) & 0x07,
        operator_latitude=decode_latlon(lat_raw),
        operator_longitude=decode_latlon(lon_raw),
        area_count=area_count,
        area_radius_m=radius_raw * AREA_RADIUS_STEP_M,
        category_eu=class_byte >> 4,
        class_eu=class_byte & 0x0F,
        operator_altitude_geo_m=decode_altitude(alt_raw),
        timestamp_unix_s=EPOCH_2019_UNIX_S + timestamp,
        area_ceiling_m=decode_altitude(ceiling_raw),
        area_floor_m=decode_altitude(floor_raw),
    )


def decode_operator_id(message: bytes) -> OperatorId:
    return OperatorId(operator_id_type=message[1], operator_id=ascii_field(message[2:22]))


def decode_auth(message: bytes) -> Auth:
    return Auth(auth_type=message[1] >> 4, page=message[1] & 0x0F)


DECODERS = {
    MessageType.BASIC_ID: decode_basic_id,
    MessageType.LOCATION: decode_location,
    MessageType.AUTH: decode_auth,
    MessageType.SELF_ID: decode_self_id,
    MessageType.SYSTEM: decode_system,
    MessageType.OPERATOR_ID: decode_operator_id,
}


def ascii_field(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()


def decode_direction(raw: int, is_west_half: bool) -> float | None:
    degrees = raw + 180 if is_west_half else raw
    return None if degrees >= INVALID_DIRECTION_DEG else float(degrees)


def decode_horizontal_speed(raw: int, is_fast: bool) -> float | None:
    if raw == INVALID_SPEED_HORIZONTAL_RAW and is_fast:
        return None
    if is_fast:
        return raw * SPEED_FAST_STEP + SPEED_SLOW_MAX_RAW * SPEED_SLOW_STEP
    return raw * SPEED_SLOW_STEP


def decode_latlon(raw: int) -> float | None:
    return None if raw == 0 else raw * LATLON_SCALE


def decode_altitude(raw: int) -> float | None:
    return None if raw == 0 else raw * ALTITUDE_STEP_M - ALTITUDE_OFFSET_M
