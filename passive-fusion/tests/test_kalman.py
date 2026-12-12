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


# ------------------------------------------------------------------------- F1: maneuver and |v| constraint
def _truncated_moments(mean: float, sd: float, lo: float, hi: float) -> tuple[float, float]:
    """Numerical reference: moments of N(mean, sd^2) restricted to [lo, hi]."""
    x = np.linspace(lo, hi, 200_001)
    w = np.exp(-0.5 * ((x - mean) / sd) ** 2)
    m = float(np.sum(w * x) / np.sum(w))
    return m, float(np.sum(w * (x - m) ** 2) / np.sum(w))


def test_add_velocity_change_covariance() -> None:
    kf = RangeKalman(10.0, 1.0, 0.0, v0_mps=-5.0, sigma_v0_mps=0.3)
    (prr, prv), (_, pvv) = kf.cov
    kf.add_velocity_change(4.0, 0.5)
    (prr2, prv2), (prv2b, pvv2) = kf.cov
    assert prr2 == pytest.approx(prr + 16.0 * 0.25)
    assert prv2 == prv2b == pytest.approx(prv + 16.0 * 0.5)
    assert pvv2 == pytest.approx(pvv + 16.0)
    assert (kf.r_m, kf.v_mps) == (10.0, -5.0)  # covariance only
    for bad in ((math.nan, 0.0), (1.0, math.inf), (-1.0, 0.0), (1.0, -0.5)):
        kf.add_velocity_change(*bad)
    assert kf.cov[1][1] == pytest.approx(pvv + 16.0)


@pytest.mark.parametrize(("v0", "sd"), [(-5.0, 5.0), (-3.0, 1.0), (0.5, 3.0), (4.0, 2.5)])
def test_constrain_velocity_gives_truncated_moments(v0: float, sd: float) -> None:
    kf = RangeKalman(10.0, 1.0, 0.0, v0_mps=v0, sigma_v0_mps=sd)
    assert kf.constrain_velocity(2.0)
    m, var = _truncated_moments(v0, sd, -2.0, 2.0)
    assert kf.v_mps == pytest.approx(m, abs=1e-4)
    assert kf.sigma_v_mps**2 == pytest.approx(var, rel=1e-3)
    assert -2.0 <= kf.v_mps <= 2.0


def test_constrain_velocity_moves_range_through_correlation() -> None:
    """Velocity change dv that happened 0.5 s ago, then |v| <= 2: the range takes back ~0.5 s * dv."""
    kf = RangeKalman(6.0, 0.3, 0.0, v0_mps=-5.0, sigma_v0_mps=0.3)
    kf.predict(0.5)  # extrapolated at -5 m/s: 3.5 m
    assert kf.r_m == pytest.approx(3.5)
    kf.add_velocity_change(5.0, 0.5)
    v_before = kf.v_mps
    assert kf.constrain_velocity(2.0)
    assert kf.r_m == pytest.approx(3.5 + 0.5 * (kf.v_mps - v_before), abs=0.3)
    assert kf.r_m > 5.0
    (prr, prv), (_, pvv) = kf.cov
    assert prr > 0 and pvv > 0 and prr * pvv - prv * prv > 0


def test_constrain_velocity_far_tail_falls_back_to_interval() -> None:
    kf = RangeKalman(10.0, 1.0, 0.0, v0_mps=-50.0, sigma_v0_mps=0.1)
    assert kf.constrain_velocity(2.0)
    assert kf.v_mps == pytest.approx(-2.0, abs=0.05)
    assert all(math.isfinite(x) for row in kf.cov for x in row)


def test_constrain_velocity_inside_and_invalid() -> None:
    kf = RangeKalman(10.0, 1.0, 0.0, v0_mps=0.0, sigma_v0_mps=0.1)
    cov = kf.cov
    kf.constrain_velocity(2.0)  # 20 sigma inside: (almost) nothing to learn
    assert kf.v_mps == pytest.approx(0.0) and kf.cov[1][1] == pytest.approx(cov[1][1], rel=1e-6)
    for bad in (0.0, -1.0, math.nan, math.inf):
        assert not kf.constrain_velocity(bad)


def test_repeated_constraint_does_not_collapse_velocity_sigma() -> None:
    """Re-applied every 0.5 s with process noise in between, sigma_v stays of the order of v_min / sqrt(3)."""
    kf = RangeKalman(10.0, 1.0, 0.0, v0_mps=0.0, sigma_v0_mps=1.0)
    for k in range(1, 61):
        kf.predict(0.5 * k)
        kf.constrain_velocity(2.0)
    assert 0.6 < kf.sigma_v_mps < 2.0
