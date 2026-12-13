from __future__ import annotations

import math
import struct

from remoteid.astm import (
    ALTITUDE_OFFSET_M,
    ALTITUDE_STEP_M,
    AREA_RADIUS_STEP_M,
    EPOCH_2019_UNIX_S,
    INVALID_SPEED_HORIZONTAL_RAW,
    INVALID_SPEED_VERTICAL_RAW,
    INVALID_TIMESTAMP_RAW,
    LATLON_SCALE,
    MESSAGE_SIZE,
    PACK_MAX_MESSAGES,
    PROTOCOL_VERSION,
    SPEED_FAST_STEP,
    SPEED_SLOW_MAX_RAW,
    SPEED_SLOW_STEP,
    VERTICAL_SPEED_STEP,
    BasicId,
    Location,
    Message,
    MessageType,
    OperatorId,
    SelfId,
    System,
)


def round_half_away(value: float) -> int:
    return int(math.copysign(math.floor(abs(value) + 0.5), value))


def header(kind: MessageType) -> int:
    return (int(kind) << 4) | PROTOCOL_VERSION


def ascii_bytes(text: str, size: int) -> bytes:
    return text.encode("ascii", errors="replace")[:size].ljust(size, b"\x00")


def pad(body: bytes) -> bytes:
    return body.ljust(MESSAGE_SIZE, b"\x00")


def encode_latlon(value: float | None) -> int:
    return 0 if value is None else round_half_away(value / LATLON_SCALE)


def encode_altitude(value: float | None) -> int:
    return 0 if value is None else round_half_away((value + ALTITUDE_OFFSET_M) / ALTITUDE_STEP_M)


def encode_direction(value: float | None) -> tuple[int, bool]:
    degrees = 361 if value is None else round_half_away(value) % 360
    return (degrees - 180, True) if degrees >= 180 else (degrees, False)


def encode_horizontal_speed(value: float | None) -> tuple[int, bool]:
    slow_limit = SPEED_SLOW_MAX_RAW * SPEED_SLOW_STEP
    if value is None:
        return INVALID_SPEED_HORIZONTAL_RAW, True
    if value <= slow_limit:
        return round_half_away(value / SPEED_SLOW_STEP), False
    return min(254, round_half_away((value - slow_limit) / SPEED_FAST_STEP)), True


def encode_vertical_speed(value: float | None) -> int:
    if value is None:
        return INVALID_SPEED_VERTICAL_RAW
    return max(-125, min(125, round_half_away(value / VERTICAL_SPEED_STEP)))


def encode_basic_id(message: BasicId) -> bytes:
    body = bytes([header(MessageType.BASIC_ID), (message.id_type << 4) | message.ua_type])
    return pad(body + ascii_bytes(message.uas_id, 20))


def encode_location(message: Location) -> bytes:
    direction_raw, is_west_half = encode_direction(message.direction_deg)
    speed_raw, is_fast = encode_horizontal_speed(message.speed_horizontal_ms)
    flags = (message.status << 4) | (int(message.height_over_ground) << 2) | (int(is_west_half) << 1) | int(is_fast)
    timestamp_raw = INVALID_TIMESTAMP_RAW if message.timestamp_s is None else round_half_away(message.timestamp_s * 10)
    body = struct.pack(
        "<BBBBbiiHHHBBHB",
        header(MessageType.LOCATION),
        flags,
        direction_raw,
        speed_raw,
        encode_vertical_speed(message.speed_vertical_ms),
        encode_latlon(message.latitude),
        encode_latlon(message.longitude),
        encode_altitude(message.altitude_baro_m),
        encode_altitude(message.altitude_geo_m),
        encode_altitude(message.height_m),
        (message.vertical_accuracy << 4) | message.horizontal_accuracy,
        (message.baro_accuracy << 4) | message.speed_accuracy,
        timestamp_raw,
        message.timestamp_accuracy,
    )
    return pad(body)


def encode_self_id(message: SelfId) -> bytes:
    return pad(bytes([header(MessageType.SELF_ID), message.description_type]) + ascii_bytes(message.description, 23))


def encode_system(message: System) -> bytes:
    flags = (message.classification_type << 2) | message.operator_location_type
    body = struct.pack(
        "<BBiiHBHHBHI",
        header(MessageType.SYSTEM),
        flags,
        encode_latlon(message.operator_latitude),
        encode_latlon(message.operator_longitude),
        message.area_count,
        message.area_radius_m // AREA_RADIUS_STEP_M,
        encode_altitude(message.area_ceiling_m),
        encode_altitude(message.area_floor_m),
        (message.category_eu << 4) | message.class_eu,
        encode_altitude(message.operator_altitude_geo_m),
        message.timestamp_unix_s - EPOCH_2019_UNIX_S,
    )
    return pad(body)


def encode_operator_id(message: OperatorId) -> bytes:
    return pad(bytes([header(MessageType.OPERATOR_ID), message.operator_id_type]) + ascii_bytes(message.operator_id, 20))


ENCODERS = {
    BasicId: encode_basic_id,
    Location: encode_location,
    SelfId: encode_self_id,
    System: encode_system,
    OperatorId: encode_operator_id,
}


def encode_message(message: Message) -> bytes:
    return ENCODERS[type(message)](message)


def encode_pack(messages: list[Message]) -> bytes:
    if len(messages) > PACK_MAX_MESSAGES:
        raise ValueError(f"pack limité à {PACK_MAX_MESSAGES} messages")
    encoded = b"".join(encode_message(message) for message in messages)
    return bytes([header(MessageType.PACK), MESSAGE_SIZE, len(messages)]) + encoded
