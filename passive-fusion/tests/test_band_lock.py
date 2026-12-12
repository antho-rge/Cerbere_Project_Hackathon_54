"""Bonus B3 — band lock: frozen-band measurement in the detector, focused RSA sweeps (SPEC §9.4)."""

from __future__ import annotations

import warnings

import numpy as np
import pytest

from pf.cli.detect import build_parser, run
from pf.config import BANDS_HZ
from pf.contract import RsaMsg
from pf.detect.detector import Detector, DetectorConfig
from pf.scenario import Scenario
from pf.spectrum.rsa import FakeRsaDevice, RsaSource, segment_plan
from pf.spectrum.sim import SimSource

T0 = 1_797_000_000.0
SEG_S = 1.0 / 48.0  # virtual acquisition time of one segment: 6 segments -> 8 full sweeps/s
DRONE = (5.800e9, 10e6, -60.0)
WIFI = (2.437e9, 20e6, -70.0)  # present from the start: absorbed by the reference
T_ON, T_OFF, T_END = 8.0, 24.0, 32.0


# ------------------------------------------------------------------ RsaSource.set_focus


def _source(*emitters) -> tuple[RsaSource, FakeRsaDevice]:
    dev = FakeRsaDevice(emitters or (DRONE,))
    return RsaSource(dev, clock=lambda: T0 + dev.calls * SEG_S), dev


def _seg_mask(src: RsaSource, segs) -> np.ndarray:
    half = 20e6
    m = np.zeros(src.freqs_hz.shape, dtype=bool)
    for k in segs:
        c = src.plan[k]
        m |= (src.freqs_hz >= c - half) & (src.freqs_hz < c + half)
    return m


def test_focus_sweeps_overlapping_segments_with_one_full_sweep_in_five():
    src, dev = _source()
    src.set_focus((5.793e9, 5.807e9))  # straddles the 5785 / 5825 MHz segments
    assert src.focus_segments == (3, 4)
    assert src.focus_hz == (5.793e9, 5.807e9)
    it = src.frames()
    calls, frames = [], []
    for _ in range(10):
        before = dev.calls
        frames.append(next(it))
        calls.append(dev.calls - before)
    assert calls == [2, 2, 2, 2, 6] * 2
    inside = _seg_mask(src, (3, 4))
    for k, fr in enumerate(frames):
        assert fr.freqs_hz is src.freqs_hz  # constant grid, SPEC §7.5
        assert fr.power_dbm.dtype == np.float32
        if k % 5 == 4:
            assert np.all(np.isfinite(fr.power_dbm))
        else:
            assert np.all(np.isfinite(fr.power_dbm[inside]))
            assert np.all(np.isnan(fr.power_dbm[~inside]))
    assert (src.n_partial, src.n_full, src.n_segments) == (8, 2, 8 * 2 + 2 * 6)
    # Same power in the focused bins whether the sweep is partial or full.
    lin = [10 ** (fr.power_dbm[inside].astype(np.float64) / 10) for fr in frames[3:5]]
    assert abs(10 * np.log10(lin[0].sum() / lin[1].sum())) < 0.2
    t = np.array([fr.t for fr in frames])
    assert np.all(np.diff(t) > 0)
    src.close()


def test_focus_none_same_or_useless_band():
    src, dev = _source()
    src.set_focus((5.790e9, 5.800e9))  # one segment
    assert src.focus_segments == (3,)
    it = src.frames()
    next(it)
    next(it)
    src.set_focus((5.791e9, 5.799e9))  # same segment: the 1-in-5 cycle goes on
    before = dev.calls
    for _ in range(3):
        next(it)
    assert dev.calls - before == 1 + 1 + 6
    src.set_focus(None)
    assert src.focus_segments is None and src.focus_hz is None
    before = dev.calls
    next(it)
    assert dev.calls - before == 6
    src.set_focus((3.0e9, 3.1e9))  # outside every segment: full sweeps
    assert src.focus_segments is None
    src.set_focus((2.0e9, 6.0e9))  # every segment: full sweeps
    assert src.focus_segments is None
    for bad in ((5.8e9, 5.7e9), (float("nan"), 5.8e9)):
        with pytest.raises(ValueError):
            src.set_focus(bad)
    full = src.sweep()  # pf-rsa-check path: still a full sweep
    assert np.all(np.isfinite(full.power_dbm))
    src.close()


