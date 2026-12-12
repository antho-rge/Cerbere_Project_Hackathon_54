"""Bonus B3 (--notch) and B4 (three tones), end to end:
IQSimulator -> Channelizer -> DopplerProcessor through `run_pipeline` (SPEC §8 Bonus).
"""

from __future__ import annotations

import functools
from dataclasses import replace

import numpy as np
import pytest

from radar.config import C, RadarConfig
from radar.pipeline import run_pipeline
from radar.sim import IQSimulator, scenario
from radar.types import Detection

T_UNIX = 1765500000.0


class _Source:
    """IQSource over an IQSimulator, `seconds` long, optionally amplitude-modulated by a
    mains line (1 + m cos 2π f t) on the whole received signal (e.g. supply ripple on the
    receiver gain): every tone's envelope then carries a line at f."""

    def __init__(self, sim: IQSimulator, seconds: float, line_hz: float = 0.0, line_m: float = 0.0):
        self.sim = sim
        self.sample_rate = sim.sample_rate
        self._left = int(round(seconds * sim.sample_rate))
        self._n = 0
        self.line_hz, self.line_m = line_hz, line_m

    def read(self, n: int):
        n = min(int(n), self._left)
        if n <= 0:
            return None
        self._left -= n
        x = self.sim.read(n)
        if self.line_m:
            t = (self._n + np.arange(len(x))) / self.sample_rate
            x = (x * (1.0 + self.line_m * np.cos(2 * np.pi * self.line_hz * t + 0.4))).astype(x.dtype)
        self._n += len(x)
        return x

    def close(self) -> None:
        pass


@functools.lru_cache(maxsize=None)
def _run(profile: str, echo_dbc: float = -60.0, notch: tuple[float, ...] = (),
         line_m: float = 0.0, seed: int = 0):
    """Frames after the first second: list of (Detection, true range, true Doppler)."""
    cfg = RadarConfig.from_profile(profile, notch_hz=notch)
    cfg.validate()
    params, targets, duration = scenario("approach")
    params = replace(params, echo_dbc_override=echo_dbc, seed=seed)
    sim = IQSimulator(cfg, params, targets)
    lam = C / float(np.mean(cfg.tones_hz))
    half = cfg.frame_len / 2 / cfg.slow_rate
    out: list[tuple[Detection, float, float]] = []

    def sink(det: Detection) -> None:
        t_sim = det.t - T_UNIX
        if t_sim - half >= 1.0 - 1e-9:
            r, v = sim.truth(t_sim)[0]
            out.append((det, r, -2.0 * v / lam))

    run_pipeline(cfg, _Source(sim, duration, 50.0, line_m), [sink], t0=T_UNIX)
    return out


def _range_err(frames) -> np.ndarray:
    return np.array([d.range_m - r for d, r, _ in frames if d.detected and d.range_m is not None])


# ---- B4: three tones ------------------------------------------------------------

def test_three_tones_approach_m60_vs_wide():
    wide = _run("wide")
    three = _run("wide3")
    det = [f for f in three if f[0].detected]
    assert len(det) >= 0.9 * len(three)
    assert all(len(d.tone_snr_db) == 3 for d, _, _ in det)
    assert np.median([abs(d.doppler_hz - fd) for d, _, fd in det]) <= 2.0
    assert np.mean([np.sign(d.doppler_hz) == np.sign(fd) for d, _, fd in det]) >= 0.95
    e3, e2 = _range_err(three), _range_err(wide)
    assert len(e3) >= 0.8 * len(det)
    m3, m2 = float(np.median(np.abs(e3))), float(np.median(np.abs(e2)))
    assert m3 <= m2 + 0.5, (m3, m2)
    # the published sigma follows the extra tone (≈ −9 % at equal SNR)
    s3 = np.median([d.range_sigma_m for d, _, _ in three if d.range_sigma_m is not None])
    s2 = np.median([d.range_sigma_m for d, _, _ in wide if d.range_sigma_m is not None])
    assert s3 < s2


# wide3 under a TX/RX clock error and a common offset at the edge of the ±20 kHz range (review F2):
# with the third tone at 869.850 MHz (100 kHz from 869.950 = stage1_rate, a first-rank CIC fold,
# only 36 dB down at −20 kHz), the 4 Hz beat (40 ppm × 100 kHz) blinded the detector (slow
# clutter) and made `radar calibrate` (v_min 0.5 m/s) detect an empty sky.
OLD_WIDE3 = (868.950e6, 869.850e6, 869.950e6)


