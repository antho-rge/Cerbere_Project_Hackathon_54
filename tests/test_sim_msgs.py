from __future__ import annotations

import json
import threading
import time
from itertools import pairwise

import pytest

from pf.cli import sim as sim_cli
from pf.contract import RadarMsg, RsaMsg, decode, decode_datagram, encode
from pf.scenario import SCENARIOS
from pf.sim_msgs import SimConfig, Truth, generate, radar_detection_prob

DEMO = SCENARIOS["demo"]


def _events(name: str = "demo", **kw):
    return list(generate(SCENARIOS[name], **kw))


def test_same_seed_same_sequence_and_different_seed_differs():
    a, b = _events(seed=7), _events(seed=7)
    assert a == b
    assert a != _events(seed=8)


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_times_strictly_increasing(name):
    times = [t for t, _ in _events(name)]
    assert all(t2 > t1 for t1, t2 in pairwise(times))


def test_t0_offsets_times():
    ev = _events(t0=1_765_500_000.0)
    assert ev[0][0] >= 1_765_500_000.0
    assert all(abs(item.t - t) < 1e-3 for t, item in ev)


def test_none_never_detected():
    for _, item in _events("none"):
        if isinstance(item, (RsaMsg, RadarMsg)):
            assert not item.detected
        else:
            assert not item.present


def test_demo_rsa_detected_only_between_on_and_off():
    rsa = [m for _, m in _events() if isinstance(m, RsaMsg)]
    det = [m.t for m in rsa if m.detected]
    assert det
    assert all(DEMO.t_on_s - 2 <= t <= DEMO.t_off_s + 2 for t in det)
    # and reliably detected well inside the window (passive sees the whole flight)
    inside = [m for m in rsa if DEMO.t_on_s + 2 <= m.t <= DEMO.t_off_s - 2]
    assert sum(m.detected for m in inside) / len(inside) > 0.95


def test_demo_rsa_range_biased_by_p0_error():
    # p0_error -4 dB with the default model => ranges read ~1.58x too far on average (in log)
    import math

    ratios = [
        math.log10(m.range_m / DEMO.range_at(m.t - 1.0))
        for _, m in _events()
        if isinstance(m, RsaMsg) and m.detected and DEMO.range_at(m.t - 1.0)
    ]
    mean = sum(ratios) / len(ratios)
    assert 0.1 < mean < 0.3  # 4 dB / 20 = 0.2


def test_demo_radar_detected_only_under_30m():
    radar = [m for _, m in _events() if isinstance(m, RadarMsg)]
    det = [m for m in radar if m.detected]
    assert det
    for m in det:
        r = DEMO.range_at(m.t)
        assert r is not None and r < 30.0
        assert abs(DEMO.velocity_at(m.t)) >= SimConfig().radar_min_speed_mps


def test_hover_radar_never_detects():
    assert not any(m.detected for _, m in _events("hover") if isinstance(m, RadarMsg))


def test_rates_within_10_percent():
    ev = _events()
    dur = DEMO.duration_s
    cfg = SimConfig()
    for cls, rate in ((RsaMsg, cfg.rsa_rate_hz), (RadarMsg, cfg.radar_rate_hz), (Truth, cfg.truth_rate_hz)):
        n = sum(isinstance(m, cls) for _, m in ev)
        assert abs(n / dur - rate) <= 0.1 * rate, (cls.__name__, n / dur)


def test_all_messages_roundtrip_through_contract():
    for name in SCENARIOS:
        for _, m in _events(name):
            if isinstance(m, Truth):
                continue
            line = encode(m)
            back = decode(line)
            assert back.src == m.src and back.detected == m.detected
            obj = json.loads(line)
            if not m.detected:
                assert obj["range_m"] is None and obj["range_sigma_m"] is None


def test_radar_doppler_opposite_sign_and_not_detected_shape():
    radar = [m for _, m in _events() if isinstance(m, RadarMsg)]
    for m in radar:
        if m.detected:
            assert m.doppler_hz * m.v_radial_mps < 0
            assert m.range_sigma_m == 2.5
        else:
            assert m.range_m is None and m.range_sigma_m is None
            assert m.doppler_hz == 0.0 and m.v_radial_mps == 0.0
            assert 0.0 <= m.snr_db <= 6.0


def test_rsa_not_detected_shape():
    for _, m in _events("none"):
        if isinstance(m, RsaMsg):
            assert (m.f_center_hz, m.bw_hz, m.p_dbm, m.range_m, m.range_sigma_m) == (None,) * 5


def test_only_filters_messages_keeps_truth_and_values():
    full = _events()
    only_rsa = _events(only="rsa")
    assert not any(isinstance(m, RadarMsg) for _, m in only_rsa)
    assert any(isinstance(m, Truth) for _, m in only_rsa)
    assert [m for _, m in only_rsa if isinstance(m, RsaMsg)] == [m for _, m in full if isinstance(m, RsaMsg)]
    only_radar = _events(only="radar")
    assert not any(isinstance(m, RsaMsg) for _, m in only_radar)
    assert [m for _, m in only_radar if isinstance(m, RadarMsg)] == [
        m for _, m in full if isinstance(m, RadarMsg)
    ]


def test_rsa_floor_blocks_detection():
    cfg = SimConfig(rsa_floor_dbm=-20.0)
    assert not any(m.detected for _, m in generate(SCENARIOS["far"], cfg) if isinstance(m, RsaMsg))


def test_radar_detection_prob_profile():
    cfg = SimConfig()
    assert radar_detection_prob(10, cfg) == 1.0
    assert radar_detection_prob(25, cfg) == 1.0
    assert radar_detection_prob(27.5, cfg) == pytest.approx(0.5)
    assert radar_detection_prob(30, cfg) == 0.0


