import io
import math
import socket
import threading
import time
from contextlib import redirect_stdout

import numpy as np
import pytest

from radar import cli, fake_udp, listen
from radar.config import RadarConfig
from radar.messages import parse, validate


def free_udp_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def run_fake(args: list[str]) -> list[dict]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = fake_udp.main(args)
    assert rc == 0
    lines = buf.getvalue().splitlines(keepends=True)
    assert all(line.endswith("\n") for line in lines)
    return [parse(line) for line in lines]


def test_kinematics_flyby():
    assert fake_udp.scenario_duration("flyby") == pytest.approx(18.6)
    r, v = fake_udp.kinematics("flyby", 0.0)
    assert r == 45.0 and v == -5.0
    r, v = fake_udp.kinematics("flyby", 7.8 + 1.5)
    assert r == pytest.approx(6.0) and v == 0.0
    r, v = fake_udp.kinematics("flyby", 7.8 + 3.0 + 2.0)
    assert r == pytest.approx(16.0) and v == 5.0
    assert fake_udp.kinematics("empty", 1.0) == (None, 0.0)


def test_snr_and_sigma_models():
    assert fake_udp.snr_model_db(22.0) == pytest.approx(16.0)
    cfg = RadarConfig.from_profile("wide")
    # §3.3 table: ~5 m at 13 dB, ~2.4 m at 20 dB for Δf = 1 MHz
    assert fake_udp.range_sigma_m(cfg, 13, 13) == pytest.approx(5.3, abs=0.4)
    assert fake_udp.range_sigma_m(cfg, 20, 20) == pytest.approx(2.4, abs=0.2)


def test_fake_flyby_stdout_valid_and_plausible():
    msgs = run_fake(["--scenario", "flyby", "--no-realtime", "--stdout", "--seed", "1", "--port", str(free_udp_port())])
    assert len(msgs) == math.floor(18.6 * 7.8)
    for m in msgs:
        validate(m)
    ts = [m["t"] for m in msgs]
    assert all(b > a for a, b in zip(ts, ts[1:]))
    assert ts[1] - ts[0] == pytest.approx(1 / 7.8, abs=2e-3)
    assert abs(ts[0] - time.time()) < 60
    det = [m for m in msgs if m["detected"]]
    assert len(det) > 20
    approach = [m for m in det if m["t"] < ts[0] + 7.8]
    leave = [m for m in det if m["t"] > ts[0] + 10.8]
    assert approach and leave
    assert all(m["doppler_hz"] > 0 and m["v_radial_mps"] < 0 for m in approach)
    assert all(m["doppler_hz"] < 0 and m["v_radial_mps"] > 0 for m in leave)
    assert all(m["v_radial_mps"] == pytest.approx(-5.0, abs=0.3) for m in approach)
    # hover window: never detected
    hover = [m for m in msgs if ts[0] + 7.9 < m["t"] < ts[0] + 10.7]
    assert hover and not any(m["detected"] for m in hover)
    # far away at start: not detected
    assert not msgs[0]["detected"]
    assert any(m["range_m"] is not None for m in det)
    for m in det:
        if m["range_m"] is not None:
            assert 0 <= m["range_m"] < 60 and m["range_sigma_m"] > 0


def test_fake_seed_deterministic():
    port = str(free_udp_port())
    a = run_fake(["--scenario", "approach", "--no-realtime", "--stdout", "--seed", "7", "--port", port])
    b = run_fake(["--scenario", "approach", "--no-realtime", "--stdout", "--seed", "7", "--port", port])
    strip = lambda ms: [{k: v for k, v in m.items() if k != "t"} for m in ms]  # noqa: E731
    assert strip(a) == strip(b)


@pytest.mark.parametrize("scenario", ["hover", "empty"])
def test_fake_static_never_detected(scenario):
    msgs = run_fake(["--scenario", scenario, "--no-realtime", "--stdout", "--duration", "20", "--port", str(free_udp_port())])
    assert len(msgs) == 156
    assert not any(m["detected"] for m in msgs)
    for m in msgs:
        validate(m)