def _run_ppm(tones, scen: str, ppm: float, cfo_hz: float = -20e3, v_min: float = 2.0, seconds: float = 5.0):
    cfg = RadarConfig.from_profile("wide3", v_min_mps=v_min)
    if tones is not None:
        cfg = cfg.replace(tones_hz=tones)  # no validate(): the old tones are refused now
    else:
        cfg.validate()
    params, targets, _ = scenario(scen)
    params = replace(params, cfo_hz=cfo_hz, clock_ppm=ppm, cfo_drift_hz_s=0.0)
    if scen == "approach":
        params = replace(params, echo_dbc_override=-60.0)
    dets: list[Detection] = []
    run_pipeline(cfg, _Source(IQSimulator(cfg, params, targets), seconds), [dets.append], t0=T_UNIX)
    return [d for d in dets if d.t - T_UNIX >= 1.3]  # after acquisition + first full frame


@pytest.mark.parametrize("ppm,cfo_hz", [(40.0, -20e3), (20.0, -20e3), (40.0, 20e3)])
def test_wide3_clock_ppm_and_cfo_keeps_detection(ppm, cfo_hz):
    dets = _run_ppm(None, "approach", ppm, cfo_hz)
    assert dets and sum(d.detected for d in dets) >= 0.95 * len(dets)
    assert all(len(d.tone_snr_db) == 3 for d in dets if d.detected)


@pytest.mark.parametrize("ppm,v_min", [(40.0, 2.0), (30.0, 0.5)])
def test_wide3_clock_ppm_and_cfo_no_false_detection(ppm, v_min):
    dets = _run_ppm(None, "empty", ppm, v_min=v_min)
    assert dets and not any(d.detected for d in dets)


def test_old_wide3_tones_fold_reproduced():
    """Control: the same scenarios with the old third tone fail (the tests above do see F2)."""
    blind = _run_ppm(OLD_WIDE3, "approach", 40.0)
    assert sum(d.reason == "slow_clutter" for d in blind) >= 0.9 * len(blind)
    false = _run_ppm(OLD_WIDE3, "empty", 30.0, v_min=0.5)
    assert sum(d.detected for d in false) >= 0.9 * len(false)


# ---- B3: notch -------------------------------------------------------------------

# Envelope line of ~35 dB SNR, ~10 dB above the -60 dBc echo. Limit of the ±3.9 Hz notch:
# Hann sidelobes (-31 dB at 4.7 Hz) let a line beyond ~40 dB leak above the 13 dB threshold.
LINE_M = 0.003


def test_mains_line_captures_peak_without_notch():
    frames = _run("wide", line_m=LINE_M)
    det = [d for d, _, _ in frames if d.detected]
    assert len(det) >= 0.9 * len(frames)
    at_50 = np.mean([abs(abs(d.doppler_hz) - 50.0) <= 1.5 for d in det])
    assert at_50 >= 0.9, at_50


def test_notch_recovers_target_end_to_end():
    frames = _run("wide", notch=(50.0, 100.0), line_m=LINE_M)
    det = [f for f in frames if f[0].detected]
    assert len(det) >= 0.9 * len(frames)
    assert np.median([abs(d.doppler_hz - fd) for d, _, fd in det]) <= 2.0
    rerr = _range_err(frames)
    assert len(rerr) >= 0.8 * len(det)
    assert np.median(np.abs(rerr)) <= 2.0


def test_notch_does_not_hurt_clean_target():
    """--notch on a clean approach (29 Hz, away from 50/100 Hz) changes nothing important."""
    plain = _run("wide")
    notched = _run("wide", notch=(50.0, 100.0))
    assert sum(d.detected for d, _, _ in notched) >= sum(d.detected for d, _, _ in plain) - 1
    assert np.median(np.abs(_range_err(notched))) <= np.median(np.abs(_range_err(plain))) + 0.2


def test_notch_line_alone_no_detection_end_to_end():
    cfg = RadarConfig.from_profile("wide", notch_hz=(50.0, 100.0))
    params, _, _ = scenario("empty")
    sim = IQSimulator(cfg, params, [])
    dets: list[Detection] = []
    run_pipeline(cfg, _Source(sim, 5.0, 50.0, LINE_M), [dets.append], t0=T_UNIX)
    assert dets and not any(d.detected for d in dets)
    # control: the same line is detected when the notch is off
    sim = IQSimulator(cfg, params, [])
    dets = []
    run_pipeline(cfg.replace(notch_hz=()), _Source(sim, 5.0, 50.0, LINE_M), [dets.append], t0=T_UNIX)
    assert sum(d.detected for d in dets) >= 0.9 * len(dets)
