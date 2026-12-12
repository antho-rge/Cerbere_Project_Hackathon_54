"""H1 — compatibility with the real radar chain (`/home/nathan/hackdrone/radar`, `radar fake`).

Fixtures `tests/fixtures/radar_fake_<scenario>.jsonl` are verbatim stdout captures of the radar chain's
simulator, radar repository at commit 1c85bf1, captured with (from `/home/nathan/hackdrone/radar`):

    uv run --no-sync radar fake --scenario <scenario> --seed 1 --stdout --no-realtime --port 5169 \
        > tests/fixtures/radar_fake_<scenario>.jsonl

for <scenario> in approach, recede, flyby, hover, empty (UDP copy sent to an unused port). Defaults: 7.8 msg/s,
profile "wide". `t` = wall clock at capture + i/7.8 s, so scenario time = t - t of the first line.

Ground truth of `radar fake` (src/radar/fake_udp.py, copied below in `fake_truth`): straight legs between 45 m and
6 m at 5 m/s (7.8 s); flyby = approach leg, 3 s hover at 6 m, recede leg; hover = 20 m, v = 0 for 10 s; empty =
no target. A target slower than v_min gives no Doppler line, so `radar fake` never detects a hovering target.
Velocity convention: v_radial_mps < 0 when approaching, doppler_hz > 0 then (same as the contract example), so
`FusionConfig.radar_v_sign = 1` is right.

Findings (see NOTES.md, H1): the lines decode with no error; they carry 2 decimals on range/doppler (the strict
writer rule says 0.1 m / 0.1 Hz) — harmless for the tolerant reader. During the flyby hover the radar is blind and
the track keeps extrapolating the last radar velocity (-5 m/s) down to RANGE_MIN_M, even with passive messages:
test `test_flyby_hover_track_stays_near_target` is a strict xfail documenting that behaviour.
"""

from __future__ import annotations

import itertools
import json
from functools import cache
from pathlib import Path

import pytest

from pf.contract import RadarMsg, RsaMsg, decode, encode
from pf.fusion.tracker import FusionConfig, FusionEngine, FusionState
from pf.scenario import Scenario
from pf.sim_msgs import Truth, generate

FIXTURES = Path(__file__).parent / "fixtures"
SCENARIOS = ("approach", "recede", "flyby", "hover", "empty")
RATE_HZ = 7.8
RADAR_KEYS = ["src", "t", "detected", "range_m", "range_sigma_m", "doppler_hz", "v_radial_mps", "snr_db"]

# radar fake kinematics (src/radar/fake_udp.py @ 1c85bf1)
R_FAR_M, R_NEAR_M, SPEED_MPS, HOVER_S, HOVER_RANGE_M = 45.0, 6.0, 5.0, 3.0, 20.0
LEG_S = (R_FAR_M - R_NEAR_M) / SPEED_MPS


def fake_truth(name: str, t: float) -> float | None:
    """True range (m) of `radar fake` at scenario time t, or None without target."""
    if name == "empty":
        return None
    if name == "hover":
        return HOVER_RANGE_M
    if name == "approach":
        return R_FAR_M - SPEED_MPS * min(t, LEG_S)
    if name == "recede":
        return R_NEAR_M + SPEED_MPS * min(t, LEG_S)
    if t < LEG_S:  # flyby
        return R_FAR_M - SPEED_MPS * t
    if t < LEG_S + HOVER_S:
        return R_NEAR_M
    return R_NEAR_M + SPEED_MPS * min(t - LEG_S - HOVER_S, LEG_S)


def lines(name: str) -> list[str]:
    return (FIXTURES / f"radar_fake_{name}.jsonl").read_text(encoding="utf-8").splitlines()


@cache
def msgs(name: str) -> tuple[RadarMsg, ...]:
    out = []
    for line in lines(name):
        m = decode(line)
        assert isinstance(m, RadarMsg)
        out.append(m)
    return tuple(out)


def t0(name: str) -> float:
    t = msgs(name)[0].t
    assert t is not None
    return t


Sample = tuple[float, RadarMsg | RsaMsg, FusionState]  # (scenario time, message, state just after it)


def run(events: list[tuple[float, RadarMsg | RsaMsg]], start: float) -> list[Sample]:
    eng = FusionEngine()
    out = []
    for t, m in events:
        eng.on_message(m, t)
        out.append((t - start, m, eng.state(t)))
    return out


@cache
def run_radar(name: str) -> tuple[Sample, ...]:
    """Feed the captured radar messages to a fresh engine, in their own time `t`."""
    return tuple(run([(m.t, m) for m in msgs(name)], t0(name)))  # type: ignore[misc]


