"""Tests for radar.doppler (lot L5, SPEC §5.5, §5.6, §8 L5).

Frames are built directly in numpy at the slow rate (1 kHz), with the same model as
the simulator (SPEC §6.7): per tone,
    z_k[n] = e^{jφ[n]} · (A·e^{−j2π f_k L/c} + B_k·e^{−j2π f_k 2R(t)/c}) + noise
so that the echo phase relative to the direct path is ψ_k − arg A_k = −2π f_k (2R − L)/c.
R(t) = R + v·t with t = 0 at the frame centre. φ = CFO + random walk.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from radar.config import C, RadarConfig
from radar.doppler import DopplerProcessor

A = 0.25
ECHO_DBC = -40.0


def noise_sigma(cfg: RadarConfig, b_amp: float, snr_db: float) -> float:
    """Per-component noise std giving an envelope-spectrum peak SNR of snr_db.

    Envelope modulation index B/A, Hann window: peak |X|^2 = (B/A)^2 (N/4)^2 / ... ;
    SNR = B^2 N / (6 σ^2).
    """
    return b_amp * math.sqrt(cfg.frame_len / (6.0 * 10.0 ** (snr_db / 10.0)))


def make_frame(
    cfg: RadarConfig,
    *,
    r_m: float = 25.0,
    v_mps: float = -5.0,
    echo_dbc: float | tuple[float, ...] = ECHO_DBC,
    snr_db: float | tuple[float, ...] | None = 25.0,
    phase_rw: float = 0.01,
    cfo_hz: float = 3.0,
    seed: int = 0,
    baseline_m: float | None = None,
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    k = cfg.n_tones
    n = cfg.frame_len
    fs = cfg.slow_rate
    L = cfg.baseline_m if baseline_m is None else baseline_m
    t = (np.arange(n) - (n - 1) / 2.0) / fs
    r_t = r_m + v_mps * t
    phi = 2 * np.pi * cfo_hz * np.arange(n) / fs + rng.uniform(0, 2 * np.pi)
    if phase_rw > 0:
        phi = phi + np.cumsum(rng.normal(0.0, phase_rw, n))
    echo_dbc = echo_dbc if isinstance(echo_dbc, tuple) else (echo_dbc,) * k
    snrs = snr_db if isinstance(snr_db, tuple) else (snr_db,) * k
    z = np.empty((k, n), dtype=np.complex128)
    for i, f in enumerate(cfg.tones_hz):
        b_amp = A * 10.0 ** (echo_dbc[i] / 20.0)
        direct = A * np.exp(-2j * np.pi * f * L / C)
        echo = b_amp * np.exp(-2j * np.pi * f * 2.0 * r_t / C)
        zk = np.exp(1j * phi) * (direct + echo)
        if snrs[i] is not None:
            sigma = noise_sigma(cfg, b_amp, snrs[i])
            zk = zk + sigma * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
        z[i] = zk
    return z.astype(np.complex64)


def expected_doppler(cfg: RadarConfig, v_mps: float) -> float:
    return -2.0 * v_mps / cfg.wavelength_m


def run_frames(cfg, n_frames=9, **kw):
    dets = []
    for s in range(n_frames):
        proc = DopplerProcessor(cfg)
        dets.append(proc.process_frame(make_frame(cfg, seed=s, **kw), t=100.0))
    return dets


def assert_finite(det):
    for name in ("t", "doppler_hz", "v_radial_mps", "snr_db"):
        assert math.isfinite(getattr(det, name)), name
    for name in ("range_m", "range_sigma_m"):
        v = getattr(det, name)
        assert v is None or math.isfinite(v), name
    assert all(math.isfinite(v) for v in det.tone_snr_db)


# ---------------------------------------------------------------------------- calibration


def test_generator_snr_calibration():
    """The test generator's SNR model matches what the processor measures."""
    cfg = RadarConfig.from_profile("wide")
    snrs = [d.snr_db for d in run_frames(cfg, n_frames=15, snr_db=25.0, phase_rw=0.0)]
    assert 25.0 - 2.5 <= float(np.median(snrs)) <= 25.0 + 2.5


# ---------------------------------------------------------------------------- §8 L5 cases