def test_fake_cw_profile_no_range():
    msgs = run_fake(["--scenario", "approach", "--profile", "cw", "--no-realtime", "--stdout", "--seed", "3",
                     "--port", str(free_udp_port())])
    assert any(m["detected"] for m in msgs)
    assert all(m["range_m"] is None for m in msgs)


def test_fake_loop_with_duration():
    msgs = run_fake(["--scenario", "approach", "--loop", "--duration", "20", "--no-realtime", "--stdout",
                     "--port", str(free_udp_port())])
    assert len(msgs) == 156


def test_fake_realtime_pacing():
    t0 = time.monotonic()
    msgs = run_fake(["--duration", "0.5", "--rate", "10", "--stdout", "--port", str(free_udp_port())])
    assert len(msgs) == 5
    assert time.monotonic() - t0 >= 0.35


def test_fake_bad_rate():
    assert fake_udp.main(["--rate", "0", "--port", str(free_udp_port())]) == 2


def _start_listen(argv: list[str]) -> tuple[threading.Thread, dict]:
    result: dict = {}

    def target():
        buf = io.StringIO()
        with redirect_stdout(buf):
            result["rc"] = listen.main(argv)
        result["out"] = buf.getvalue()

    th = threading.Thread(target=target, daemon=True)
    th.start()
    return th, result


def _send(port: int, payloads: list[bytes]) -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for p in payloads:
        s.sendto(p, ("127.0.0.1", port))
    s.close()


def test_listen_plus_fake_loopback():
    port = free_udp_port()
    th, res = _start_listen(["--bind", "127.0.0.1", "--port", str(port), "--count", "5", "--timeout", "10", "--validate"])
    time.sleep(0.3)
    assert cli.main(["fake", "--scenario", "flyby", "--duration", "3", "--port", str(port), "--no-realtime"]) == 0
    th.join(15)
    assert not th.is_alive()
    assert res["rc"] == 0
    lines = res["out"].splitlines()
    assert len(lines) == 5
    for line in lines:
        validate(parse(line))


def test_listen_validate_rsa_ok_and_invalid_radar(capsys):
    from pathlib import Path

    fx = Path(__file__).resolve().parent.parent / "fixtures"
    rsa = (fx / "rsa_message_example.jsonl").read_bytes()
    good = (fx / "radar_messages.jsonl").read_bytes().splitlines(keepends=True)

    port = free_udp_port()
    th, res = _start_listen(["--bind", "127.0.0.1", "--port", str(port), "--count", "3", "--timeout", "5", "--validate"])
    time.sleep(0.3)
    _send(port, [rsa, good[0], good[1]])
    th.join(10)
    assert res["rc"] == 0
    assert "rsa" in res["out"]

    port = free_udp_port()
    th, res = _start_listen(["--bind", "127.0.0.1", "--port", str(port), "--count", "2", "--timeout", "5", "--validate"])
    time.sleep(0.3)
    bad = good[0].replace(b',"snr_db":14.0', b"")
    _send(port, [rsa, bad])
    th.join(10)
    assert res["rc"] == 1
    assert "invalide" in capsys.readouterr().err


def test_listen_timeout_returns_0():
    port = free_udp_port()
    t0 = time.monotonic()
    th, res = _start_listen(["--bind", "127.0.0.1", "--port", str(port), "--timeout", "0.5", "--validate"])
    th.join(5)
    assert res["rc"] == 0
    assert 0.4 <= time.monotonic() - t0 < 3


def test_check_datagram():
    assert listen.check_datagram(b"garbage") is not None
    assert listen.check_datagram(b'{"src":"rsa","t":1}\n') is None
    line = b'{"src":"radar","t":1.0,"detected":false,"range_m":null,"range_sigma_m":null,"doppler_hz":0.0,"v_radial_mps":0.0,"snr_db":4.2}'
    assert listen.check_datagram(line + b"\n") is None
    assert listen.check_datagram(line) is not None  # missing newline
    assert listen.check_datagram(line + b"\n" + line + b"\n") is not None


def test_numpy_rng_seeded_isolated():
    # fake uses its own Generator: global numpy state untouched
    np.random.seed(0)
    a = np.random.rand()
    np.random.seed(0)
    run_fake(["--scenario", "approach", "--no-realtime", "--seed", "1", "--port", str(free_udp_port())])
    assert np.random.rand() == a
