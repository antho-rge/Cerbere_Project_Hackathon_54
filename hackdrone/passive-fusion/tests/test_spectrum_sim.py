import time
from itertools import islice

import numpy as np
import pytest

from pf.config import BANDS_HZ
from pf.model import DEFAULT_MODELS
from pf.scenario import SCENARIOS
from pf.spectrum.sim import SimSource, default_true_model


def take(src, n):
    return list(islice(src.frames(), n))


def test_grid_constant_increasing_in_bands_200khz():
    frames = take(SimSource(SCENARIOS["demo"], t0=0.0), 5)
    f = frames[0].freqs_hz
    assert f.dtype == np.float64 and frames[0].power_dbm.dtype == np.float32
    assert f.size == 1200
    assert np.all(np.diff(f) > 0)
    for fr in frames[1:]:
        assert np.array_equal(fr.freqs_hz, f)
        assert fr.power_dbm.shape == f.shape
    in_band = np.zeros(f.size, bool)
    for lo, hi in BANDS_HZ:
        in_band |= (f > lo) & (f < hi)
    assert in_band.all()
    d = np.diff(f)
    within = d[d < 1e6]
    assert np.allclose(within, 200e3)
    fr = frames[0]
    assert fr.bin_hz == 200e3 and fr.rbw_hz == fr.bin_hz and fr.calibrated and not fr.overrange


def test_same_seed_same_frames_and_different_seed_differs():
    a = take(SimSource(SCENARIOS["demo"], seed=3, t0=100.0), 20)
    b = take(SimSource(SCENARIOS["demo"], seed=3, t0=100.0), 20)
    c = take(SimSource(SCENARIOS["demo"], seed=4, t0=100.0), 20)
    for x, y in zip(a, b, strict=True):
        assert x.t == y.t
        assert np.array_equal(x.power_dbm, y.power_dbm)
    assert not all(np.array_equal(x.power_dbm, z.power_dbm) for x, z in zip(a, c, strict=True))
    # frames() restarts deterministically on the same instance too
    src = SimSource(SCENARIOS["demo"], seed=3, t0=100.0)
    assert np.array_equal(take(src, 3)[2].power_dbm, take(src, 3)[2].power_dbm)


def test_virtual_time_fast_and_timestamps():
    src = SimSource(SCENARIOS["demo"], t0=1000.0, sweep_rate_hz=8.0)
    start = time.perf_counter()
    frames = take(src, 100)
    assert time.perf_counter() - start < 1.0
    assert [f.t for f in frames[:3]] == [1000.0, 1000.125, 1000.25]
    assert frames[-1].t == pytest.approx(1000.0 + 99 / 8)


def test_default_t0_is_now():
    before = time.time()
    fr = next(SimSource(SCENARIOS["hover"]).frames())
    assert before - 1 <= fr.t <= time.time() + 1


def test_scenario_end_stops_iteration_and_loop_continues():
    frames = list(SimSource(SCENARIOS["hover"], t0=0.0, sweep_rate_hz=2.0).frames())
    assert len(frames) == 121  # t = 0 .. 60 s inclusive
    looped = take(SimSource(SCENARIOS["hover"], t0=0.0, sweep_rate_hz=2.0, loop=True), 300)
    assert len(looped) == 300
    assert np.all(np.diff([f.t for f in looped]) > 0)


def test_close_stops_iteration():
    src = SimSource(SCENARIOS["demo"], t0=0.0, loop=True)
    it = src.frames()
    next(it)
    src.close()
    assert list(it) == []


def test_realtime_paces_frames():
    src = SimSource(SCENARIOS["hover"], t0=0.0, sweep_rate_hz=20.0, realtime=True)
    start = time.monotonic()
    take(src, 5)
    assert time.monotonic() - start >= 4 / 20 - 0.01


def test_default_true_model_is_p0_minus_4():
    m = default_true_model(SCENARIOS["hover"])
    assert m.p0_dbm == DEFAULT_MODELS["5g8"].p0_dbm - 4.0
    assert SimSource(SCENARIOS["hover"]).true_model == m


def _band_mean_lin(frames, mask):
    lin = np.mean([10.0 ** (f.power_dbm.astype(np.float64) / 10.0) for f in frames], axis=0)
    return lin[mask]