def test_approach_wide():
    cfg = RadarConfig.from_profile("wide")
    proc = DopplerProcessor(cfg)
    # single frame, fixed seed: σ_R ≈ 1.35 m per frame at 25 dB, see the statistics test below
    det = proc.process_frame(make_frame(cfg, r_m=25.0, v_mps=-5.0, seed=1), t=1765500000.15)
    assert det.detected and det.reason == ""
    assert det.t == 1765500000.15
    assert det.doppler_hz == pytest.approx(29.0, abs=2.0)
    assert det.v_radial_mps == pytest.approx(-5.0, abs=0.4)
    assert det.range_m == pytest.approx(25.0, abs=2.0)
    assert det.range_sigma_m is not None and det.range_sigma_m >= 0.5
    assert det.sign_source == "mt"
    assert len(det.tone_snr_db) == 2
    assert_finite(det)


def test_approach_wide_statistics():
    cfg = RadarConfig.from_profile("wide")
    dets = run_frames(cfg, n_frames=15, r_m=25.0, v_mps=-5.0)
    assert all(d.detected for d in dets)
    assert all(d.sign_source == "mt" for d in dets)
    assert all(d.doppler_hz == pytest.approx(29.0, abs=2.0) for d in dets)
    assert float(np.median([d.range_m for d in dets])) == pytest.approx(25.0, abs=1.5)
    # most single frames within ±2 m (σ_R ≈ 1.35 m at 25 dB, i.e. ~85 % of frames)
    assert sum(abs(d.range_m - 25.0) <= 2.0 for d in dets) >= 9


def test_recede_wide():
    cfg = RadarConfig.from_profile("wide")
    dets = run_frames(cfg, n_frames=9, r_m=20.0, v_mps=6.0)
    for d in dets:
        assert d.detected
        assert d.doppler_hz == pytest.approx(-34.8, abs=2.0)
        assert d.v_radial_mps == pytest.approx(6.0, abs=0.4)
        assert d.sign_source == "mt"
    assert float(np.median([d.range_m for d in dets])) == pytest.approx(20.0, abs=2.0)
    proc = DopplerProcessor(cfg)
    det = proc.process_frame(make_frame(cfg, r_m=20.0, v_mps=6.0, seed=42), t=0.0)
    assert det.range_m == pytest.approx(20.0, abs=2.0)


def test_legal_range():
    cfg = RadarConfig.from_profile("legal")
    dets = run_frames(cfg, n_frames=15, r_m=25.0, v_mps=-5.0)
    assert all(d.detected for d in dets)
    ranges = [d.range_m for d in dets if d.range_m is not None]
    assert len(ranges) >= 12
    # σ_R ≈ 5.6 m per frame at 25 dB in `legal` (SPEC §3.3): check the median
    assert float(np.median(ranges)) == pytest.approx(25.0, abs=6.0)
    assert all(d.doppler_hz > 0 for d in dets)


def test_low_snr_not_detected():
    cfg = RadarConfig.from_profile("wide")
    dets = run_frames(cfg, n_frames=15, snr_db=8.0)
    for d in dets:
        assert not d.detected
        assert d.reason == "below_threshold"
        assert d.range_m is None and d.range_sigma_m is None
        assert d.doppler_hz == 0.0 and d.v_radial_mps == 0.0
        assert d.sign_source == "none"
        assert_finite(d)
    assert 4.0 < float(np.median([d.snr_db for d in dets])) < 12.0


def test_one_weak_tone_no_range():
    cfg = RadarConfig.from_profile("wide")
    dets = run_frames(cfg, n_frames=9, snr_db=(20.0, -5.0))
    for d in dets:
        assert d.detected
        assert 13.0 <= d.snr_db < 22.0
        assert d.range_m is None and d.range_sigma_m is None
        assert d.tone_snr_db[1] < 10.0
        assert d.sign_source != "mt"
        assert d.doppler_hz == pytest.approx(29.0, abs=2.0) or d.doppler_hz == pytest.approx(-29.0, abs=2.0)


def test_noise_only_no_detection():
    cfg = RadarConfig.from_profile("wide")
    proc = DopplerProcessor(cfg)
    rng = np.random.default_rng(123)
    n = cfg.frame_len
    sigma = 0.01
    n_det = 0
    max_snr = -1e9
    for i in range(2000):
        phi = np.cumsum(rng.normal(0.0, 0.01, n)) + rng.uniform(0, 2 * np.pi)
        noise = sigma * (rng.standard_normal((2, n)) + 1j * rng.standard_normal((2, n)))
        z = A * np.exp(1j * phi)[None, :] + noise
        det = proc.process_frame(z, t=i * 0.128)
        n_det += det.detected
        max_snr = max(max_snr, det.snr_db)
        assert det.range_m is None
    assert n_det == 0
    assert max_snr < cfg.detect_snr_db


