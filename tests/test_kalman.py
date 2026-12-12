from __future__ import annotations

import math

import numpy as np
import pytest

from pf.fusion.kalman import RangeKalman


def _track_constant_velocity(seed: int, *, sigma_a: float = 0.1, dt: float = 0.5) -> tuple[RangeKalman, float]:
    rng = np.random.default_rng(seed)
    r0, v = 100.0, -3.0
    kf = RangeKalman(r0 + rng.normal(0.0, 2.0), 2.0, 0.0, sigma_a_mps2=sigma_a)
    t = 0.0
    for i in range(1, 21):
        t = i * dt
        kf.predict(t)
        assert kf.update_range(r0 + v * t + rng.normal(0.0, 2.0), 2.0)
    return kf, r0 + v * t


def test_constant_velocity_20_measurements() -> None:
    kf, true_r = _track_constant_velocity(0)
    assert abs(kf.r_m - true_r) < 1.5
    assert abs(kf.v_mps - (-3.0)) < 0.5


def test_constant_velocity_statistics_over_seeds() -> None:
    errs = []
    verrs = []
    for seed in range(50):
        kf, true_r = _track_constant_velocity(seed)
        errs.append(kf.r_m - true_r)
        verrs.append(kf.v_mps + 3.0)
    assert math.sqrt(np.mean(np.square(errs))) < 1.5
    assert math.sqrt(np.mean(np.square(verrs))) < 0.5


def test_outlier_rejected_and_state_untouched() -> None:
    kf, _ = _track_constant_velocity(1)
    kf.predict(kf.t + 0.5)
    before = (kf.r_m, kf.v_mps, kf.cov, kf.t)
    assert kf.update_range(kf.r_m + 100.0, 2.0) is False
    assert (kf.r_m, kf.v_mps, kf.cov, kf.t) == before


def test_velocity_gate() -> None:
    kf = RangeKalman(20.0, 2.0, 0.0, v0_mps=-3.0, sigma_v0_mps=0.3)
    before = (kf.r_m, kf.v_mps, kf.cov)
    assert kf.update_velocity(3.0, 0.5) is False  # wrong-sign radar velocity
    assert (kf.r_m, kf.v_mps, kf.cov) == before
    assert kf.update_velocity(-2.8, 0.5) is True
    assert -3.0 < kf.v_mps < -2.8


def test_peek_has_no_side_effect() -> None:
    kf = RangeKalman(50.0, 5.0, 10.0, v0_mps=-2.0)
    before = (kf.r_m, kf.v_mps, kf.cov, kf.t)
    r, v, sr, sv = kf.peek(13.0)
    assert (kf.r_m, kf.v_mps, kf.cov, kf.t) == before
    assert r == 44.0 and v == -2.0
    assert sr > 5.0 and sv > 5.0
    kf.predict(13.0)
    assert (kf.r_m, kf.v_mps, kf.sigma_r_m, kf.sigma_v_mps) == (r, v, sr, sv)


def test_predict_dt_clamped() -> None:
    kf = RangeKalman(50.0, 1.0, 10.0, v0_mps=1.0, sigma_a_mps2=0.0)
    kf.predict(5.0)  # backwards: no change
    assert kf.r_m == 50.0 and kf.t == 10.0
    kf.predict(100.0)  # dt clamped to 10 s
    assert kf.r_m == 60.0 and kf.t == 100.0


def test_process_noise_matrix() -> None:
    kf = RangeKalman(50.0, 0.0, 0.0, sigma_v0_mps=0.0, sigma_a_mps2=2.0)
    kf.predict(2.0)
    q = 4.0
    (prr, prv), (pvr, pvv) = kf.cov
    assert math.isclose(prr, q * 16 / 4) and math.isclose(prv, q * 8 / 2) and math.isclose(pvv, q * 4)
    assert prv == pvr


def test_range_floor() -> None:
    kf = RangeKalman(1.0, 1.0, 0.0, v0_mps=-5.0, sigma_v0_mps=0.1, sigma_a_mps2=0.1)
    kf.predict(2.0)
    assert kf.r_m >= 0.5
    kf.update_range(0.6, 3.0)
    assert kf.r_m >= 0.5
    assert kf.peek(5.0)[0] >= 0.5


def test_covariance_symmetric_positive_after_1000_steps() -> None:
    rng = np.random.default_rng(3)
    kf = RangeKalman(200.0, 100.0, 0.0)
    t = 0.0
    for i in range(1000):
        t += float(rng.uniform(0.02, 1.5))
        kf.predict(t)
        true_r = 100.0 + 80.0 * math.sin(t / 30.0)
        if i % 3 == 0:
            kf.update_range(true_r + rng.normal(0.0, 0.7 * true_r), 0.7 * true_r)
        else:
            kf.update_range(true_r + rng.normal(0.0, 1.0), 1.0)
        if i % 5 == 0:
            kf.update_velocity(8.0 / 3.0 * math.cos(t / 30.0) + rng.normal(0.0, 0.5), 0.5)
    p = np.array(kf.cov)
    assert np.array_equal(p, p.T)
    assert np.all(np.linalg.eigvalsh(p) > 0.0)
    assert np.all(np.isfinite(p))


# ---------------------------------------------------------------------------------------------------- review #9
def _state(kf: RangeKalman) -> tuple:
    return (kf.r_m, kf.v_mps, kf.cov, kf.t)


def test_non_finite_measurement_or_sigma_rejected_state_untouched() -> None:
    kf = RangeKalman(50.0, 3.0, 0.0)
    kf.predict(1.0)
    before = _state(kf)
    for z, s in ((50.0, math.inf), (50.0, math.nan), (math.nan, 1.0), (math.inf, 1.0), (50.0, -math.inf)):
        assert kf.update_range(z, s) is False
        assert kf.update_velocity(z, s) is False
        assert _state(kf) == before
    assert kf.update_range(50.0, 1.0, gate=math.nan) is False
    assert _state(kf) == before
    assert all(math.isfinite(x) for x in (kf.r_m, kf.v_mps, kf.sigma_r_m, kf.sigma_v_mps))


def test_predict_and_peek_ignore_non_finite_time() -> None:
    kf = RangeKalman(50.0, 3.0, 10.0, v0_mps=-2.0)
    before = _state(kf)
    for t in (math.nan, math.inf, -math.inf):
        kf.predict(t)
        assert _state(kf) == before
        assert all(math.isfinite(x) for x in kf.peek(t))


def test_constructor_rejects_non_finite() -> None:
    for args in ((math.nan, 1.0, 0.0), (10.0, math.inf, 0.0), (10.0, 1.0, math.nan)):
        with pytest.raises(ValueError):
            RangeKalman(*args)