def test_hover_integrated_power_matches_true_model():
    sc = SCENARIOS["hover"]
    src = SimSource(sc, t0=0.0, shadow_sigma_db=0.0, wifi=False, sweep_rate_hz=8.0)
    frames = take(src, 40)  # 5 s
    mask = np.abs(frames[0].freqs_hz - sc.f_center_hz) < sc.bw_hz / 2
    assert mask.sum() == 50
    fr = frames[0]
    p_dbm = 10 * np.log10(np.sum(_band_mean_lin(frames, mask)) * fr.bin_hz / fr.rbw_hz)
    assert p_dbm == pytest.approx(src.true_model.power_at(15.0), abs=1.0)
    # drone power lands only in its band: outside, the floor stays at the noise level
    out = np.mean([10 ** (f.power_dbm[~mask] / 10) for f in frames])
    assert 10 * np.log10(out) == pytest.approx(-105.0, abs=0.5)


def test_none_has_no_excess_in_drone_band():
    sc = SCENARIOS["none"]
    frames = take(SimSource(sc, t0=0.0, wifi=False), 40)
    mask = np.abs(frames[0].freqs_hz - sc.f_center_hz) < sc.bw_hz / 2
    per_bin = 10 * np.log10(np.mean(_band_mean_lin(frames, mask)))
    assert per_bin == pytest.approx(-105.0, abs=0.5)


def test_drone_absent_before_t_on_and_duty_cycle():
    sc = SCENARIOS["demo"]  # t_on = 10 s
    frames = take(SimSource(sc, t0=0.0, wifi=False), 40)
    mask = np.abs(frames[0].freqs_hz - sc.f_center_hz) < sc.bw_hz / 2
    assert 10 * np.log10(np.mean(_band_mean_lin(frames, mask))) == pytest.approx(-105.0, abs=0.5)

    hover = SCENARIOS["hover"]
    frames = take(SimSource(hover, t0=0.0, wifi=False, shadow_sigma_db=0.0, drone_duty=0.5), 400)
    band = np.array([np.mean(10 ** (f.power_dbm[mask] / 10)) for f in frames])
    on = band > 10 ** (-90 / 10)
    assert 0.4 < on.mean() < 0.6


def test_wifi_bursts_and_level():
    frames = take(SimSource(SCENARIOS["none"], t0=0.0, wifi=True), 400)
    f = frames[0].freqs_hz
    mask = np.abs(f - 2.437e9) < 10e6
    band = np.array([np.mean(10 ** (fr.power_dbm[mask] / 10)) for fr in frames])
    on = band > 10 ** (-90 / 10)
    assert 0.2 < on.mean() < 0.4
    assert 10 * np.log10(np.mean(band[on])) == pytest.approx(-80.0, abs=0.5)
    quiet = np.abs(f - 5.85e9) < 10e6
    assert max(np.mean(10 ** (fr.power_dbm[quiet] / 10)) for fr in frames) < 10 ** (-100 / 10)


def test_shadowing_is_slow_with_expected_spread():
    sc = SCENARIOS["hover"]
    src = SimSource(sc, t0=0.0, wifi=False, shadow_sigma_db=3.0, sweep_rate_hz=8.0, seed=1, loop=True)
    mask = np.abs(src.freqs_hz - sc.f_center_hz) < sc.bw_hz / 2
    p = np.array([10 * np.log10(np.sum(10 ** (fr.power_dbm[mask] / 10))) for fr in take(src, 8 * 600)])
    dev = p - src.true_model.power_at(15.0)
    assert 2.0 < np.std(dev) < 4.0
    # strongly correlated over one frame (tau = 3 s >> 1/8 s), roughly decorrelated after 30 s
    smooth = np.convolve(dev, np.ones(8) / 8, mode="valid")
    c1 = np.corrcoef(smooth[:-8], smooth[8:])[0, 1]
    assert c1 > 0.5


# ------------------------------------------------------------------ review fixes (R2, #22)


def test_zero_range_scenario_does_not_crash():
    from pf.scenario import Scenario

    sc = Scenario("zero", waypoints=((0.0, 0.0), (1.0, 0.0)), t_on_s=0.0, t_off_s=1.0)
    frames = take(SimSource(sc, t0=0.0, wifi=False), 4)
    assert len(frames) == 4
    assert all(np.all(np.isfinite(f.power_dbm)) for f in frames)


def test_make_grid_without_bands_raises_clear_error():
    from pf.spectrum.sim import make_grid

    with pytest.raises(ValueError, match="bande"):
        make_grid(200e3, ())
    with pytest.raises(ValueError, match="bande"):
        make_grid(200e3, ((2.4e9, 2.4e9 + 100e3),))  # narrower than one bin