def test_noise_only_cw():
    cfg = RadarConfig.from_profile("cw")
    proc = DopplerProcessor(cfg)
    rng = np.random.default_rng(7)
    n = cfg.frame_len
    for i in range(300):
        z = A + 0.01 * (rng.standard_normal((1, n)) + 1j * rng.standard_normal((1, n)))
        assert not proc.process_frame(z, t=float(i)).detected


@pytest.mark.parametrize("line_snr_db", [35.0, 50.0])
def test_slow_clutter(line_snr_db):
    """1.4 m/s target at −30 dBc. At 35 dB (drone-level noise of the other cases) and
    at 50 dB, where the spill-over into the search band exceeds the threshold."""
    cfg = RadarConfig.from_profile("wide")
    for seed in range(5):
        proc = DopplerProcessor(cfg)
        z = make_frame(cfg, r_m=10.0, v_mps=-1.4, echo_dbc=-30.0, snr_db=line_snr_db, seed=seed)
        det = proc.process_frame(z, t=0.0)
        assert not det.detected
        assert det.reason == "slow_clutter"
        assert det.doppler_hz == 0.0 and det.range_m is None and det.sign_source == "none"
        if line_snr_db >= 50.0:
            # this is what the rule prevents: the in-band peak alone would be detected
            assert det.snr_db >= cfg.detect_snr_db


def test_walker_band_edge_still_detected_above_vmin():
    """A strong target just above v_min is not mistaken for slow clutter."""
    cfg = RadarConfig.from_profile("wide")
    det = DopplerProcessor(cfg).process_frame(make_frame(cfg, v_mps=-3.0, echo_dbc=-30.0, snr_db=30.0), t=0.0)
    assert det.detected
    assert det.doppler_hz == pytest.approx(expected_doppler(cfg, -3.0), abs=2.0)


def test_cw_sign_iq_without_phase_noise():
    cfg = RadarConfig.from_profile("cw")
    for v, sign in ((-5.0, 1), (6.0, -1)):
        proc = DopplerProcessor(cfg)
        det = proc.process_frame(make_frame(cfg, v_mps=v, phase_rw=0.0, snr_db=25.0), t=0.0)
        assert det.detected
        assert det.sign_source == "iq"
        assert det.range_m is None and det.range_sigma_m is None
        assert np.sign(det.doppler_hz) == sign
        assert det.doppler_hz == pytest.approx(expected_doppler(cfg, v), abs=2.0)
        assert det.v_radial_mps == pytest.approx(v, abs=0.4)


def test_cw_strong_phase_noise_no_exception():
    cfg = RadarConfig.from_profile("cw")
    proc = DopplerProcessor(cfg)
    for i in range(20):
        det = proc.process_frame(make_frame(cfg, phase_rw=0.05, seed=i), t=i * 0.128)
        assert_finite(det)
        assert det.detected
        assert det.sign_source in {"iq", "prev", "default"}
        assert det.range_m is None


def test_range_offset():
    base = RadarConfig.from_profile("wide")
    shifted = base.replace(range_offset_m=3.0)
    z = make_frame(base, r_m=25.0, v_mps=-5.0, seed=3)
    d0 = DopplerProcessor(base).process_frame(z, t=0.0)
    d1 = DopplerProcessor(shifted).process_frame(z, t=0.0)
    assert d0.range_m is not None and d1.range_m is not None
    assert d1.range_m - d0.range_m == pytest.approx(3.0, abs=1e-9)
    assert d1.range_sigma_m == d0.range_sigma_m


def test_baseline_compensation():
    """range_m = R_est + baseline/2: the direct path length L is accounted for."""
    cfg = RadarConfig.from_profile("wide").replace(baseline_m=4.0)
    dets = run_frames(cfg, n_frames=9, r_m=25.0, v_mps=-5.0, snr_db=35.0)
    assert float(np.median([d.range_m for d in dets])) == pytest.approx(25.0, abs=0.5)


def test_max_range_gate():
    cfg = RadarConfig.from_profile("wide").replace(max_range_m=20.0)
    det = DopplerProcessor(cfg).process_frame(make_frame(cfg, r_m=25.0, phase_rw=0.0, snr_db=35.0), t=0.0)
    assert det.detected
    assert det.range_m is None and det.range_sigma_m is None
    assert det.sign_source != "mt"


# ---------------------------------------------------------------------------- gating


