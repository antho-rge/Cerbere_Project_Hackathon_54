import json
import math
import socket
from pathlib import Path

import pytest

from radar.messages import KEYS, UdpSender, detection_to_message, encode, parse, validate
from radar.types import Detection

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def radar_lines() -> list[bytes]:
    return (FIXTURES / "radar_messages.jsonl").read_bytes().splitlines(keepends=True)


def good_msg() -> dict:
    return parse(radar_lines()[0])


def test_fixture_files_exact():
    lines = radar_lines()
    assert len(lines) == 4
    assert all(line.endswith(b"\n") for line in lines)
    rsa = (FIXTURES / "rsa_message_example.jsonl").read_bytes()
    assert rsa.endswith(b"\n") and rsa.count(b"\n") == 1
    assert parse(rsa)["src"] == "rsa"


def test_first_fixture_byte_for_byte():
    det = Detection(
        t=1765500000.15, detected=True, doppler_hz=12.4, v_radial_mps=-2.1,
        snr_db=14.0, range_m=18.2, range_sigma_m=2.5,
    )
    assert encode(detection_to_message(det)) == radar_lines()[0]


def test_all_fixtures_roundtrip_byte_for_byte():
    for line in radar_lines():
        m = parse(line)
        det = Detection(
            t=m["t"], detected=m["detected"], doppler_hz=m["doppler_hz"], v_radial_mps=m["v_radial_mps"],
            snr_db=m["snr_db"], range_m=m["range_m"], range_sigma_m=m["range_sigma_m"],
        )
        assert encode(detection_to_message(det)) == line


def test_rounding_and_key_order():
    det = Detection(
        t=1765500000.12345, detected=True, doppler_hz=29.3456, v_radial_mps=-5.0549,
        snr_db=21.44, range_m=17.6149, range_sigma_m=1.9049,
    )
    msg = detection_to_message(det)
    assert tuple(msg) == KEYS
    assert msg["t"] == 1765500000.123
    assert msg["doppler_hz"] == 29.35 and msg["v_radial_mps"] == -5.05
    assert msg["snr_db"] == 21.4 and msg["range_m"] == 17.61 and msg["range_sigma_m"] == 1.9
    validate(msg)


def test_all_radar_fixtures_validate():
    for line in radar_lines():
        validate(parse(line))


def test_rsa_fixture_not_radar():
    with pytest.raises(ValueError):
        validate(parse((FIXTURES / "rsa_message_example.jsonl").read_bytes()))


def test_not_detected_zero_doppler():
    det = Detection(t=1.0, detected=False, doppler_hz=-12.3, v_radial_mps=1.07, snr_db=4.2,
                    range_m=None, range_sigma_m=None)
    msg = detection_to_message(det)
    assert msg["doppler_hz"] == 0.0 and msg["v_radial_mps"] == 0.0
    assert not math.copysign(1.0, msg["doppler_hz"]) < 0
    validate(msg)


def test_never_negative_zero():
    det = Detection(t=1.0, detected=True, doppler_hz=-0.001, v_radial_mps=-0.0001, snr_db=-0.01,
                    range_m=-0.001, range_sigma_m=0.001)
    line = encode(detection_to_message(det))
    assert b"-0.0" not in line


def test_null_pairing_and_non_finite():
    # sigma missing -> both null
    msg = detection_to_message(Detection(1.0, True, 10.0, -1.7, 15.0, 20.0, None))
    assert msg["range_m"] is None and msg["range_sigma_m"] is None
    msg = detection_to_message(Detection(1.0, True, 10.0, -1.7, 15.0, None, 3.0))
    assert msg["range_m"] is None and msg["range_sigma_m"] is None
    # non-finite range -> null ; others -> 0.0
    msg = detection_to_message(Detection(1.0, True, float("nan"), float("inf"), float("-inf"), float("nan"), 2.0))
    assert msg["range_m"] is None and msg["range_sigma_m"] is None
    assert msg["doppler_hz"] == 0.0 and msg["v_radial_mps"] == 0.0 and msg["snr_db"] == 0.0
    validate(msg)
    encode(msg)


def test_numpy_types_converted():
    np = pytest.importorskip("numpy")
    det = Detection(np.float64(2.5), np.bool_(True), np.float32(12.4), np.float64(-2.1), np.float64(14.0),
                    np.float64(18.2), np.float64(2.5))
    msg = detection_to_message(det)
    assert type(msg["detected"]) is bool
    validate(msg)
    encode(msg)


def test_validate_rejects_missing_key():
    m = good_msg()
    del m["snr_db"]
    with pytest.raises(ValueError, match="manquante"):
        validate(m)