def test_drops_and_outliers():
    cfg = SimConfig(drop_prob=0.5)
    n = sum(isinstance(m, RsaMsg) for _, m in generate(DEMO, cfg))
    assert 0.35 * 261 < n < 0.65 * 261
    cfg = SimConfig(radar_outlier_prob=1.0, drop_prob=0.0)
    det = [m for _, m in generate(SCENARIOS["approach"], cfg) if isinstance(m, RadarMsg) and m.detected]
    assert det and all(0.0 <= m.range_m <= 150.0 for m in det)
    assert max(abs(m.range_m - SCENARIOS["approach"].range_at(m.t)) for m in det) > 20


# ---------------------------------------------------------------- CLI


class FakeClock:
    def __init__(self, t: float = 1_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def sleep(self, dt: float) -> None:
        self.t += dt


def _run(argv: list[str], clock: FakeClock | None = None) -> list:
    clock = clock or FakeClock()
    sink: list = []
    args = sim_cli.build_parser().parse_args(argv)
    assert sim_cli.run(args, sink, clock=clock, sleep=clock.sleep) == 0
    return sink


def test_cli_run_with_sink_paces_and_stamps_real_time():
    clock = FakeClock(1_000.0)
    sink = _run(["--scenario", "approach", "--speed", "2"], clock)
    assert clock.t == pytest.approx(1_000.0 + 60.0 / 2, abs=0.01)
    kinds = {k for k, _ in sink}
    assert kinds == {"contract", "truth"}
    ts = [p.t if k == "contract" else p["t"] for k, p in sink]
    assert ts[0] == pytest.approx(1_000.0)
    assert all(t2 >= t1 for t1, t2 in pairwise(ts))
    truth = [p for k, p in sink if k == "truth"]
    assert set(truth[0]) == {"src", "t", "present", "range_m", "v_radial_mps"}
    assert truth[0]["src"] == "truth" and truth[0]["range_m"] == 150.0
    json.dumps(truth)


def test_cli_only_no_truth_max_seconds():
    clock = FakeClock(0.0)
    sink = _run(["--scenario", "demo", "--only", "radar", "--no-truth", "--max-seconds", "5"], clock)
    assert sink and all(k == "contract" and isinstance(p, RadarMsg) for k, p in sink)
    assert clock.t <= 5.0 + 1e-9
    assert 20 <= len(sink) <= 26


def test_cli_loop_continues_past_scenario_end():
    clock = FakeClock(0.0)
    sink = _run(["--scenario", "approach", "--speed", "10", "--loop", "--max-seconds", "15"], clock)
    assert clock.t > 6.0 + 1.0  # one pass is 6 s real at speed 10
    assert len([1 for k, _ in sink if k == "truth"]) > 2 * 301


def test_cli_t0_in_past_skips_elapsed_part():
    clock = FakeClock(1_000.0)
    sink = _run(["--scenario", "approach", "--t0", str(1_000.0 - 50.0)], clock)
    truth = [p for k, p in sink if k == "truth"]
    assert truth[0]["range_m"] < 40.0  # starts mid-scenario (t ~ 49.5 s)
    assert clock.t == pytest.approx(1_010.0, abs=0.01)


def test_cli_t0_in_future_waits():
    clock = FakeClock(1_000.0)
    sink = _run(["--scenario", "approach", "--t0", "1003", "--max-seconds", "4"], clock)
    ts = [p.t if k == "contract" else p["t"] for k, p in sink]
    assert ts[0] == pytest.approx(1_003.0)


def test_cli_main_sends_real_udp():
    from pf.contract import UdpReceiver

    rx = UdpReceiver(port=0)
    tel = UdpReceiver(port=0)
    datagrams: list[bytes] = []
    truths: list[bytes] = []
    result: list[int] = []
    argv = ["--scenario", "approach", "--speed", "80", "--max-seconds", "0.5",
            "--port", str(rx.port), "--telemetry-port", str(tel.port)]
    th = threading.Thread(target=lambda: result.append(sim_cli.main(argv)))
    t_start = time.time()
    th.start()
    try:
        while True:
            got = rx.recv(0.05)
            g2 = tel.recv(0.0)
            if got:
                datagrams.append(got[0])
            if g2:
                truths.append(g2[0])
            if not got and not g2 and not th.is_alive():
                break
    finally:
        th.join(5)
        rx.close()
        tel.close()
    assert result == [0]
    assert time.time() - t_start < 4.0
    assert len(datagrams) > 50
    n_ok = 0
    for d in datagrams:
        msgs, errors = decode_datagram(d)
        assert errors == 0
        n_ok += len(msgs)
        for m in msgs:
            assert abs(m.t - t_start) < 5.0
    assert n_ok == len(datagrams)
    assert truths and json.loads(truths[0])["src"] == "truth"


def test_cli_telemetry_goes_to_localhost_even_with_lan_host():
    """Review #22: pf-fusion only listens to the side channel on 127.0.0.1, so --host must not move it."""
    from pf.contract import UdpReceiver

    tel = UdpReceiver(port=0)
    try:
        args = sim_cli.build_parser().parse_args(
            ["--scenario", "approach", "--speed", "50", "--max-seconds", "0.1", "--host", "127.0.0.2",
             "--port", "9", "--telemetry-port", str(tel.port)])  # fmt: skip
        assert args.telemetry_host == "127.0.0.1"
        assert sim_cli.run(args) == 0
        got = tel.recv(1.0)
        assert got is not None and json.loads(got[0])["src"] == "truth"
    finally:
        tel.close()
    args = sim_cli.build_parser().parse_args(["--telemetry-host", "10.0.0.5"])
    assert args.telemetry_host == "10.0.0.5"