def test_unlocked():
    cfg = RadarConfig.from_profile("wide")
    det = DopplerProcessor(cfg).process_frame(
        make_frame(cfg), t=1.0, locked=False, direct_dbfs=(-12.0, -12.5), freq_offset_hz=(7300.0, 7320.0)
    )
    assert not det.detected
    assert det.reason == "unlocked"
    assert det.snr_db > 20.0  # still computed
    assert det.doppler_hz == 0.0 and det.range_m is None and det.sign_source == "none"
    assert det.direct_dbfs == (-12.0, -12.5)
    assert det.freq_offset_hz == (7300.0, 7320.0)


def test_clipping():
    cfg = RadarConfig.from_profile("wide")
    z = make_frame(cfg)
    proc = DopplerProcessor(cfg)
    det = proc.process_frame(z, t=1.0, clip_fraction=0.02)
    assert not det.detected and det.reason == "clipping"
    assert det.snr_db > 20.0
    assert proc.process_frame(z, t=1.1, clip_fraction=0.005).detected


def test_copies_debug_fields():
    cfg = RadarConfig.from_profile("wide")
    det = DopplerProcessor(cfg).process_frame(
        make_frame(cfg), t=2.0, direct_dbfs=(-12.0, -13.0), freq_offset_hz=(1.5, -2.5)
    )
    assert det.detected
    assert det.direct_dbfs == (-12.0, -13.0)
    assert det.freq_offset_hz == (1.5, -2.5)


# ---------------------------------------------------------------------------- sign fallback


def _pure_am_frame(cfg, f_hz, mod_db, snr_db, seed):
    """Amplitude-only modulation: symmetric complex spectrum, so the `iq` path is undecided."""
    rng = np.random.default_rng(seed)
    n = cfg.frame_len
    t = np.arange(n) / cfg.slow_rate
    z = np.empty((cfg.n_tones, n), dtype=np.complex128)
    for i in range(cfg.n_tones):
        m = 10 ** (mod_db[i] / 20.0)
        sigma = noise_sigma(cfg, A * m, snr_db[i])
        z[i] = A * (1 + m * np.cos(2 * np.pi * f_hz * t)) + sigma * (
            rng.standard_normal(n) + 1j * rng.standard_normal(n)
        )
    return z


def test_prev_then_default():
    cfg = RadarConfig.from_profile("wide")
    proc = DopplerProcessor(cfg)
    d0 = proc.process_frame(make_frame(cfg, r_m=20.0, v_mps=6.0, seed=1), t=10.0)
    assert d0.detected and d0.sign_source == "mt" and d0.doppler_hz < 0

    am = _pure_am_frame(cfg, 30.0, (-40.0, -40.0), (25.0, 3.0), seed=2)
    d1 = proc.process_frame(am, t=10.5)
    assert d1.detected and d1.range_m is None
    assert d1.sign_source == "prev"
    assert d1.doppler_hz == pytest.approx(-30.0, abs=2.0)

    d2 = proc.process_frame(am, t=11.6)  # > 1 s after the last signed detection
    assert d2.detected and d2.sign_source == "default"
    assert d2.doppler_hz == pytest.approx(30.0, abs=2.0)

    proc.reset()
    d3 = proc.process_frame(am, t=10.6)
    assert d3.sign_source == "default"


# ---------------------------------------------------------------------------- robustness


def test_zero_and_nan_frames_are_finite():
    cfg = RadarConfig.from_profile("wide")
    proc = DopplerProcessor(cfg)
    for z in (
        np.zeros((2, cfg.frame_len), np.complex64),
        np.full((2, cfg.frame_len), 0.25, np.complex64),
        np.full((2, cfg.frame_len), np.nan, np.complex64),
    ):
        det = proc.process_frame(z, t=0.0)
        assert not det.detected
        assert_finite(det)


def test_bad_shape_raises():
    cfg = RadarConfig.from_profile("wide")
    with pytest.raises(ValueError):
        DopplerProcessor(cfg).process_frame(np.zeros((2, 100), np.complex64), t=0.0)


def test_performance():
    import time

    cfg = RadarConfig.from_profile("wide")
    proc = DopplerProcessor(cfg)
    z = make_frame(cfg)
    t0 = time.perf_counter()
    for i in range(200):
        proc.process_frame(z, t=float(i))
    dt = (time.perf_counter() - t0) / 200
    assert dt < 0.01  # ≈ 8 frames/s needed on a Pi: plenty of margin on a PC


# ---------------------------------------------------------------------------- review fixes


