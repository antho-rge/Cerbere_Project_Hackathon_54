from __future__ import annotations

import pytest

from pf.scenario import SCENARIOS


def test_all_scenarios_present() -> None:
    assert set(SCENARIOS) == {"demo", "approach", "hover", "far", "none", "radar_flyby"}
    assert SCENARIOS["demo"].duration_s == 130
    for name in ("approach", "hover", "far", "none"):
        assert SCENARIOS[name].duration_s == 60


def test_demo_values() -> None:
    d = SCENARIOS["demo"]
    assert d.range_at(5) is None
    assert d.velocity_at(5) is None
    assert d.present(5) is False
    assert d.range_at(15) == 200
    assert d.range_at(40) == 120
    assert d.velocity_at(40) == -4.0
    assert d.range_at(66) == pytest.approx(25)
    assert d.range_at(72) == 10
    assert d.velocity_at(75) == 2.5
    assert d.range_at(78) == pytest.approx(25)
    assert d.range_at(97) == pytest.approx(95)
    assert d.present(116) is False
    assert d.range_at(116) is None


def test_demo_under_25m_window() -> None:
    d = SCENARIOS["demo"]
    under = [t / 10 for t in range(1300) if (r := d.range_at(t / 10)) is not None and r < 25]
    assert min(under) == pytest.approx(66.1) and max(under) == pytest.approx(77.9)


def test_velocity_at_breakpoint_takes_starting_segment() -> None:
    d = SCENARIOS["demo"]
    assert d.velocity_at(20) == -4.0
    assert d.velocity_at(60) == -2.5
    assert d.velocity_at(72) == 2.5
    assert d.velocity_at(84) == pytest.approx(110 / 26)
    assert d.velocity_at(15) == 0.0


def test_approach_hover_far() -> None:
    a = SCENARIOS["approach"]
    assert a.present(0) and a.range_at(0) == 150 and a.range_at(60) == 5
    assert a.range_at(30) == pytest.approx(77.5)
    assert a.velocity_at(30) == pytest.approx(-145 / 60)
    h = SCENARIOS["hover"]
    assert h.range_at(30) == 15 and h.velocity_at(30) == 0.0
    f = SCENARIOS["far"]
    assert f.range_at(10) == 300 and f.present(59.9)


def test_none_never_present() -> None:
    n = SCENARIOS["none"]
    for t in (0.0, 10.0, 30.0, 60.0):
        assert n.present(t) is False
        assert n.range_at(t) is None
        assert n.velocity_at(t) is None


def test_radar_flyby_matches_radar_fake_kinematics() -> None:
    """Same trajectory as `radar fake --scenario flyby` (radar repo, src/radar/fake_udp.py)."""
    s = SCENARIOS["radar_flyby"]
    assert s.duration_s == pytest.approx(18.6)
    assert (s.f_center_hz, s.bw_hz) == (5.8e9, 10e6)
    for t in (0.0, 5.0, 9.0, 15.0, 18.6):
        assert s.present(t)
    # waypoints
    assert s.range_at(0.0) == 45.0
    assert s.range_at(7.8) == pytest.approx(6.0)
    assert s.range_at(10.8) == pytest.approx(6.0)
    assert s.range_at(18.6) == pytest.approx(45.0)
    # legs at 5 m/s, 3 s still in between
    assert s.range_at(4.0) == pytest.approx(25.0)
    assert s.velocity_at(4.0) == pytest.approx(-5.0)
    assert s.range_at(9.0) == pytest.approx(6.0) and s.velocity_at(9.0) == 0.0
    assert s.range_at(14.8) == pytest.approx(26.0)
    assert s.velocity_at(14.8) == pytest.approx(5.0)


def _radar_fake_range(t: float) -> float:
    """radar fake flyby (R_FAR 45, R_NEAR 6, 5 m/s, HOVER 3 s), looped with t % 18.6 like `radar fake --loop`."""
    t %= 18.6
    if t < 7.8:
        return 45.0 - 5.0 * t
    if t < 10.8:
        return 6.0
    return 6.0 + 5.0 * (t - 10.8)


def test_radar_flyby_detect_loop_follows_radar_fake() -> None:
    """`pf-detect --scenario radar_flyby --loop` keeps the drone going past 18.6 s, in phase with radar fake."""
    from pf.cli.detect import build_parser, run
    from pf.spectrum.sim import SimSource

    t0 = 1_765_000_000.0
    args = build_parser().parse_args(
        ["--source", "sim", "--scenario", "radar_flyby", "--loop", "--no-realtime", "--t0", str(t0),
         "--max-seconds", "40", "--cal", "/nonexistent/calibration.json"]
    )  # fmt: skip
    assert args.loop
    src = SimSource(SCENARIOS["radar_flyby"], t0=t0, loop=True, sweep_rate_hz=8.0)
    frames = src.frames()
    times = [next(frames).t - t0 for _ in range(8 * 40)]
    src.close()
    assert times[-1] > 2 * 18.6  # still going after two periods
    msgs: list = []
    assert run(args, msgs, [], log=lambda _: None) == 0
    assert msgs and msgs[-1].t - t0 > 2 * 18.6
    for t in (3.0, 9.0, 22.0, 30.0, 40.0):
        r = SCENARIOS["radar_flyby"].range_at(t % SCENARIOS["radar_flyby"].duration_s)
        assert r == pytest.approx(_radar_fake_range(t))