def test_validate_rejects_extra_key():
    m = good_msg()
    m["debug"] = 1
    with pytest.raises(ValueError, match="en trop"):
        validate(m)


def test_validate_rejects_wrong_order():
    m = good_msg()
    m = {k: m[k] for k in reversed(KEYS)}
    with pytest.raises(ValueError, match="ordre"):
        validate(m)


@pytest.mark.parametrize("key", ["t", "doppler_hz", "v_radial_mps", "snr_db", "range_m", "range_sigma_m"])
@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_validate_rejects_non_finite(key, bad):
    m = good_msg()
    m[key] = bad
    with pytest.raises(ValueError):
        validate(m)


def test_validate_rejects_nan_from_wire():
    line = radar_lines()[0].replace(b"14.0", b"NaN")
    with pytest.raises(ValueError):
        validate(parse(line))


def test_validate_rejects_range_null_with_sigma():
    m = good_msg()
    m["range_m"] = None
    with pytest.raises(ValueError, match="null"):
        validate(m)
    m = good_msg()
    m["range_sigma_m"] = None
    with pytest.raises(ValueError, match="null"):
        validate(m)


@pytest.mark.parametrize(
    "key,bad",
    [("src", "rsa"), ("detected", 1), ("detected", "true"), ("t", True), ("snr_db", "14"),
     ("doppler_hz", None), ("range_m", "18"), ("range_sigma_m", -1.0)],
)
def test_validate_rejects_bad_types(key, bad):
    m = good_msg()
    m[key] = bad
    with pytest.raises(ValueError):
        validate(m)


def test_validate_rejects_doppler_when_not_detected():
    m = parse(radar_lines()[3])
    m["doppler_hz"] = 3.0
    with pytest.raises(ValueError):
        validate(m)


def test_validate_accepts_int_numbers():
    m = good_msg()
    m["snr_db"] = 14
    m["t"] = 1765500000
    validate(m)


def test_encode_refuses_nan():
    m = good_msg()
    m["snr_db"] = float("nan")
    with pytest.raises(ValueError):
        encode(m)


def test_parse_rejects_non_object():
    with pytest.raises(ValueError):
        parse(b"[1, 2]")
    with pytest.raises(ValueError):
        parse("pas du json")


def _udp_receiver() -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(2.0)
    return s


def test_udp_sender_with_mirror():
    a, b = _udp_receiver(), _udp_receiver()
    try:
        msg = good_msg()
        with UdpSender("127.0.0.1", a.getsockname()[1], mirrors=[("127.0.0.1", b.getsockname()[1])]) as tx:
            tx.send(msg)
            assert tx.errors == 0
        for s in (a, b):
            data = s.recv(65536)
            assert data == radar_lines()[0]
            assert json.loads(data) == msg
    finally:
        a.close()
        b.close()


def test_udp_sender_never_raises(capsys):
    tx = UdpSender("host.invalid.", 5601)
    msg = good_msg()
    for _ in range(3):
        tx.send(msg)
    assert tx.errors == 3
    err = capsys.readouterr().err
    assert err.count("erreur d'envoi UDP") == 1  # rate-limited
    tx.close()
    tx.send(msg)  # after close: silently ignored
    tx.close()


# ---------------------------------------------------------------------------- review fixes (#11)


def test_not_detected_never_carries_range():
    msg = detection_to_message(Detection(1.0, False, 12.0, -2.0, 5.0, 15.0, 2.0))
    assert msg["range_m"] is None and msg["range_sigma_m"] is None
    validate(msg)


@pytest.mark.parametrize("rng, sig", [(15.0, -1.0), (-3.0, 1.0)])
def test_negative_sigma_or_range_gives_null(rng, sig):
    msg = detection_to_message(Detection(1.0, True, 12.0, -2.0, 15.0, rng, sig))
    assert msg["range_m"] is None and msg["range_sigma_m"] is None
    validate(msg)


def test_validate_rejects_range_when_not_detected():
    msg = good_msg()
    msg.update(detected=False, doppler_hz=0.0, v_radial_mps=0.0)
    assert msg["range_m"] is not None
    with pytest.raises(ValueError):
        validate(msg)


def test_validate_rejects_negative_range():
    msg = good_msg()
    msg["range_m"] = -0.5
    with pytest.raises(ValueError):
        validate(msg)


def test_validate_rejects_same_sign_doppler_and_speed():
    msg = good_msg()  # doppler 12.4, v -2.1
    msg["v_radial_mps"] = 2.1
    with pytest.raises(ValueError):
        validate(msg)
