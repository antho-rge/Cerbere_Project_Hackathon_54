import json
from pathlib import Path

import pytest

from remoteid.astm import (
    BasicId,
    DecodeError,
    IdType,
    Location,
    OperatorId,
    OperatorLocationType,
    RemoteIdRecord,
    SelfId,
    Status,
    System,
    decode_messages,
    decode_single,
)
from remoteid.encode import encode_message, encode_pack
from remoteid.transports import (
    NAN_SERVICE_ID,
    Transport,
    build_ble_service_data,
    build_vendor_element,
    decode_ble_service_data,
    decode_information_elements,
    decode_wifi_frame,
)

VECTORS = json.loads((Path(__file__).parent.parent / "vecteurs" / "vectors.json").read_text())
REFERENCE = VECTORS["reference_decode"]


def vector(name: str) -> bytes:
    return bytes.fromhex(VECTORS[name])


def test_basic_id_reference():
    message = decode_single(vector("basic_id"))
    assert message == BasicId(id_type=IdType.SERIAL_NUMBER, ua_type=2, uas_id="1581F5FJD239C00DW22E")


def test_location_reference():
    message = decode_single(vector("location"))
    assert isinstance(message, Location)
    assert message.status == Status.AIRBORNE
    assert message.latitude == pytest.approx(REFERENCE["latitude"], abs=1e-7)
    assert message.longitude == pytest.approx(REFERENCE["longitude"], abs=1e-7)
    assert message.direction_deg == REFERENCE["direction"]
    assert message.speed_horizontal_ms == REFERENCE["speed_horizontal"]
    assert message.speed_vertical_ms == REFERENCE["speed_vertical"]
    assert message.altitude_baro_m == REFERENCE["altitude_baro"]
    assert message.altitude_geo_m == REFERENCE["altitude_geo"]
    assert message.height_m == REFERENCE["height"]
    assert message.timestamp_s == REFERENCE["timestamp"]
    assert message.height_over_ground is False


def test_system_reference():
    message = decode_single(vector("system"))
    assert isinstance(message, System)
    assert message.operator_location_type == OperatorLocationType.LIVE_GNSS
    assert message.operator_latitude == pytest.approx(REFERENCE["operator_latitude"], abs=1e-7)
    assert message.operator_longitude == pytest.approx(REFERENCE["operator_longitude"], abs=1e-7)
    assert message.operator_altitude_geo_m == REFERENCE["operator_altitude_geo"]
    assert message.timestamp_unix_s - 1546300800 == REFERENCE["system_timestamp"]
    assert (message.category_eu, message.class_eu) == (1, 2)


def test_self_id_and_operator_id_reference():
    assert decode_single(vector("self_id")) == SelfId(description_type=0, description="Essai hackathon 54")
    assert decode_single(vector("operator_id")) == OperatorId(operator_id_type=0, operator_id="FRAabcdefgh12345")


@pytest.mark.parametrize("name", ["basic_id", "location", "self_id", "system", "operator_id"])
def test_encoder_reproduces_reference_bytes(name):
    raw = vector(name)
    assert encode_message(decode_single(raw)) == raw


def test_message_pack_reference():
    messages = decode_messages(vector("message_pack"))
    assert [type(m) for m in messages] == [BasicId, Location, SelfId, System, OperatorId]
    assert encode_pack(messages) == vector("message_pack")


def test_wifi_beacon_reference():
    frame = decode_wifi_frame(vector("wifi_beacon_frame"))
    assert frame is not None
    assert frame.transport == Transport.WIFI_BEACON
    assert frame.ssid == "RID-TEST"
    assert frame.mac == "02:11:22:33:44:55"
    assert frame.counter == 7
    assert len(frame.messages) == 5


def test_wifi_nan_reference():
    frame = decode_wifi_frame(vector("wifi_nan_action_frame"))
    assert frame is not None
    assert frame.transport == Transport.WIFI_NAN
    assert frame.counter == 9
    assert isinstance(frame.messages[1], Location)


def test_nan_service_id_is_hash_of_opendroneid_name():
    assert NAN_SERVICE_ID.hex() == "8869199d9209"


def test_ble_service_data_round_trip():
    payload = build_ble_service_data(42, vector("location"))
    frame = decode_ble_service_data(payload)
    assert frame.counter == 42
    assert frame.messages[0] == decode_single(vector("location"))


def test_vendor_element_round_trip():
    element = build_vendor_element(3, vector("message_pack"))
    frame = decode_information_elements(bytes([0, 4]) + b"RID-" + element)
    assert frame.ssid == "RID-"
    assert frame.counter == 3
    assert len(frame.messages) == 5


def test_ignores_unrelated_vendor_element():
    assert decode_information_elements(bytes([221, 7]) + bytes.fromhex("0050f204104a00")) is None


def test_record_merges_messages():
    record = RemoteIdRecord()
    record.absorb_all(decode_messages(vector("message_pack")))
    assert record.primary_id == "1581F5FJD239C00DW22E"
    assert record.system.operator_latitude == pytest.approx(48.691, abs=1e-7)


def test_invalid_values_decode_to_none():
    location = Location(
        status=0, direction_deg=None, speed_horizontal_ms=None, speed_vertical_ms=None, latitude=None,
        longitude=None, altitude_baro_m=None, altitude_geo_m=None, height_m=None, height_over_ground=False,
        timestamp_s=None,
    )
    assert decode_single(encode_message(location)) == location


def test_rejects_short_or_unknown_messages():
    with pytest.raises(DecodeError):
        decode_messages(b"\x02\x00")
    with pytest.raises(DecodeError):
        decode_single(bytes([0x72]) + bytes(24))
    with pytest.raises(DecodeError):
        decode_ble_service_data(bytes([0x0C, 0]) + vector("location"))