FLYBY_SCENARIO = Scenario(  # pf.scenario twin of `radar fake --scenario flyby`, for the rsa stream
    name="radar_fake_flyby",
    waypoints=((0.0, R_FAR_M), (LEG_S, R_NEAR_M), (LEG_S + HOVER_S, R_NEAR_M), (2 * LEG_S + HOVER_S, R_FAR_M)),
    t_on_s=0.0,
    t_off_s=2 * LEG_S + HOVER_S,
)


@cache
def run_combined(seed: int) -> tuple[Sample, ...]:
    """flyby radar capture + simulated rsa messages (pf.sim_msgs, only="rsa") on the same clock."""
    start = t0("flyby")
    rsa = [(t, m) for t, m in generate(FLYBY_SCENARIO, seed=seed, t0=start, only="rsa") if not isinstance(m, Truth)]
    radar = [(m.t, m) for m in msgs("flyby")]
    events = sorted(rsa + radar, key=lambda e: (e[0], e[1].src))  # type: ignore[arg-type]
    return tuple(run(events, start))  # type: ignore[arg-type]


# ---------------------------------------------------------------- the captures themselves
@pytest.mark.parametrize("name", SCENARIOS)
def test_fixture_is_pure_jsonl_and_small(name: str) -> None:
    path = FIXTURES / f"radar_fake_{name}.jsonl"
    assert path.stat().st_size < 100_000
    ls = lines(name)
    assert 0 < len(ls) <= 500
    for line in ls:
        obj = json.loads(line)
        assert list(obj) == RADAR_KEYS  # every key, contract order: the radar writer is strict too


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_line_decodes(name: str) -> None:
    assert len(msgs(name)) == len(lines(name))  # decode() raised on none


@pytest.mark.parametrize("name", SCENARIOS)
def test_strict_reencoding(name: str) -> None:
    rounding = {"t": 0.0005, "range_m": 0.05, "range_sigma_m": 0.05, "doppler_hz": 0.05, "v_radial_mps": 0.005,
                "snr_db": 0.05}
    for line in lines(name):
        out = encode(decode(line))
        assert out.endswith(b"\n") and out.count(b"\n") == 1
        text = out.decode("utf-8")
        assert "NaN" not in text and "Infinity" not in text
        again = json.loads(text)
        assert list(again) == RADAR_KEYS
        assert decode(out) == decode(text)  # stable
        orig = json.loads(line)
        assert again["src"] == "radar" and again["detected"] is orig["detected"]
        for key, tol in rounding.items():
            if orig[key] is None:
                assert again[key] is None
            else:
                assert abs(again[key] - orig[key]) <= tol + 1e-9, (key, orig[key], again[key])


@pytest.mark.parametrize("name", SCENARIOS)
def test_cadence_and_message_shape(name: str) -> None:
    ms = msgs(name)
    ts = [m.t for m in ms]
    assert all(t is not None for t in ts)
    dts = [b - a for a, b in itertools.pairwise(ts)]  # type: ignore[operator]
    assert all(abs(dt - 1.0 / RATE_HZ) < 0.002 for dt in dts)  # 7.8 Hz, t rounded to the ms
    for m in ms:
        if m.detected:
            assert m.v_radial_mps is not None and m.doppler_hz is not None
            assert m.doppler_hz * m.v_radial_mps < 0  # doppler > 0 <=> approaching (v < 0)
            if m.range_m is not None:
                assert m.range_sigma_m is not None and m.range_sigma_m > 0
        else:  # non-detection: no range; doppler/v = 0.0 (not a velocity), snr = noise peak
            assert m.range_m is None and m.range_sigma_m is None
            assert m.v_radial_mps == 0.0 and m.doppler_hz == 0.0


def test_announced_range_sigma_is_honest() -> None:
    """Received range_m against the fake's truth: ~95 % within 2 sigma, all within 4 sigma."""
    z = []
    for name in ("approach", "recede", "flyby"):
        for m in msgs(name):
            if m.range_m is not None:
                truth = fake_truth(name, m.t - t0(name))  # type: ignore[operator]
                assert truth is not None and m.range_sigma_m is not None
                z.append(abs(m.range_m - truth) / m.range_sigma_m)
    assert len(z) > 100
    assert max(z) < 4.0
    assert sum(v < 2.0 for v in z) / len(z) > 0.9


# ---------------------------------------------------------------- radar alone through the fusion engine
def test_default_velocity_sign() -> None:
    assert FusionConfig().radar_v_sign == 1.0


def test_empty_never_detected() -> None:
    for _, m, st in run_radar("empty"):
        assert not m.detected
        assert st.verdict == "none" and not st.detected and st.status == "no_drone" and st.range_m is None


def test_hover_is_invisible_to_the_doppler_radar() -> None:
    """Documented behaviour: a hovering target (v = 0) gives no Doppler line, so radar alone never sees it."""
    for _, m, st in run_radar("hover"):
        assert not m.detected
        assert st.verdict == "none" and st.status == "no_drone"


