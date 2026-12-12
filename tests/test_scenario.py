from __future__ import annotations

import pytest

from pf.scenario import SCENARIOS


def test_all_scenarios_present() -> None:
    assert set(SCENARIOS) == {"demo", "approach", "hover", "far", "none"}
    assert SCENARIOS["demo"].duration_s == 130
    for name in ("approach", "hover", "far", "none"):
        assert SCENARIOS[name].duration_s == 60


def test_demo_values() -> None:
    d = SCENARIOS["demo"]
    assert d.range_at(5) is None
    assert d.velocity_at(5) is None
    assert d.present(5) is False
    assert d.range_at(15) == 200
    assert d.range_at(40) == 120
    assert d.velocity_at(40) == -4.0
    assert d.range_at(66) == pytest.approx(25)
    assert d.range_at(72) == 10
    assert d.velocity_at(75) == 2.5
    assert d.range_at(78) == pytest.approx(25)
    assert d.range_at(97) == pytest.approx(95)
    assert d.present(116) is False
    assert d.range_at(116) is None


def test_demo_under_25m_window() -> None:
    d = SCENARIOS["demo"]
    under = [t / 10 for t in range(1300) if (r := d.range_at(t / 10)) is not None and r < 25]
    assert min(under) == pytest.approx(66.1) and max(under) == pytest.approx(77.9)


def test_velocity_at_breakpoint_takes_starting_segment() -> None:
    d = SCENARIOS["demo"]
    assert d.velocity_at(20) == -4.0
    assert d.velocity_at(60) == -2.5
    assert d.velocity_at(72) == 2.5
    assert d.velocity_at(84) == pytest.approx(110 / 26)
    assert d.velocity_at(15) == 0.0


def test_approach_hover_far() -> None:
    a = SCENARIOS["approach"]
    assert a.present(0) and a.range_at(0) == 150 and a.range_at(60) == 5
    assert a.range_at(30) == pytest.approx(77.5)
    assert a.velocity_at(30) == pytest.approx(-145 / 60)
    h = SCENARIOS["hover"]
    assert h.range_at(30) == 15 and h.velocity_at(30) == 0.0
    f = SCENARIOS["far"]
    assert f.range_at(10) == 300 and f.present(59.9)


def test_none_never_present() -> None:
    n = SCENARIOS["none"]
    for t in (0.0, 10.0, 30.0, 60.0):
        assert n.present(t) is False
        assert n.range_at(t) is None
        assert n.velocity_at(t) is None
