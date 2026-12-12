from __future__ import annotations

import math

import numpy as np

from pf.fusion.p0 import P0Recalibrator
from pf.model import DEFAULT_MODELS, LogDistanceModel

MODEL = DEFAULT_MODELS["5g8"]


def test_initial_state() -> None:
    rc = P0Recalibrator(MODEL.sigma_db)
    assert rc.offset_db == 0.0 and rc.sigma_db == 6.0 and rc.n_updates == 0
    c = rc.corrected(MODEL)
    assert c.p0_dbm == MODEL.p0_dbm and c.n == MODEL.n
    assert math.isclose(c.sigma_db, math.sqrt(2.5**2 + 6.0**2))


def test_converges_to_true_offset() -> None:
    rng = np.random.default_rng(0)
    true_offset = -4.0
    rc = P0Recalibrator(MODEL.sigma_db)
    for i in range(20):
        r = 10.0 + i
        p = MODEL.power_at(r) + true_offset + rng.normal(0.0, 3.0)
        rc.update(float(i) * 0.5, p, MODEL, r, 0.0)
    assert abs(rc.offset_db - true_offset) < 1.5
    assert rc.sigma_db < 1.5
    assert rc.n_updates == 20
    c = rc.corrected(MODEL)
    assert math.isclose(c.p0_dbm, MODEL.p0_dbm + rc.offset_db)
    assert c.sigma_db < 3.0  # ~2.7 dB after convergence


def test_converges_over_seeds() -> None:
    errs = []
    for seed in range(30):
        rng = np.random.default_rng(seed)
        rc = P0Recalibrator(MODEL.sigma_db)
        for i in range(20):
            rc.update(i * 0.5, MODEL.power_at(15.0) - 4.0 + rng.normal(0.0, 3.0), MODEL, 15.0, 0.0)
        errs.append(rc.offset_db + 4.0)
    assert math.sqrt(np.mean(np.square(errs))) < 1.0


def test_reference_uncertainty_inflates_r() -> None:
    a = P0Recalibrator(6.0)
    b = P0Recalibrator(6.0)
    p = MODEL.power_at(10.0) - 4.0
    a.update(0.0, p, MODEL, 10.0, 0.0)
    b.update(0.0, p, MODEL, 10.0, 5.0)  # 10 n / ln10 * 0.5 = 4.3 dB extra
    assert abs(b.offset_db) < abs(a.offset_db)
    assert b.sigma_db > a.sigma_db
    # exact gain check: R = 3^2 + (20/ln10 * 0.5)^2
    r_var = 9.0 + (20.0 / math.log(10.0) * 0.5) ** 2
    assert math.isclose(b.offset_db, 36.0 / (36.0 + r_var) * -4.0)


def test_drift_uses_dt() -> None:
    model = LogDistanceModel(p0_dbm=-30.0)
    rc = P0Recalibrator(1.0, drift_db_per_sqrt_s=0.5)
    rc.update(0.0, model.power_at(10.0), model, 10.0, 0.0)
    s_after_first = rc.sigma_db
    rc2 = P0Recalibrator(1.0, drift_db_per_sqrt_s=0.5)
    rc2.update(0.0, model.power_at(10.0), model, 10.0, 0.0)
    rc.update(100.0, model.power_at(10.0), model, 10.0, 0.0)  # var grows by 0.25 * 100 before update
    rc2.update(0.1, model.power_at(10.0), model, 10.0, 0.0)
    assert rc.sigma_db > rc2.sigma_db
    var_pred = s_after_first**2 + 0.25 * 100.0
    assert math.isclose(rc.sigma_db, math.sqrt(var_pred * 9.0 / (var_pred + 9.0)))


# ---------------------------------------------------------------------------------------------------- review #9
def test_non_finite_inputs_leave_state_untouched() -> None:
    model = DEFAULT_MODELS["5g8"]
    rc = P0Recalibrator(6.0)
    rc.update(0.0, model.power_at(20.0) - 3.0, model, 20.0, 1.0)
    before = (rc.offset_db, rc.sigma_db, rc.n_updates)
    bad = [
        (math.nan, -60.0, 20.0, 1.0),
        (1.0, math.nan, 20.0, 1.0),
        (1.0, math.inf, 20.0, 1.0),
        (1.0, -60.0, math.inf, 1.0),
        (1.0, -60.0, math.nan, 1.0),
        (1.0, -60.0, 0.0, 1.0),
        (1.0, -60.0, 20.0, math.nan),
        (1.0, -60.0, 20.0, math.inf),
    ]
    for t, p, r, s in bad:
        rc.update(t, p, model, r, s)
        assert (rc.offset_db, rc.sigma_db, rc.n_updates) == before
    assert math.isfinite(rc.corrected(model).p0_dbm)


def test_zero_variances_do_not_divide_by_zero() -> None:
    model = DEFAULT_MODELS["5g8"]
    rc = P0Recalibrator(0.0, sigma_meas_db=0.0)
    rc.update(0.0, model.power_at(20.0) - 3.0, model, 20.0, 0.0)  # var + r_var == 0: skipped
    assert rc.offset_db == 0.0 and rc.n_updates == 0 and math.isfinite(rc.sigma_db)
