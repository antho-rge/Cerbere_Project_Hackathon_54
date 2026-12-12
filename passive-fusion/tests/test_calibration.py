from __future__ import annotations

import dataclasses
import json
import math
import os
from datetime import datetime

import pytest

from pf import calibration as cal
from pf.calibration import CalPoint, add_point, fit, load, load_points, reset, slant_range
from pf.model import DEFAULT_MODELS, LogDistanceModel


def _pt(range_m: float, p_dbm: float, t: float = 0.0) -> CalPoint:
    return CalPoint(range_m=range_m, p_dbm=p_dbm, p_std_db=1.0, n_samples=30, t=t)


def _exact(p0: float, n: float, ranges: list[float]) -> list[CalPoint]:
    m = LogDistanceModel(p0_dbm=p0, n=n)
    return [_pt(r, m.power_at(r)) for r in ranges]


DEFAULT = DEFAULT_MODELS["5g8"]


def test_slant_range():
    assert slant_range(20, 10) == pytest.approx(22.36, abs=0.01)
    assert slant_range(30, 0) == pytest.approx(30.0)


def test_fit_no_points_returns_default():
    model, label = fit([], DEFAULT)
    assert model == DEFAULT
    assert label == "default"


def test_fit_recovers_p0_and_n():
    model, label = fit(_exact(-34.0, 2.3, [20, 50, 100]), DEFAULT)
    assert label == "p0+n"
    assert model.p0_dbm == pytest.approx(-34.0, abs=0.1)
    assert model.n == pytest.approx(2.3, abs=0.1)
    assert model.sigma_db == 4.0  # exact points: RMS 0, floored to 4


def test_fit_single_distance_fixes_n():
    pts = [_pt(50, -70.0), _pt(52, -71.0), _pt(48, -69.0)]  # within 10 %
    model, label = fit(pts, DEFAULT)
    assert label == "p0"
    assert model.n == 2.0
    expected = sum(p.p_dbm + 20 * math.log10(p.range_m) for p in pts) / 3
    assert model.p0_dbm == pytest.approx(expected)


def test_fit_one_point():
    model, label = fit([_pt(22.4, -61.0)], DEFAULT)
    assert label == "p0"
    assert model.n == 2.0
    assert model.p0_dbm == pytest.approx(-61.0 + 20 * math.log10(22.4))
    assert model.sigma_db == 6.0
    assert model.power_at(22.4) == pytest.approx(-61.0)


def test_fit_clamps_high_n():
    pts = _exact(-30.0, 5.0, [20, 50, 100])
    model, label = fit(pts, DEFAULT)
    assert label == "p0+n(clamped)"
    assert model.n == 4.0
    expected = sum(p.p_dbm + 40 * math.log10(p.range_m) for p in pts) / 3
    assert model.p0_dbm == pytest.approx(expected)
    assert model.sigma_db >= 4.0


def test_fit_clamps_low_n():
    model, label = fit(_exact(-30.0, 1.0, [10, 100]), DEFAULT)
    assert label == "p0+n(clamped)"
    assert model.n == 1.5


def test_fit_sigma_two_points_is_six():
    model, label = fit(_exact(-34.0, 2.3, [20, 100]), DEFAULT)
    assert label == "p0+n"
    assert model.sigma_db == 6.0


def test_fit_sigma_is_residual_rms():
    base = _exact(-34.0, 2.0, [10, 20, 40, 80])
    offsets = [10.0, -10.0, -10.0, 10.0]  # symmetric: leaves the fitted line unchanged
    pts = [_pt(p.range_m, p.p_dbm + o) for p, o in zip(base, offsets, strict=True)]
    model, _ = fit(pts, DEFAULT)
    xs = [10 * math.log10(p.range_m) for p in pts]
    rms = math.sqrt(
        sum((p.p_dbm - (model.p0_dbm - model.n * x)) ** 2 for p, x in zip(pts, xs, strict=True)) / 4
    )
    assert rms > 4.0
    assert model.sigma_db == pytest.approx(rms)


def test_load_none_and_missing(tmp_path):
    assert load(None) == DEFAULT_MODELS
    assert load(tmp_path / "nope.json") == DEFAULT_MODELS
    assert load_points(tmp_path / "nope.json") == {}


@pytest.mark.parametrize(
    "content",
    ["", "{not json", "[]", '{"version":1}', '{"bands":[]}', '{"bands":{"5g8":{"p0_dbm":"x"}}}', "\x00\xff"],
)
def test_load_corrupt_returns_defaults(tmp_path, content):
    path = tmp_path / "calibration.json"
    path.write_text(content, encoding="utf-8", errors="surrogateescape")
    assert load(path) == DEFAULT_MODELS
    load_points(path)  # must not raise