def test_partial_frames_keep_detector_quiet_and_unwarned():
    """Partial frames: no interpolation warning, the emitter is measured, unmeasured bins stay silent."""
    src, dev = _source(WIFI)
    det = Detector(DetectorConfig(baseline_s=3.0))
    it = src.frames()
    out = []
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        while True:
            fr = next(it)
            if fr.t - T0 > 3.5 and dev.emitters[-1] != DRONE:
                dev.emitters = (WIFI, DRONE)
                src.set_focus((5.793e9, 5.807e9))
            d = det.push(fr)
            if d is not None:
                out.append(d)
            if fr.t - T0 > 9.0:
                break
    assert det.state == "armed"
    late = [d for d in out if d.t - T0 > 6.0]
    assert late and all(d.detected for d in late)
    assert all(abs(d.p_dbm - DRONE[2]) < 1.5 and abs(d.f_center_hz - DRONE[0]) < 0.5e6 for d in late)
    # Out-of-focus bins still get a statistic from the full sweeps (≥ 3 per 1 s window here).
    stats = det.last_stats()
    assert stats is not None and np.all(np.isfinite(stats[1]))
    src.close()


# ------------------------------------------------------------------ pf-detect on FakeRsaDevice


class _Scheduled(FakeRsaDevice):
    """Fake RSA whose drone emits on [T_ON, T_OFF) of virtual time; records each acquisition."""

    def __init__(self) -> None:
        super().__init__((WIFI,), seed=3)
        self.log: list[tuple[float, float]] = []  # (virtual t, segment centre)

    def now(self) -> float:
        return T0 + self.calls * SEG_S

    def acquire(self, center_hz: float):
        t = self.now() - T0
        self.emitters = (WIFI, DRONE) if T_ON <= t < T_OFF else (WIFI,)
        self.log.append((t, center_hz))
        return super().acquire(center_hz)


def _run_fake(*extra: str):
    devs: list[_Scheduled] = []

    def factory():
        devs.append(_Scheduled())
        return devs[-1]

    args = build_parser().parse_args([
        "--source", "rsa", "--baseline", "5", "--max-seconds", str(T_END), "--bands", "2400:2480,5725:5885",
        "--cal", "/nonexistent/calibration.json", *extra,
    ])  # fmt: skip
    msgs: list[RsaMsg] = []
    tel: list[dict] = []
    logs: list[str] = []
    clock = lambda: devs[-1].now() if devs else T0
    rc = run(args, msgs, tel, clock=clock, device_factory=factory, log=logs.append)
    assert rc == 0 and len(devs) == 1
    return msgs, tel, logs, devs[0].log


@pytest.fixture(scope="module")
def locked_run():
    return _run_fake()


def _sweeps(acq: list[tuple[float, float]], t0: float, t1: float) -> tuple[int, int]:
    """(full sweeps, segments) acquired in [t0, t1) of virtual time."""
    sel = [c for t, c in acq if t0 <= t < t1]
    return sum(abs(c - 2.42e9) < 1 for c in sel), len(sel)


def test_lock_engages_restricts_sweeps_and_releases(locked_run):
    _, _, logs, acq = locked_run
    lock = [line for line in logs if line.startswith("Verrou de bande : ")]
    assert len(lock) == 1 and "5793,0–5807," in lock[0] and "2 segment(s) sur 6" in lock[0]
    assert logs.index(lock[0]) < logs.index("Verrou de bande relâché : balayage complet")
    # Before the drone: full sweeps only (8 per second, 6 segments each).
    full, segs = _sweeps(acq, 1.0, T_ON)
    assert segs == 6 * full and full == pytest.approx(8 * (T_ON - 1.0), abs=1)
    # Locked: 4 partial sweeps of 2 segments + 1 full sweep, so 2.8 segments per sweep.
    full, segs = _sweeps(acq, T_ON + 4.0, T_OFF)
    n_sweeps = 5 * full
    assert segs / n_sweeps == pytest.approx((4 * 2 + 6) / 5, abs=0.2)
    assert n_sweeps / (T_OFF - T_ON - 4.0) > 2 * 8  # more than twice the sweep rate
    # Released after the drone stops: full sweeps again.
    full, segs = _sweeps(acq, T_OFF + 4.0, T_END)
    assert segs == 6 * full and full > 0


def test_locked_detection_and_power_stay_right(locked_run):
    msgs, *_ = locked_run
    on = [m for m in msgs if T_ON + 4.0 <= m.t - T0 < T_OFF]
    assert on and all(m.detected and m.p_dbm is not None for m in on)
    for m in on:
        assert abs(m.p_dbm - DRONE[2]) < 1.5
        assert abs(m.f_center_hz - DRONE[0]) < 0.5e6
        assert m.bw_hz == pytest.approx(DRONE[1], abs=0.5e6)
    assert not any(m.detected for m in msgs if m.t - T0 < T_ON)
    after = [m for m in msgs if m.t - T0 >= T_OFF + 3.0]
    assert after and not any(m.detected for m in after)


