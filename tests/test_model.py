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