def test_load_reads_spec_example(tmp_path):
    path = tmp_path / "calibration.json"
    path.write_text(
        '{"version":1,"updated":"2026-12-12T09:30:00+01:00",'
        '"bands":{"5g8":{"p0_dbm":-34.2,"n":2.1,"d0_m":1.0,"sigma_db":4.0,"fit":"p0+n",'
        '"points":[{"range_m":22.4,"p_dbm":-61.0,"p_std_db":1.8,"n_samples":30,"t":1797066000.0}]}}}'
    )
    models = load(path)
    assert models["5g8"] == LogDistanceModel(p0_dbm=-34.2, n=2.1, d0_m=1.0, sigma_db=4.0)
    assert models["2g4"] == DEFAULT_MODELS["2g4"]
    assert load_points(path) == {"5g8": [CalPoint(22.4, -61.0, 1.8, 30, 1797066000.0)]}


def test_add_point_then_load(tmp_path):
    path = tmp_path / "runs" / "calibration.json"  # directory created on demand
    m1 = add_point(path, "5g8", _pt(20, -64.0, t=1.0))
    assert load(path)["5g8"] == m1
    assert load(path)["2g4"] == DEFAULT_MODELS["2g4"]

    for r in (50, 100):
        m = add_point(path, "5g8", _pt(r, LogDistanceModel(-34.0, 2.3).power_at(r)))
    assert load(path)["5g8"] == m

    data = json.loads(path.read_text())
    assert data["version"] == 1
    assert datetime.fromisoformat(data["updated"]).tzinfo is not None
    band = data["bands"]["5g8"]
    assert band["fit"] == "p0+n"
    assert len(band["points"]) == 3
    assert load_points(path)["5g8"][0] == _pt(20, -64.0, t=1.0)
    assert [p.name for p in path.parent.iterdir()] == ["calibration.json"]  # no temp left behind


def test_add_point_is_atomic(tmp_path, monkeypatch):
    path = tmp_path / "calibration.json"
    add_point(path, "5g8", _pt(20, -60.0))
    before = path.read_bytes()

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(cal.os, "replace", boom)
    with pytest.raises(OSError):
        add_point(path, "5g8", _pt(80, -75.0))
    monkeypatch.undo()

    assert path.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["calibration.json"]


def test_add_point_over_corrupt_file(tmp_path):
    path = tmp_path / "calibration.json"
    path.write_text("{garbage")
    model = add_point(path, "2g4", _pt(30, -50.0))
    assert load(path)["2g4"] == model
    assert (tmp_path / "calibration.json.corrupt").read_text() == "{garbage"


def test_add_point_rejects_bad_input(tmp_path):
    path = tmp_path / "calibration.json"
    with pytest.raises(ValueError):
        add_point(path, "9g9", _pt(20, -60.0))
    with pytest.raises(ValueError):
        add_point(path, "5g8", _pt(0.0, -60.0))
    assert not path.exists()


def test_reset_band_and_all(tmp_path):
    path = tmp_path / "calibration.json"
    reset(path)  # missing file: no-op
    reset(path, "5g8")
    assert not path.exists()

    add_point(path, "5g8", _pt(20, -60.0))
    add_point(path, "2g4", _pt(20, -50.0))
    reset(path, "5g8")
    assert load(path)["5g8"] == DEFAULT_MODELS["5g8"]
    assert load(path)["2g4"] != DEFAULT_MODELS["2g4"]
    assert "5g8" not in load_points(path)

    reset(path)
    assert load(path) == DEFAULT_MODELS
    assert load_points(path) == {}
    assert os.listdir(tmp_path) == ["calibration.json"]


# ---------------------------------------------------------------------------------------------------- review #17
@pytest.mark.parametrize("field", ["p_std_db", "t"])
@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_add_point_refuses_non_finite_fields(tmp_path, field, bad):
    path = tmp_path / "calibration.json"
    good = CalPoint(range_m=20.0, p_dbm=-60.0, p_std_db=1.0, n_samples=10, t=1.0)
    with pytest.raises(ValueError):
        add_point(path, "5g8", dataclasses.replace(good, **{field: bad}))
    assert not path.exists()


def test_file_never_contains_nan_even_from_legacy_points(tmp_path):
    path = tmp_path / "calibration.json"
    legacy = '{"version":1,"bands":{"5g8":{"p0_dbm":-34.0,"points":[' \
             '{"range_m":20.0,"p_dbm":-60.0,"p_std_db":NaN,"n_samples":3,"t":Infinity}]}}}'
    path.write_text(legacy)
    assert len(load_points(path)["5g8"]) == 1  # the measurement itself is kept
    add_point(path, "5g8", _pt(40, -66.0))
    text = path.read_text()
    assert "NaN" not in text and "Infinity" not in text
    json.loads(text, parse_constant=lambda c: pytest.fail(f"non-standard JSON constant {c}"))
    assert len(load_points(path)["5g8"]) == 2


def test_reset_one_band_of_legacy_file_with_nan(tmp_path):
    path = tmp_path / "calibration.json"
    path.write_text('{"version":1,"bands":{"5g8":{"p0_dbm":-34.0},"2g4":{"p0_dbm":-20.0,"points":['
                    '{"range_m":20.0,"p_dbm":-46.0,"p_std_db":NaN,"n_samples":3,"t":0.0}]}}}')
    reset(path, "5g8")
    text = path.read_text()
    assert "NaN" not in text
    assert load(path)["2g4"].p0_dbm == -20.0 and len(load_points(path)["2g4"]) == 1