def test_locked_telemetry_spectrum_stays_complete(locked_run):
    _, tel, _, _ = locked_run
    locked = [x for x in tel if T_ON + 4.0 <= x["t"] - T0 < T_OFF]
    assert locked
    n = len(tel[-1]["f_hz"])
    for x in locked:
        assert len(x["f_hz"]) == len(x["p_dbm"]) == n
        assert all(v is not None for v in x["p_dbm"])
        assert x["band_hz"] is not None and x["band_hz"][0] < DRONE[0] < x["band_hz"][1]


def test_no_band_lock_option():
    msgs, _, logs, acq = _run_fake("--no-band-lock")
    assert not any(line.startswith("Verrou") for line in logs)
    full, segs = _sweeps(acq, 0.0, T_END)
    assert segs == 6 * full
    assert any(m.detected and m.p_dbm is not None for m in msgs)


def test_sim_source_unaffected_by_band_lock():
    """SimSource has no set_focus: pf-detect runs as before, no lock line, same message cadence."""
    args = build_parser().parse_args([
        "--source", "sim", "--scenario", "hover", "--no-realtime", "--t0", str(T0),
        "--baseline", "3", "--max-seconds", "12", "--cal", "/nonexistent/calibration.json",
    ])  # fmt: skip
    msgs: list[RsaMsg] = []
    logs: list[str] = []
    assert run(args, msgs, None, log=logs.append) == 0
    assert not any(line.startswith("Verrou") for line in logs)
    np.testing.assert_allclose(np.diff([m.t for m in msgs]), 0.5, atol=1e-6)
    assert any(m.detected and m.p_dbm is not None for m in msgs)


# ------------------------------------------------------------------ partial frames on SimSource


SHORT = Scenario(name="short", waypoints=((0, 120), (40, 40)), t_on_s=10.0, t_off_s=28.0)
NONE = Scenario(name="none40", waypoints=((0, 200), (40, 200)), t_on_s=0.0, t_off_s=40.0, emitting=False)
PLAN = segment_plan(BANDS_HZ, 40e6)
FAST_HZ = 48.0 / (4 * 2 + 6) * 5  # sweep rate while locked on 2 segments (≈ 17 Hz)


def _focused_run(scenario: Scenario, seed: int, forced: tuple[float, float] | None = None):
    """SimSource at the locked sweep rate, fed like a band-locked RSA: full sweeps at ≈ 8.6 Hz
    until the detector locks (or `forced`), then partial frames (bins of the segments that
    overlap the band) with one full sweep in five."""
    det = Detector(DetectorConfig(baseline_s=8.0))
    out, n, cycle = [], 0, 0
    for fr in SimSource(scenario, seed=seed, sweep_rate_hz=FAST_HZ, t0=T0).frames():
        if fr.t - T0 > scenario.duration_s:
            break
        band = det.locked_band_hz if forced is None or det.state == "baseline" else forced
        if band is None:
            n += 1
            if n % 2:
                continue  # unfocused: half the sweep rate
            cycle = 0
        else:
            cycle += 1
            if cycle % 5:
                keep = np.zeros(fr.freqs_hz.shape, dtype=bool)
                for c in PLAN:
                    if c - 20e6 < band[1] and c + 20e6 > band[0]:
                        keep |= (fr.freqs_hz >= c - 20e6) & (fr.freqs_hz < c + 20e6)
                power = fr.power_dbm.copy()
                power[~keep] = np.nan
                fr = type(fr)(fr.t, fr.freqs_hz, power, fr.bin_hz, fr.rbw_hz, fr.calibrated, fr.overrange)
        d = det.push(fr)
        if d is not None:
            out.append((d, det.locked_band_hz))
    return out


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_no_false_alarm_with_partial_frames(seed):
    """Noise + bursty Wi-Fi, focus forced on a band without emitter: never a detection."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = _focused_run(NONE, seed, forced=(5.793e9, 5.807e9))
    armed = [d for d, _ in out if d.t - T0 > 8.5]
    assert len(armed) > 50 and not any(d.detected for d in armed)


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_locked_sim_drone_measured_in_band_and_released(seed):
    out = _focused_run(SHORT, seed)
    rel = [(d.t - T0, d, lock) for d, lock in out]
    assert not any(d.detected for t, d, _ in rel if t < SHORT.t_on_s or t > SHORT.t_off_s + 3.0)
    on = [(d, lock) for t, d, lock in rel if SHORT.t_on_s + 3.0 <= t <= SHORT.t_off_s]
    assert sum(d.detected for d, _ in on) >= 0.9 * len(on)
    assert sum(lock is not None for _, lock in on) >= 0.8 * len(on)
    for d, _ in on:
        if d.f_center_hz is not None:  # never a group outside the drone band
            assert abs(d.f_center_hz - SHORT.f_center_hz) < 2e6
    assert rel[-1][2] is None  # lock released after the drone stops
