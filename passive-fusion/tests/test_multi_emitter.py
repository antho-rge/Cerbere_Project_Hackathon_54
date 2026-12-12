"""Multi-emitter list of the detector (bonus B6): side channel only, contract unchanged."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest
from test_detector import NOISE_DBM, FrameGen, rel  # tests/ is on sys.path (rootdir conftest)
from test_detector import Emitter as Src

from pf.cli import detect
from pf.detect.detector import Detection, Detector, DetectorConfig, Emitter
from pf.spectrum.base import SpectrumFrame

T_ON = 21.0
STRONG = {"f_center_hz": 5.745e9, "bw_hz": 10e6, "bin_dbm": NOISE_DBM + 40.0}  # above the 5745 MHz Wi-Fi channel
WEAK = {"f_center_hz": 5.820e9, "bw_hz": 10e6, "bin_dbm": NOISE_DBM + 10.0}


def _run_two(seed: int = 4, weak_off: float = float("inf")):
    gen = FrameGen(seed=seed, emitters=[Src(**STRONG, t_on=T_ON), Src(**WEAK, t_on=T_ON, t_off=weak_off)])
    det = Detector(DetectorConfig(baseline_s=20.0))
    return gen, det


def test_two_emitters_listed_strongest_in_contract():
    gen, det = _run_two()
    assert det.last_emitters == ()
    dets = gen.run(det, T_ON + 8.0)
    assert det.state == "armed"
    last = dets[-1]
    assert last.detected and abs(last.f_center_hz - 5.745e9) < 1e6

    ems = det.last_emitters
    assert len(ems) == 2, ems
    assert all(isinstance(e, Emitter) for e in ems)
    primary, other = ems
    assert primary.primary and not other.primary
    # the primary entry is exactly what the contract reports (band lock included)
    assert primary.f_center_hz == last.f_center_hz and primary.p_dbm == last.p_dbm
    assert primary.bw_hz == last.bw_hz and primary.kind == last.kind
    assert abs(other.f_center_hz - 5.820e9) < 1e6
    assert abs(other.bw_hz - 10e6) < 2e6
    assert other.kind == "continuous" and not other.stale
    assert primary.p_dbm > other.p_dbm + 5
    assert other.n_seen >= 10 and 5.0 < other.age_s < 9.0


def test_emitter_off_leaves_list_after_release():
    off = T_ON + 6.0
    gen, det = _run_two(weak_off=off)
    gen.run(det, off)
    assert len(det.last_emitters) == 2
    # Lists over the next evaluations: the weak one goes stale, then disappears.
    history: list[tuple[float, tuple[Emitter, ...]]] = []
    while gen.k / 8.0 < off + 6.0:
        d = det.push(gen.next())
        if d is not None:
            history.append((rel(d), det.last_emitters))
            assert d.detected and abs(d.f_center_hz - 5.745e9) < 1e6  # contract unchanged
    counts = [len(e) for _, e in history]
    assert counts[-1] == 1 and det.last_emitters[0].primary
    gone = next(i for i, c in enumerate(counts) if c == 1)
    assert counts[gone:] == [1] * (len(counts) - gone)  # never comes back
    # Window 1 s = about 2 evaluations before the bins cool down, then release = 4 stale ones.
    stale = [e for _, ems in history for e in ems if e.stale]
    assert len(stale) == DetectorConfig().release - 1
    assert history[gone][0] - off < 4.0


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_no_emitter_listed_on_noise_and_wifi(seed):
    det = Detector(DetectorConfig())
    gen = FrameGen(seed=seed)
    while gen.k / 8.0 < 120.0:
        if det.push(gen.next()) is not None:
            assert det.last_emitters == ()


def test_single_emitter_behaviour_unchanged():
    """Same detections with or without a second emitter far away in another band."""
    drone = {"f_center_hz": 5.800e9, "bw_hz": 10e6, "bin_dbm": NOISE_DBM + 12.0}
    det = Detector(DetectorConfig())
    dets = FrameGen(seed=3, emitters=[Src(**drone, t_on=T_ON)]).run(det, T_ON + 6.0)
    assert dets[-1].detected
    (only,) = det.last_emitters
    assert only.primary and only.f_center_hz == dets[-1].f_center_hz


def test_telemetry_emitters_key():
    args = detect.build_parser().parse_args(["--source", "sim", "--baseline", "2", "--no-realtime"])
    pipe = detect.Pipeline(args, lambda _m: None, None, lambda _s: None, lambda: 0.0)
    f = 5.73e9 + np.arange(8) * 1e6
    frame = SpectrumFrame(t=1.0, freqs_hz=f, power_dbm=np.full(8, -80.0), bin_hz=1e6, rbw_hz=1e6,
                          calibrated=True)  # fmt: skip
    tel = pipe._telemetry(1.0, frame, None)
    assert tel["emitters"] == []
    ems = tuple(
        Emitter(5.745e9 + i * 1e6 + 0.37, 1e7, -60.04 - i, "continuous", 12.34, 3.21, 7, False, i == 0)
        for i in range(12)
    )
    ems += (Emitter(math.nan, math.inf, -99.0, "bursty", math.nan, 0.0, 1, True, False),)
    pipe.detector.last_emitters = ems
    det = Detection(1.0, True, 5.745e9, 1e7, -60.0, "continuous", 12.3)
    tel = json.loads(json.dumps(pipe._telemetry(1.0, frame, det), allow_nan=False))
    out = tel["emitters"]
    assert len(out) == 8
    assert out[0] == {
        "f_center_hz": 5745000000,
        "bw_hz": 10000000,
        "p_dbm": -60.0,
        "kind": "continuous",
        "excess_db": 12.3,
        "age_s": 3.2,
        "stale": False,
        "primary": True,
    }
    assert out[1]["p_dbm"] == -61.0 and not out[1]["primary"]
    # non-finite values become null (allow_nan=False above)
    pipe.detector.last_emitters = ems[-1:]
    (bad,) = pipe._telemetry(1.0, frame, det)["emitters"]
    assert bad["f_center_hz"] is None and bad["bw_hz"] is None and bad["excess_db"] is None


@pytest.mark.parametrize("band_lock", [True, False])
def test_close_emitters_stay_separate_and_primary_follows_the_contract(band_lock):
    """5800 and 5815 MHz (5 MHz apart edge to edge): two entries. The stronger one switches on
    later: with the B3 band lock the contract stays on the locked (first) emitter, without it the
    contract moves to the strongest; the list marks as primary whichever the contract reports."""
    first = Src(f_center_hz=5.800e9, bw_hz=10e6, bin_dbm=NOISE_DBM + 12.0, t_on=T_ON)
    late = Src(f_center_hz=5.815e9, bw_hz=10e6, bin_dbm=NOISE_DBM + 20.0, t_on=T_ON + 6.0)
    gen = FrameGen(seed=5, emitters=[first, late])
    det = Detector(DetectorConfig(baseline_s=20.0, band_lock=band_lock))
    dets = gen.run(det, T_ON + 5.0)
    assert dets[-1].detected and abs(dets[-1].f_center_hz - 5.800e9) < 1e6
    assert len(det.last_emitters) == 1
    dets = gen.run(det, T_ON + 14.0)
    ems = det.last_emitters
    assert len(ems) == 2, ems
    reported, other = (5.800e9, 5.815e9) if band_lock else (5.815e9, 5.800e9)
    assert abs(dets[-1].f_center_hz - reported) < 1e6
    assert ems[0].primary and ems[0].f_center_hz == dets[-1].f_center_hz
    assert abs(ems[1].f_center_hz - other) < 1e6 and not ems[1].primary


def test_dashboard_lists_other_emitters_under_the_spectrum():
    from pf.ui.server import STATIC_DIR

    js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
    css = (STATIC_DIR / "style.css").read_text(encoding="utf-8")
    body = js[js.index("function drawEmitters") :]
    body = body[: body.index("\n  }\n")]
    assert 'get(spec, "emitters")' in body and '!get(e, "primary")' in body
    assert "Autres émetteurs" in body and ".slice(0, 8)" in body
    assert "innerHTML" not in body  # network values only through textContent
    assert "drawEmitters(spec)" in js[js.index("function drawSpectrum") :]
    assert '".spectrum-box .spec-foot"' in js
    assert ".spec-emitters" in css
