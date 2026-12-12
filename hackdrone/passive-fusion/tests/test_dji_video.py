"""DJI video-link signature (pf.detect.signature) and its use by the detector.

Real case behind it (RSA recording 2026-12-12 10:31, 5.8 GHz): a 54 MHz flat OFDM plateau
(5739-5792.5 MHz, +-1.5 dB, walls ~30 dB, regrowth shoulders 30 dB down) was reported 85-135 MHz
wide and only as an "other emitter": the band lock had been taken on a bursty 2.4 GHz emitter.
"""

from __future__ import annotations

import json

import numpy as np
from test_detector import NOISE_DBM, FrameGen, make_grid  # tests/ is on sys.path (rootdir conftest)
from test_detector import Emitter as Src

from pf.cli import detect
from pf.detect.detector import Detection, Detector, DetectorConfig, Emitter
from pf.detect.signature import DJI_VIDEO, dji_mode_hz, find_plateaus
from pf.spectrum.base import SpectrumFrame

T0_ON = 21.0  # after the 20 s reference
BIN = 200e3


def _video_54(t_on: float = T0_ON) -> list[Src]:
    """54 MHz plateau 40 dB above the noise, with 10 MHz regrowth shoulders 12 dB above it (hot)."""
    fc = 5.7655e9
    return [
        Src(f_center_hz=fc, bw_hz=54e6, bin_dbm=NOISE_DBM + 40.0, t_on=t_on),
        Src(f_center_hz=fc - 32e6, bw_hz=10e6, bin_dbm=NOISE_DBM + 12.0, t_on=t_on),
        Src(f_center_hz=fc + 32e6, bw_hz=10e6, bin_dbm=NOISE_DBM + 12.0, t_on=t_on),
    ]


# ------------------------------------------------------------------ plateau finder (pure)