def test_band_below_4hz_no_index_error():
    """#9: f_max < 4 Hz used to crash with IndexError (empty widened band)."""
    cfg = RadarConfig.from_profile("wide", v_min_mps=0.2, v_max_mps=0.6)
    cfg.validate()
    proc = DopplerProcessor(cfg)
    det = proc.process_frame(make_frame(cfg, v_mps=-0.4, snr_db=None), t=0.0)
    assert det.reason != "slow_clutter"
    assert math.isfinite(det.snr_db)


def test_slow_clutter_rule_inactive_when_fmin_below_4hz():
    """#9: with f_min ≤ 4 Hz the widened band [4 Hz, f_max] has nothing below f_min (documented)."""
    cfg = RadarConfig.from_profile("wide", v_min_mps=0.5)
    proc = DopplerProcessor(cfg)
    assert cfg.doppler_band_hz[0] < 4.0
    assert not proc.slow_clutter_active
    assert DopplerProcessor(RadarConfig.from_profile("wide")).slow_clutter_active


def test_negative_range_offset_never_publishes_negative_range():
    """#10: the 0 < R ≤ max_range gate applies to the published range (after baseline/2 + offset)."""
    base = RadarConfig.from_profile("wide")
    z = make_frame(base, r_m=5.0, v_mps=-5.0, phase_rw=0.0, snr_db=35.0, seed=1)
    d0 = DopplerProcessor(base).process_frame(z, t=0.0)
    assert d0.detected and d0.range_m is not None and d0.range_m > 0
    det = DopplerProcessor(base.replace(range_offset_m=-10.0)).process_frame(z, t=0.0)
    assert det.detected
    assert det.range_m is None and det.range_sigma_m is None
    assert det.sign_source != "mt"


def test_positive_range_offset_gated_by_max_range():
    """#10: a positive offset cannot push the published range beyond max_range_m."""
    cfg = RadarConfig.from_profile("wide").replace(max_range_m=27.0)
    z = make_frame(cfg, r_m=25.0, phase_rw=0.0, snr_db=35.0)
    assert DopplerProcessor(cfg).process_frame(z, t=0.0).range_m is not None
    det = DopplerProcessor(cfg.replace(range_offset_m=5.0)).process_frame(z, t=0.0)
    assert det.detected and det.range_m is None


# ---------------------------------------------------------------------------- bonus B3: notch


def _add_mains_line(cfg, z, f_hz=50.0, line_snr_db=40.0, ref_echo_dbc=ECHO_DBC, ref_snr_db=25.0):
    """Multiply every tone by (1 + m cos 2π f t): an envelope line of `line_snr_db` (same
    noise reference as a `ref_echo_dbc` echo at `ref_snr_db`)."""
    m = 10.0 ** (ref_echo_dbc / 20.0) * 10.0 ** ((line_snr_db - ref_snr_db) / 20.0)
    t = np.arange(cfg.frame_len) / cfg.slow_rate
    return (z * (1.0 + m * np.cos(2 * np.pi * f_hz * t + 0.3))).astype(np.complex64)


def test_notch_rejects_mains_line_and_keeps_target():
    base = RadarConfig.from_profile("wide")
    notched = base.replace(notch_hz=(50.0, 100.0))
    for seed in range(5):
        z = _add_mains_line(base, make_frame(base, r_m=25.0, v_mps=-5.0, seed=seed))
        plain = DopplerProcessor(base).process_frame(z, t=0.0)
        assert plain.detected and abs(plain.doppler_hz) == pytest.approx(50.0, abs=1.0)
        det = DopplerProcessor(notched).process_frame(z, t=0.0)
        assert det.detected
        assert det.doppler_hz == pytest.approx(29.0, abs=2.0)
        assert det.range_m == pytest.approx(25.0, abs=4.0)
        assert_finite(det)


def test_notch_line_alone_not_detected():
    cfg = RadarConfig.from_profile("wide", notch_hz=(50.0, 100.0))
    sigma = noise_sigma(cfg, A * 10.0 ** (ECHO_DBC / 20.0), 25.0)
    n = cfg.frame_len
    for seed in range(10):
        rng = np.random.default_rng(seed)
        phi = 2 * np.pi * 3.0 * np.arange(n) / cfg.slow_rate + np.cumsum(rng.normal(0, 0.01, n))
        z = np.empty((cfg.n_tones, n), dtype=np.complex128)
        for i in range(cfg.n_tones):
            z[i] = A * np.exp(1j * phi) + sigma * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
        z = _add_mains_line(cfg, z)
        # control: without the notch the line is detected
        assert DopplerProcessor(cfg.replace(notch_hz=())).process_frame(z, t=0.0).detected
        det = DopplerProcessor(cfg).process_frame(z, t=0.0)
        assert not det.detected and det.reason == "below_threshold", det


