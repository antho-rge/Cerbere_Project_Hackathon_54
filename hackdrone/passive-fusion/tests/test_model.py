from __future__ import annotations

import math

import pytest

from pf.config import band_key
from pf.model import DEFAULT_MODELS, LogDistanceModel


@pytest.mark.parametrize("p", [-30.0, -50.0, -62.5, -80.0, -90.0])  # within [1, 5000] m
def test_roundtrip_power(p: float) -> None:
    m = LogDistanceModel(p0_dbm=-18.0)
    r, _ = m.range_from_power(p)
    assert m.power_at(r) == pytest.approx(p, abs=1e-6)


def test_minus_6db_doubles_range() -> None:
    m = LogDistanceModel(p0_dbm=-18.0, n=2.0)
    r1, _ = m.range_from_power(-60.0)
    r2, _ = m.range_from_power(-60.0 - 20 * math.log10(2))  # -6.02 dB
    assert r2 == pytest.approx(2 * r1, rel=1e-9)
    r3, _ = m.range_from_power(-66.02)
    assert r3 / r1 == pytest.approx(2.0, rel=1e-3)


def test_sigma_factor_with_defaults() -> None:
    m = LogDistanceModel(p0_dbm=-32.0)
    r, s = m.range_from_power(-70.0)
    assert s / r == pytest.approx(0.69, abs=0.005)
    assert s == pytest.approx(r * math.log(10) / 20 * 6.0)
    _, s2 = m.range_from_power(-70.0, sigma_db=3.0)
    assert s2 == pytest.approx(s / 2)


def test_range_clamped() -> None:
    m = LogDistanceModel(p0_dbm=-18.0)
    assert m.range_from_power(0.0)[0] == 1.0
    assert m.range_from_power(-200.0)[0] == 5000.0
    _, s = m.range_from_power(-200.0)
    assert s == pytest.approx(5000.0 * math.log(10) / 20 * 6.0)


def test_power_at_d0() -> None:
    m = LogDistanceModel(p0_dbm=-34.0, n=2.3)
    assert m.power_at(1.0) == -34.0
    assert m.power_at(10.0) == pytest.approx(-57.0)


def test_default_models_and_band_key() -> None:
    assert DEFAULT_MODELS["2g4"].p0_dbm == -18.0
    assert DEFAULT_MODELS["5g8"].p0_dbm == -32.0
    assert band_key(2.44e9) == "2g4"
    assert band_key(5.8e9) == "5g8"
    assert set(DEFAULT_MODELS) == {band_key(2.44e9), band_key(5.8e9)}


# ---------------------------------------------------------------------------------------------------- review #9
def test_range_from_extreme_power_does_not_overflow() -> None:
    m = LogDistanceModel(p0_dbm=-18.0)
    assert m.range_from_power(-7000.0)[0] == 5000.0  # 10 ** 349 would raise OverflowError
    assert m.range_from_power(7000.0)[0] == 1.0
    r, s = m.range_from_power(-1e308)
    assert r == 5000.0 and math.isfinite(s)


@pytest.mark.parametrize("p", [math.nan, math.inf, -math.inf])
def test_range_from_non_finite_power_raises(p: float) -> None:
    with pytest.raises(ValueError):
        LogDistanceModel(p0_dbm=-18.0).range_from_power(p)


def test_power_at_non_positive_range_clamped_like_simulator() -> None:
    m = LogDistanceModel(p0_dbm=-18.0)
    assert m.power_at(0.0) == pytest.approx(m.power_at(0.1))  # sim_msgs: power_at(max(r, 0.1))
    assert m.power_at(-5.0) == pytest.approx(m.power_at(0.1))
    with pytest.raises(ValueError):
        m.power_at(math.nan)


@pytest.mark.parametrize(
    "kwargs",
    [{"p0_dbm": math.nan}, {"p0_dbm": -18.0, "n": 0.0}, {"p0_dbm": -18.0, "n": -2.0},
     {"p0_dbm": -18.0, "n": math.inf}, {"p0_dbm": -18.0, "d0_m": 0.0}, {"p0_dbm": -18.0, "sigma_db": math.nan},
     {"p0_dbm": -18.0, "sigma_db": -1.0}],
)
def test_invalid_model_parameters_rejected(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        LogDistanceModel(**kwargs)