def _line(n: int = 600, noise: float = -100.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rng = np.random.default_rng(0)
    level = noise + rng.normal(0.0, 1.0, n)
    return level, np.full(n, noise + 2.0), np.zeros(n, dtype=int)


def test_dji_modes():
    assert dji_mode_hz(9.4e6) == 10e6 and dji_mode_hz(18e6) == 20e6
    assert dji_mode_hz(36.6e6) == 40e6 and dji_mode_hz(53.8e6) == 60e6
    assert dji_mode_hz(5e6) is None and dji_mode_hz(28e6) is None and dji_mode_hz(80e6) is None


def test_flat_plateau_is_dji_and_shoulders_are_not():
    level, ref, seg = _line()
    level[100:370] = -55.0 + np.random.default_rng(1).normal(0.0, 1.5, 270)  # 54 MHz
    level[50:100] = level[370:420] = -88.0  # regrowth shoulders
    found = find_plateaus(level, ref, seg, 50, 419, BIN)
    video = [p for p in found if p.signature == DJI_VIDEO]
    assert len(video) == 1
    (p,) = video
    assert (p.lo, p.hi) == (100, 369) and p.mode_hz == 60e6 and p.wall_db > 25
    assert all(q.signature is None for q in found if q is not p)  # shoulders: wall below them


def test_rounded_hump_is_not_dji():
    level, ref, seg = _line()
    x = np.arange(600)
    level = np.maximum(level, -55.0 - 0.02 * (x - 300.0) ** 2)  # parabola in dB, ~40 MHz at -40
    found = find_plateaus(level, ref, seg, 200, 400, BIN)
    assert found and all(p.signature is None for p in found)


def test_plateau_cut_by_a_band_edge_is_not_dji():
    level, ref, seg = _line()
    seg[300:] = 1  # band jump at bin 300
    level[300:390] = -55.0  # 18 MHz, but starting right at the edge: no wall measured below it
    found = find_plateaus(level, ref, seg, 300, 400, BIN)
    assert found and all(p.signature is None for p in found)


def test_halves_at_different_levels_are_one_plateau():
    """A wide plateau swept in two RSA segments at different times: halves 5 dB apart."""
    level, ref, seg = _line()
    level[100:235] = -55.0
    level[235:370] = -60.0
    found = [p for p in find_plateaus(level, ref, seg, 90, 380, BIN) if p.signature == DJI_VIDEO]
    assert len(found) == 1 and (found[0].lo, found[0].hi) == (100, 369)


# ------------------------------------------------------------------ detector


def test_video_reported_at_plateau_width_without_its_shoulders():
    det = Detector(DetectorConfig(baseline_s=20.0))
    dets = FrameGen(seed=11, emitters=_video_54()).run(det, T0_ON + 6.0)
    late = [d for d in dets if d.t - dets[0].t > T0_ON + 2.0]
    assert late and all(d.detected and d.signature == DJI_VIDEO for d in late), late[-1]
    for d in late:
        assert abs(d.bw_hz - 54e6) <= 1e6 and abs(d.f_center_hz - 5.7655e9) < 0.5e6, d
    # The shoulders are part of the video, not other emitters.
    assert [e for e in det.last_emitters if 5.72e9 < e.f_center_hz < 5.81e9] == [
        e for e in det.last_emitters if e.primary
    ]
    assert det.last_emitters[0].signature == DJI_VIDEO


def test_without_signature_the_shoulders_inflate_the_width():
    det = Detector(DetectorConfig(baseline_s=20.0, dji_video=False))
    dets = FrameGen(seed=11, emitters=_video_54()).run(det, T0_ON + 6.0)
    assert dets[-1].detected and dets[-1].signature is None and dets[-1].bw_hz > 60e6


def _takeover(**cfg) -> tuple[Detector, list[Detection]]:
    # Bursty 2.4 GHz emitter first (locked), then a 20 MHz DJI video at 5.8 GHz.
    ctrl = Src(f_center_hz=2.450e9, bw_hz=20e6, bin_dbm=NOISE_DBM + 25.0, t_on=T0_ON, duty=0.5)
    video = Src(f_center_hz=5.820e9, bw_hz=18e6, bin_dbm=NOISE_DBM + 30.0, t_on=T0_ON + 8.0)
    det = Detector(DetectorConfig(baseline_s=20.0, **cfg))
    gen = FrameGen(seed=12, emitters=[ctrl, video])
    first = gen.run(det, T0_ON + 7.0)
    assert first[-1].detected and abs(first[-1].f_center_hz - 2.45e9) < 1e6 and first[-1].kind == "bursty"
    assert det.locked_band_hz is not None and det.locked_band_hz[1] < 3e9
    return det, gen.run(det, T0_ON + 16.0)


def test_video_takes_over_a_lock_held_by_a_bursty_emitter():
    det, dets = _takeover()
    late = dets[-6:]
    assert all(d.signature == DJI_VIDEO and abs(d.f_center_hz - 5.82e9) < 0.5e6 for d in late), late
    assert det.locked_band_hz is not None and det.locked_band_hz[0] > 5.8e9
    assert det.last_emitters[0].primary and det.last_emitters[0].signature == DJI_VIDEO


def test_without_signature_the_lock_stays_on_the_first_emitter():
    _det, dets = _takeover(dji_video=False)
    assert abs(dets[-1].f_center_hz - 2.45e9) < 1e6  # the behaviour seen on the recording


def test_bursty_flat_emitter_is_not_dji():
    """Wi-Fi-like: flat 18 MHz, on one frame out of two."""
    wifi = Src(f_center_hz=5.820e9, bw_hz=18e6, bin_dbm=NOISE_DBM + 30.0, t_on=T0_ON, duty=0.5)
    det = Detector(DetectorConfig(baseline_s=20.0))
    dets = FrameGen(seed=13, emitters=[wifi]).run(det, T0_ON + 6.0)
    assert dets[-1].detected and dets[-1].kind == "bursty"
    assert all(d.signature is None for d in dets)
    assert all(e.signature is None for e in det.last_emitters)


def test_continuous_flat_emitter_of_non_dji_width_is_not_dji():
    other = Src(f_center_hz=5.820e9, bw_hz=28e6, bin_dbm=NOISE_DBM + 30.0, t_on=T0_ON)
    det = Detector(DetectorConfig(baseline_s=20.0))
    dets = FrameGen(seed=14, emitters=[other]).run(det, T0_ON + 6.0)
    assert dets[-1].detected and dets[-1].kind == "continuous"
    assert all(d.signature is None for d in dets)


def test_no_signature_on_noise_and_wifi_only():
    det = Detector(DetectorConfig(baseline_s=20.0))
    dets = FrameGen(seed=15).run(det, 40.0)
    assert all(d.signature is None for d in dets)


# ------------------------------------------------------------------ telemetry and dashboard


def test_telemetry_carries_the_signature():
    args = detect.build_parser().parse_args(["--source", "sim", "--baseline", "2", "--no-realtime"])
    pipe = detect.Pipeline(args, lambda _m: None, None, lambda _s: None, lambda: 0.0)
    f = make_grid()[:8]
    frame = SpectrumFrame(
        t=1.0, freqs_hz=f, power_dbm=np.full(8, -80.0), bin_hz=BIN, rbw_hz=BIN, calibrated=True
    )
    assert pipe._telemetry(1.0, frame, None)["signature"] is None
    pipe.detector.last_emitters = (
        Emitter(5.82e9, 18e6, -50.0, "continuous", 30.0, 3.0, 6, False, True, DJI_VIDEO),
    )
    det = Detection(1.0, True, 5.82e9, 18e6, -50.0, "continuous", 30.0, DJI_VIDEO)
    tel = json.loads(json.dumps(pipe._telemetry(1.0, frame, det), allow_nan=False))
    assert tel["signature"] == DJI_VIDEO and tel["emitters"][0]["signature"] == DJI_VIDEO


# Dashboard side (Vidéo DJI badge): tests/test_dashboard.py