def test_notch_default_off_and_identical():
    cfg = RadarConfig.from_profile("wide")
    assert cfg.notch_hz == ()
    proc = DopplerProcessor(cfg)
    assert proc.notch_mask is None
    # a notch far outside the band changes nothing at all
    far = DopplerProcessor(cfg.replace(notch_hz=(900.0,)))
    z = make_frame(cfg, seed=4)
    assert far.process_frame(z, t=1.0) == proc.process_frame(z, t=1.0)


def test_notch_covering_whole_band_rejected():
    cfg = RadarConfig.from_profile("wide", v_min_mps=2.0, v_max_mps=2.5)
    f_mid = sum(cfg.doppler_band_hz) / 2.0
    with pytest.raises(ValueError, match="notch"):
        DopplerProcessor(cfg.replace(notch_hz=(f_mid,)))


# ---------------------------------------------------------------------------- bonus B4: 3 tones


def _pair_sigma(proc, det):
    s = [10.0 ** (v / 10.0) for v in det.tone_snr_db]
    return proc.range_scale * math.sqrt(0.5 / s[proc.i_lo] + 0.5 / s[proc.i_hi])


@pytest.mark.parametrize("v_mps,r_m", [(-5.0, 25.0), (5.0, 25.0), (-5.0, 60.0), (5.0, 8.0)])
def test_three_tones_statistics(v_mps, r_m):
    cfg = RadarConfig.from_profile("wide3")
    wide = RadarConfig.from_profile("wide")
    dets = run_frames(cfg, n_frames=40, r_m=r_m, v_mps=v_mps)
    ref = run_frames(wide, n_frames=40, r_m=r_m, v_mps=v_mps)
    assert all(d.detected and d.range_m is not None and d.sign_source == "mt" for d in dets)
    assert all(len(d.tone_snr_db) == 3 for d in dets)
    assert all(np.sign(d.doppler_hz) == np.sign(-v_mps) for d in dets)
    err = np.array([d.range_m - r_m for d in dets])
    assert abs(float(np.median(err))) <= 0.7
    assert float(np.sqrt(np.mean(err**2))) <= 2.0
    # the third tone tightens the published sigma (≈ −9 % at equal SNR for wide3)
    s3 = float(np.median([d.range_sigma_m for d in dets]))
    s2 = float(np.median([d.range_sigma_m for d in ref]))
    assert 0.8 * s2 <= s3 < 0.97 * s2


def test_three_tones_weak_middle_tone_ignored():
    cfg = RadarConfig.from_profile("wide3")
    proc = DopplerProcessor(cfg)
    z = make_frame(cfg, r_m=25.0, v_mps=-5.0, snr_db=(25.0, 3.0, 25.0), seed=2)
    det = proc.process_frame(z, t=0.0)
    assert det.detected and det.range_m == pytest.approx(25.0, abs=4.0)
    assert det.tone_snr_db[1] < cfg.range_min_snr_db
    assert det.range_sigma_m == pytest.approx(max(0.5, _pair_sigma(proc, det)), rel=1e-9)


def test_three_tones_inconsistent_middle_tone_ignored():
    """Middle tone whose echo phase says 'another range': its pairs disagree with
    (lo, hi) beyond 2σ, so it is left out and (lo, hi) alone gives the range."""
    cfg = RadarConfig.from_profile("wide3")
    z = make_frame(cfg, r_m=25.0, v_mps=-5.0, seed=3)
    # same frame (same seed: same phase noise and noise draws) with the middle tone's echo
    # phase rotated by π, i.e. ~83 m off for the (lo, mid) pair
    z_bad = z.copy()
    z_bad[1] = make_frame(cfg, r_m=25.0 + C / (4.0 * cfg.tones_hz[1]), v_mps=-5.0, seed=3)[1]
    proc = DopplerProcessor(cfg)
    det = proc.process_frame(z_bad, t=0.0)
    assert det.detected and det.range_m == pytest.approx(25.0, abs=4.0)
    assert det.range_sigma_m == pytest.approx(max(0.5, _pair_sigma(proc, det)), rel=1e-9)
    good = DopplerProcessor(cfg).process_frame(z, t=0.0)
    assert good.range_sigma_m < det.range_sigma_m