def _check_leg(name: str, samples: tuple[Sample, ...] | list[Sample], t_a: float, t_b: float, sign: int) -> None:
    """While radar_only on [t_a, t_b]: range consistent with truth and received ranges, velocity sign."""
    leg = [(ts, m, st) for ts, m, st in samples if t_a <= ts <= t_b and st.verdict == "radar_only"]
    assert len(leg) >= 10
    recent: list[float] = []
    for ts, m, st in leg:
        if m.range_m is not None:
            recent = (recent + [m.range_m])[-8:]  # ~1 s of received ranges
        truth = fake_truth(name, ts)
        assert st.range_m is not None and st.range_sigma_m is not None and truth is not None
        assert abs(st.range_m - truth) < max(3.0, 3.0 * st.range_sigma_m), (ts, st.range_m, truth)
        if recent:
            assert min(recent) - 5.0 <= st.range_m <= max(recent) + 5.0
        assert st.v_radial_mps is not None and st.v_radial_mps * sign > 0
        assert abs(st.v_radial_mps - sign * SPEED_MPS) < 0.5
        assert st.approaching is (sign < 0)


def test_approach_radar_only() -> None:
    samples = run_radar("approach")
    assert any(st.verdict == "radar_only" for _, _, st in samples)
    first = next(ts for ts, _, st in samples if st.verdict == "radar_only")
    _check_leg("approach", samples, first, LEG_S, -1)
    assert samples[-1][2].range_m == pytest.approx(R_NEAR_M + SPEED_MPS * 0.2, abs=2.0)  # last line at 7.56 s


def test_recede_radar_only() -> None:
    samples = run_radar("recede")
    first = next(ts for ts, _, st in samples if st.verdict == "radar_only")
    last = max(ts for ts, _, st in samples if st.verdict == "radar_only")
    _check_leg("recede", samples, first, last, +1)


def test_flyby_radar_only_both_legs() -> None:
    samples = run_radar("flyby")
    first = next(ts for ts, _, st in samples if st.verdict == "radar_only")
    _check_leg("flyby", samples, first, LEG_S, -1)
    # The hover is Doppler-blind: presence lapses (radar_only needs 2 detections within 1 s).
    assert all(st.verdict == "none" for ts, _, st in samples if LEG_S + 1.0 < ts < LEG_S + HOVER_S)
    # Recede leg: after the re-acquisition transient (velocity flips from -5 to +5 m/s), sign and range hold.
    t_back = LEG_S + HOVER_S
    assert any(st.verdict == "radar_only" for ts, _, st in samples if t_back < ts < t_back + 1.0)
    _check_leg("flyby", samples, t_back + 2.0, 2 * LEG_S + HOVER_S - 0.5, +1)


# ---------------------------------------------------------------- radar capture + simulated passive chain
@pytest.mark.parametrize("seed", range(3))
def test_flyby_with_rsa_reaches_confirmed(seed: int) -> None:
    samples = run_combined(seed)
    confirmed = [(ts, st) for ts, _, st in samples if st.verdict == "confirmed"]
    assert len(confirmed) >= 20
    assert any(ts < LEG_S for ts, _ in confirmed) and any(ts > LEG_S + HOVER_S for ts, _ in confirmed)
    t_first = confirmed[0][0]
    for ts, st in confirmed:
        if ts < t_first + 1.0 or LEG_S - 1.0 < ts < LEG_S + HOVER_S + 2.0:
            continue  # convergence from the passive track; hover and re-acquisition (see the xfail below)
        truth = fake_truth("flyby", ts)
        assert st.range_m is not None and truth is not None
        assert st.range_sigma_m is not None and st.range_sigma_m < 5.0
        assert abs(st.range_m - truth) < max(3.0, 3.0 * st.range_sigma_m), (ts, st.range_m, truth)
        assert st.v_radial_mps is not None and (st.v_radial_mps < 0) is (ts < LEG_S)
    # Before the radar sees anything, the passive chain alone gives "passive".
    assert any(st.verdict == "passive" for ts, _, st in samples if ts < 3.5)


@pytest.mark.xfail(
    strict=True,
    reason="H1 finding (NOTES.md): Doppler-blind hover; the track extrapolates the last radar velocity "
    "(-5 m/s) down to RANGE_MIN_M although the target hovers at 6 m and passive messages keep arriving",
)
def test_flyby_hover_track_stays_near_target() -> None:
    samples = run_combined(0)
    hover = [st for ts, _, st in samples if LEG_S + 1.0 < ts < LEG_S + HOVER_S and st.range_m is not None]
    assert hover
    assert all(st.range_m is not None and st.range_m > 3.0 for st in hover)

