from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from pf.contract import (
    ContractError,
    RadarMsg,
    RsaMsg,
    UdpReceiver,
    UdpSender,
    decode,
    decode_datagram,
    encode,
)

FIXTURES = Path(__file__).parent / "fixtures"
EXAMPLE_RSA = (
    '{"src":"rsa","t":1765500000.12,"detected":true,"f_center_hz":2.44e9,"bw_hz":1.0e7,'
    '"p_dbm":-62.5,"range_m":85.0,"range_sigma_m":40.0}'
)
EXAMPLE_RADAR = (
    '{"src":"radar","t":1765500000.15,"detected":true,"range_m":18.2,"range_sigma_m":2.5,'
    '"doppler_hz":12.4,"v_radial_mps":-2.1,"snr_db":14.0}'
)
RSA_KEYS = ["src", "t", "detected", "f_center_hz", "bw_hz", "p_dbm", "range_m", "range_sigma_m"]
RADAR_KEYS = ["src", "t", "detected", "range_m", "range_sigma_m", "doppler_hz", "v_radial_mps", "snr_db"]


def _lines(name: str) -> list[str]:
    return [ln for ln in (FIXTURES / name).read_text(encoding="utf-8").splitlines() if ln.strip()]


@pytest.mark.parametrize("line", _lines("contract_valid.jsonl"))
def test_valid_fixture_decodes(line: str) -> None:
    msg = decode(line)
    assert isinstance(msg, (RsaMsg, RadarMsg))
    assert decode(encode(msg)) == msg


def test_valid_fixture_count() -> None:
    assert len(_lines("contract_valid.jsonl")) == 9
    assert len(_lines("contract_invalid.jsonl")) == 6


@pytest.mark.parametrize("line", _lines("contract_invalid.jsonl"))
def test_invalid_fixture_raises(line: str) -> None:
    with pytest.raises(ContractError):
        decode(line)


def test_tolerant_reader_details() -> None:
    msgs = [decode(ln) for ln in _lines("contract_valid.jsonl")]
    partial = msgs[7]
    assert isinstance(partial, RadarMsg) and partial.range_m == 17.9 and partial.snr_db is None
    no_t = msgs[8]
    assert no_t.t is None and no_t.range_m == 17.5
    assert isinstance(msgs[0].f_center_hz, float) and msgs[0].f_center_hz == 2.44e9


@pytest.mark.parametrize(
    "line",
    [
        '{"src":"rsa","t":1.0,"detected":1}',
        '{"src":"rsa","t":1.0,"detected":0}',
        '{"src":"rsa","t":1.0,"detected":null}',
        '{"src":"radar","t":1.0,"detected":true,"range_m":true}',
        '{"src":"radar","t":"1.0","detected":true}',
        '{"src":"radar","t":1.0,"detected":true,"range_m":NaN}',
        '{"src":"radar","t":1.0,"detected":true,"range_m":Infinity}',
        '{"src":"radar","t":1.0,"detected":true,"range_m":1e999}',
        '{"t":1.0,"detected":true}',
        '"rsa"',
        "null",
        "",
    ],
)
def test_more_invalid(line: str) -> None:
    with pytest.raises(ContractError):
        decode(line)


def test_invalid_utf8_raises() -> None:
    with pytest.raises(ContractError):
        decode(b'{"src":"rsa","detected":true,"x":"\xff"}')


def test_ints_accepted_as_numbers() -> None:
    msg = decode('{"src":"radar","t":1765500000,"detected":true,"range_m":18}')
    assert msg.t == 1765500000.0 and msg.range_m == 18.0


@pytest.mark.parametrize("line", [EXAMPLE_RSA, EXAMPLE_RADAR])
def test_roundtrip_examples(line: str) -> None:
    out = encode(decode(line))
    assert out.endswith(b"\n") and out.count(b"\n") == 1
    assert json.loads(out) == json.loads(line)
    assert list(json.loads(out)) == list(json.loads(line))


def test_encode_key_order_all_present() -> None:
    rsa = json.loads(encode(RsaMsg(t=1.0, detected=False)))
    assert list(rsa) == RSA_KEYS
    assert all(rsa[k] is None for k in RSA_KEYS[3:])
    radar = json.loads(encode(RadarMsg(t=None, detected=True)))
    assert list(radar) == RADAR_KEYS
    assert radar["t"] is None and radar["detected"] is True


def test_encode_nan_inf_to_null() -> None:
    raw = encode(RsaMsg(t=math.nan, detected=True, p_dbm=math.inf, range_m=-math.inf, f_center_hz=math.nan))
    assert b"NaN" not in raw and b"Infinity" not in raw
    obj = json.loads(raw)
    assert obj["t"] is None and obj["p_dbm"] is None and obj["range_m"] is None
    assert obj["f_center_hz"] is None


def test_encode_rounding() -> None:
    obj = json.loads(
        encode(
            RsaMsg(
                t=1765500000.123456,
                detected=True,
                f_center_hz=2.4412345678e9,
                bw_hz=10_000_000.4,
                p_dbm=-62.54321,
                range_m=85.06,
                range_sigma_m=40.04,
            )
        )
    )
    assert obj["t"] == 1765500000.123
    assert obj["f_center_hz"] == 2441234568 and isinstance(obj["f_center_hz"], int)
    assert obj["bw_hz"] == 10_000_000
    assert obj["p_dbm"] == -62.5
    assert obj["range_m"] == 85.1
    assert obj["range_sigma_m"] == 40.0
    radar = json.loads(encode(RadarMsg(t=1.0, detected=True, snr_db=14.04, doppler_hz=12.44)))
    assert radar["snr_db"] == 14.0 and radar["doppler_hz"] == 12.4


def test_encode_is_single_compact_line() -> None:
    raw = encode(RadarMsg(t=1.0, detected=True, range_m=18.2))
    assert raw.endswith(b"\n") and b"\n" not in raw[:-1] and b" " not in raw
    raw.decode("utf-8")


def test_decode_datagram_two_valid_one_invalid() -> None:
    data = (
        EXAMPLE_RSA.encode() + b"\n" + b"not json\n" + b"\n" + EXAMPLE_RADAR.encode() + b"\n\n"
    )
    msgs, errors = decode_datagram(data)
    assert len(msgs) == 2 and errors == 1
    assert isinstance(msgs[0], RsaMsg) and isinstance(msgs[1], RadarMsg)


def test_decode_datagram_empty() -> None:
    assert decode_datagram(b"") == ([], 0)
    assert decode_datagram(b"\n \n") == ([], 0)


def test_udp_roundtrip() -> None:
    rx = UdpReceiver("127.0.0.1", 0)
    tx = UdpSender("127.0.0.1", rx.port)
    try:
        assert rx.port > 0
        msg = RadarMsg(t=1765500000.15, detected=True, range_m=18.2, range_sigma_m=2.5)
        tx.send(msg)
        got = rx.recv(2.0)
        assert got is not None
        data, t_arrival = got
        assert t_arrival > 1.7e9
        msgs, errors = decode_datagram(data)
        assert msgs == [msg] and errors == 0

        tx.send_raw({"src": "truth", "t": 1.0, "present": True})
        got = rx.recv(2.0)
        assert got is not None and got[0] == b'{"src":"truth","t":1.0,"present":true}\n'
    finally:
        tx.close()
        rx.close()


def test_udp_recv_timeout(free_udp_port: int) -> None:
    rx = UdpReceiver(port=free_udp_port)
    try:
        assert rx.port == free_udp_port
        assert rx.recv(0.05) is None
    finally:
        rx.close()
