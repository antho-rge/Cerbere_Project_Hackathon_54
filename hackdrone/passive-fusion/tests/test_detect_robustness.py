"""Robustness fixes of the final adversarial review (lot G2: detector, pf-detect, RSA backend).

Each test reproduces one finding of `review-final.md` (number in the test name or docstring).
"""

from __future__ import annotations

import sys
import time
import types
import warnings

import numpy as np
from test_detector import NOISE_DBM, T0, FrameGen, make_grid  # tests/ is on sys.path (rootdir conftest)
from test_detector import Emitter as Src

from pf.cli.detect import Pipeline, build_parser, decimate_max, run
from pf.contract import RsaMsg
from pf.detect.detector import Detector, DetectorConfig, Reference
from pf.spectrum.rsa import FakeRsaDevice

# ------------------------------------------------------------------ #2 reference on another grid


def _two_band_reference(seed: int = 0) -> Reference:
    det = Detector(DetectorConfig(baseline_s=5.0))
    FrameGen(seed=seed).run(det, 5.6)
    assert det.state == "armed" and det.reference is not None
    return det.reference


def test_02_reference_with_more_bands_than_frames_gives_no_phantom():
    """Reference on 2 bands, frames on 5725:5885 only, with a noise floor 8 dB higher there
    (RSA306B at 5.8 GHz): the 2.4 GHz bins must not be filled with the edge value of the frame."""
    ref = _two_band_reference()
    full = make_grid()
    only_58 = full[full >= 5.7e9]
    det = Detector(DetectorConfig(), ref)
    gen = FrameGen(seed=1, freqs=only_58, t_start=6.0)
    gen.wifi = False
    out = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # the single "grid differs" warning
        while gen.k / 8.0 < 10.0:
            fr = gen.next()
            fr = type(fr)(fr.t, fr.freqs_hz, fr.power_dbm + np.float32(8.0), fr.bin_hz, fr.rbw_hz, True)
            d = det.push(fr)
            if d is not None:
                out.append(d)
    assert len(out) >= 15
    # 5.8 GHz is 8 dB above its own reference: real excess there; but 2.4 GHz must stay silent.
    for d in out:
        if d.f_center_hz is not None:
            assert d.f_center_hz > 5.7e9, d
    assert not any(e.f_center_hz < 3e9 for e in det.last_emitters)
    freqs, cont = det.last_stats()
    assert np.all(np.isnan(cont[freqs < 3e9]))  # no data there: no statistic
    assert np.all(np.isfinite(cont[freqs > 5.7e9]))


def test_02_reference_bins_in_a_hole_of_the_frame_grid_are_missing():
    """Frames on both bands but with a hole (5765-5805 MHz missing): bins of the reference that
    fall in the hole are not interpolated linearly across it."""
    ref = _two_band_reference(seed=2)
    full = make_grid()
    holed = full[(full < 5.765e9) | (full >= 5.805e9)]
    drone = {"f_center_hz": 5.760e9, "bw_hz": 10e6, "bin_dbm": NOISE_DBM + 20.0}
    det = Detector(DetectorConfig(band_lock=False), ref)
    gen = FrameGen(seed=3, freqs=holed, t_start=6.0, emitters=[Src(**drone)])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        dets = gen.run(det, 10.0)
    freqs, cont = det.last_stats()
    hole = (freqs > 5.766e9) & (freqs < 5.804e9)
    assert np.all(np.isnan(cont[hole]))
    late = [d for d in dets if d.t - T0 > 8.0]
    assert late and all(d.detected for d in late)
    # The emitter's edge sample is not smeared over the 40 MHz hole.
    assert all(d.bw_hz < 12e6 and abs(d.f_center_hz - 5.760e9) < 1e6 for d in late)


def test_02_pf_detect_warns_when_reference_and_bands_differ(tmp_path):
    ref_path = tmp_path / "reference.npz"
    _two_band_reference().save(ref_path)
    common = ["--source", "sim", "--scenario", "none", "--no-realtime", "--t0", str(T0),
              "--max-seconds", "4", "--cal", str(tmp_path / "cal.json"), "--ref", str(ref_path)]  # fmt: skip
    logs: list[str] = []
    msgs: list[RsaMsg] = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        assert run(build_parser().parse_args([*common, "--bands", "5725:5885"]), msgs, None, log=logs.append) == 0
    assert any("hors de --bands" in s and "2400–2480 MHz" in s for s in logs), logs
    assert msgs and not any(m.detected for m in msgs)
    # Reference on 5.8 GHz only, --bands on both: 2.4 GHz is not watched, say it loudly.
    det = Detector(DetectorConfig(baseline_s=3.0))
    full = make_grid()
    FrameGen(seed=5, freqs=full[full > 5.7e9]).run(det, 3.6)
    det.reference.save(ref_path)
    logs.clear()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        args = build_parser().parse_args([*common, "--max-seconds", "1", "--bands", "2400:2480,5725:5885"])
        assert run(args, [], None, log=logs.append) == 0
    assert any("NON SURVEILLÉ" in s and "2400–2480 MHz" in s for s in logs), logs
    assert not any("hors de --bands" in s for s in logs)


# ------------------------------------------------------------------ #4.2 permanent RSA errors


def _run_rsa_lib(lib_dir) -> tuple[int, list[float], list[str]]:
    args = build_parser().parse_args(
        ["--source", "rsa", "--rsa-lib-dir", str(lib_dir), "--cal", "/nonexistent/calibration.json"]
    )
    sleeps: list[float] = []
    logs: list[str] = []
    rc = run(args, [], None, sleep=sleeps.append, log=logs.append)
    return rc, sleeps, logs


def _libdir(tmp_path):
    for name in ("libRSA_API.so", "libcyusb_shared.so"):
        (tmp_path / name).write_bytes(b"")
    return tmp_path


def test_04_missing_library_is_fatal_without_retries(tmp_path):
    rc, sleeps, logs = _run_rsa_lib(tmp_path)  # empty folder: no .so
    assert rc == 2 and sleeps == []
    assert logs[-1].startswith("ÉCHEC") and "libRSA_API.so" in logs[-1] and str(tmp_path) in logs[-1]
    assert not any("Reconnexion" in s for s in logs)


def test_04_missing_python_module_is_fatal_without_retries(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "rsa_api", None)  # `import rsa_api` raises ImportError
    rc, sleeps, logs = _run_rsa_lib(_libdir(tmp_path))
    assert rc == 2 and sleeps == []
    assert logs[-1].startswith("ÉCHEC") and "uv sync --extra rsa" in logs[-1]


def test_04_any_exception_of_the_wrapper_constructor_is_fatal(tmp_path, monkeypatch):
    def boom(**_kw):
        raise RuntimeError("symbol lookup error: undefined symbol cyusb_open")

    monkeypatch.setitem(sys.modules, "rsa_api", types.SimpleNamespace(RSA=boom))
    rc, sleeps, logs = _run_rsa_lib(_libdir(tmp_path))
    assert rc == 2 and sleeps == []
    assert logs[-1].startswith("ÉCHEC") and "cyusb_open" in logs[-1] and "ldd" in logs[-1]


# ------------------------------------------------------------------ #5 slow sweep rate


def _every(gen: FrameGen, step: int):
    """Frames of `gen` keeping one in `step` (8 Hz / step sweeps per second)."""
    while True:
        fr = gen.next()
        if (gen.k - 1) % step == 0:
            yield fr


def test_05_two_sweeps_per_second_still_learns_and_detects():
    """2 sweeps/s with the default 1 s window: 2 frames per window. The window is stretched to
    3 frames (bounded to 3 windows): learning finishes and the drone is detected."""
    drone = {"f_center_hz": 5.800e9, "bw_hz": 10e6, "bin_dbm": NOISE_DBM + 10.0}
    det = Detector(DetectorConfig(baseline_s=20.0))
    progress, out = [], []
    for fr in _every(FrameGen(seed=6, emitters=[Src(**drone, t_on=30.0)]), 4):
        if fr.t - T0 > 38.0:
            break
        d = det.push(fr)
        if det.state == "baseline":
            progress.append(det.baseline_progress)
        if d is not None:
            out.append(d)
    assert progress and max(progress) < 1.0  # never 100 % before the reference is armed
    assert det.state == "armed"
    assert det.window_span_s >= 1.0  # stretched window (normally < window_s)
    assert not any(d.detected for d in out if d.t - T0 < 30.0)
    late = [d for d in out if d.t - T0 > 33.0]
    assert late and all(d.detected and abs(d.f_center_hz - 5.8e9) < 1e6 for d in late)


def test_05_too_slow_says_so_and_progress_stays_below_100():
    """0.5 sweep/s: even 3 windows hold fewer than 3 frames. Explicit message on the log with
    the measured rate and the advice; the progress never reads 100 %."""
    args = build_parser().parse_args(["--source", "sim", "--baseline", "5", "--cal", "/nonexistent/c.json"])
    logs: list[str] = []
    tel: list[dict] = []
    pipe = Pipeline(args, lambda _m: None, tel.append, logs.append, time.time)
    for fr in _every(FrameGen(seed=7), 16):
        if fr.t - T0 > 30.0:
            break
        pipe.push(fr)
    assert pipe.detector.state == "baseline"
    warn = [s for s in logs if "aucune évaluation" in s]
    assert warn, logs
    assert "0,5 balayage" in warn[0] and "--window 2" in warn[0] and "--bands" in warn[0]
    assert len(warn) <= 2  # not repeated at every frame
    assert tel and all(x["baseline_progress"] < 1.0 for x in tel)
    assert not any("Référence : 5/5 s" in s for s in logs)
    # 2 sweeps/s: evaluated on a stretched window, said once.
    logs.clear()
    pipe = Pipeline(args, lambda _m: None, None, logs.append, time.time)
    for fr in _every(FrameGen(seed=8), 4):
        if fr.t - T0 > 8.0:
            break
        pipe.push(fr)
    stretched = [s for s in logs if "fenêtre du détecteur élargie" in s]
    assert len(stretched) == 1 and "2,0 balayage" in stretched[0], logs
    assert pipe.detector.state == "armed" and not any("aucune évaluation" in s for s in logs)


# ------------------------------------------------------------------ #7 band lock vs --ignore


def _locked_run(emitters, until_s: float, **cfg):
    det = Detector(DetectorConfig(baseline_s=20.0, **cfg))
    dets = FrameGen(seed=9, emitters=emitters).run(det, until_s)
    return det, [d for d in dets if d.t - T0 > 26.0]


def test_07_lock_margin_stops_at_ignored_band():
    """Strong jammer at 5752-5755 MHz masked by --ignore 5725:5755, drone at 5756-5766 MHz: the
    lock margin must not swallow the jammer (+30 dB on p_dbm, centre inside the ignored band)."""
    drone = Src(f_center_hz=5.761e9, bw_hz=10e6, bin_dbm=NOISE_DBM + 15.0, t_on=21.0)
    jammer = Src(f_center_hz=5.7535e9, bw_hz=3e6, bin_dbm=-50.0)
    det, late = _locked_run([drone, jammer], 30.0, ignore_hz=((5.725e9, 5.755e9),))
    assert det.locked_band_hz is not None and det.locked_band_hz[0] >= 5.755e9
    true_p = drone.total_dbm(make_grid())
    assert late and all(d.detected for d in late)
    for d in late:
        assert abs(d.p_dbm - true_p) < 1.5, (d.p_dbm, true_p)
        assert abs(d.f_center_hz - 5.761e9) < 0.5e6


def test_07_core_widens_only_on_groups_overlapping_it():
    """Locked on a 10 MHz drone at 5800 MHz; a stronger emitter appears just outside the core,
    inside the 2 MHz margin: the core (bw) does not grow onto it and its power is not counted."""
    drone = Src(f_center_hz=5.800e9, bw_hz=10e6, bin_dbm=NOISE_DBM + 15.0, t_on=21.0)
    # 5806.5-5826.5 MHz: 1.5 MHz hole after the drone (separate group), overlaps the margin.
    other = Src(f_center_hz=5.8165e9, bw_hz=20e6, bin_dbm=NOISE_DBM + 30.0, t_on=27.0)
    # Both are ideal flat plateaus (DJI video shape): the signature would rightly hand the lock to
    # the stronger one. This test is about the lock geometry alone.
    _det, late = _locked_run([drone, other], 32.0, dji_video=False)
    after = [d for d in late if d.t - T0 > 29.0]
    true_p = drone.total_dbm(make_grid())
    assert after and all(d.detected for d in after)
    for d in after:
        assert d.bw_hz < 11e6 and abs(d.f_center_hz - 5.8e9) < 0.5e6, d
        assert abs(d.p_dbm - true_p) < 1.5, (d.p_dbm, true_p)


def test_07_core_widening_is_bounded():
    """A wide emitter merging with the locked drone does not grow the core beyond lock_max_bw_hz."""
    drone = Src(f_center_hz=5.800e9, bw_hz=10e6, bin_dbm=NOISE_DBM + 15.0, t_on=21.0)
    wide = Src(f_center_hz=5.8302e9, bw_hz=50e6, bin_dbm=NOISE_DBM + 15.0, t_on=27.0)  # touches the drone
    det, late = _locked_run([drone, wide], 32.0)
    after = [d for d in late if d.t - T0 > 29.0]
    assert after and all(d.detected and d.bw_hz <= 40e6 + 1 for d in after), after
    lo, hi = det.locked_band_hz
    assert hi - lo <= 40e6 + 2 * 2e6 + 1


# ------------------------------------------------------------------ #10 NaN in the display / reference


def test_10_decimate_max_ignores_nan():
    freqs = make_grid()  # 1200 bins -> packets of 3
    row = np.full(freqs.size, -100.0)
    row[30], row[31] = np.nan, -60.0  # peak next to a NaN bin, same packet
    row[60:63] = np.nan  # a packet with no value at all
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # no "All-NaN slice" warning
        f_out, (r_out,) = decimate_max(freqs, [row], 200e3)
    assert f_out.size <= 512
    k = int(np.argmin(np.abs(f_out - freqs[31])))
    assert r_out[k] == -60.0
    j = int(np.argmin(np.abs(f_out - freqs[61])))
    assert np.isnan(r_out[j])
    assert np.count_nonzero(np.isnan(r_out)) == 1


def test_10_saved_reference_has_no_nan(tmp_path):
    """Bins missing in every learning frame: the reference written to disk is finite."""
    gen = FrameGen(seed=10)
    det = Detector(DetectorConfig(baseline_s=3.0))
    bad = np.zeros(gen.freqs.size, dtype=bool)
    bad[100:110] = True
    while det.state == "baseline":
        fr = gen.next()
        power = fr.power_dbm.copy()
        power[bad] = np.nan
        det.push(type(fr)(fr.t, fr.freqs_hz, power, fr.bin_hz, fr.rbw_hz, True))
    assert np.all(np.isfinite(det.reference.levels_db))
    det.reference.save(tmp_path / "ref.npz")
    assert np.all(np.isfinite(Reference.load(tmp_path / "ref.npz").levels_db))


# ------------------------------------------------------------------ #13 lone drone switching off


def test_13_lone_drone_switching_off_stays_primary_while_stale():
    drone = Src(f_center_hz=5.800e9, bw_hz=10e6, bin_dbm=NOISE_DBM + 12.0, t_on=21.0, t_off=27.0)
    det = Detector(DetectorConfig(baseline_s=20.0))
    gen = FrameGen(seed=11, emitters=[drone])
    gen.run(det, 27.0)
    assert [e.primary for e in det.last_emitters] == [True]
    stale_seen = False
    while gen.k / 8.0 < 32.0:
        if det.push(gen.next()) is not None:
            assert all(e.primary for e in det.last_emitters), det.last_emitters  # never "other"
            stale_seen |= any(e.stale for e in det.last_emitters)
    assert stale_seen and det.last_emitters == ()


# ------------------------------------------------------------------ #14.1 clock stepping back


JUMP_S = 600.0  # NTP step back of the frame clock (RsaSource stamps frames with time.time())


def _shifted(gen: FrameGen, after_s: float):
    """Frames of `gen`, with t stepped back by JUMP_S from `after_s` (seconds since T0) on."""
    while True:
        fr = gen.next()
        if fr.t - T0 >= after_s:
            fr = type(fr)(fr.t - JUMP_S, fr.freqs_hz, fr.power_dbm, fr.bin_hz, fr.rbw_hz, True)
        yield fr


def test_14_detector_resumes_after_clock_steps_back():
    drone = Src(f_center_hz=5.800e9, bw_hz=10e6, bin_dbm=NOISE_DBM + 12.0, t_on=21.0)
    det = Detector(DetectorConfig(baseline_s=20.0))
    out = []
    for fr in _shifted(FrameGen(seed=12, emitters=[drone]), 26.0):
        if fr.t - T0 > 30.0 - JUMP_S and fr.t < T0:
            break
        d = det.push(fr)
        if d is not None:
            out.append(d)
    after = [d for d in out if d.t < T0]
    assert len(after) >= 6  # evaluations resume within ~1 s, every period_s
    assert after[0].t - (T0 + 26.0 - JUMP_S) < 1.0
    assert all(d.detected for d in after) and len(det._window) <= 9


def test_14_pipeline_keeps_sending_after_clock_steps_back():
    args = build_parser().parse_args(["--source", "sim", "--baseline", "5", "--cal", "/nonexistent/c.json"])
    msgs: list[RsaMsg] = []
    pipe = Pipeline(args, msgs.append, None, lambda _s: None, time.time)
    for fr in _shifted(FrameGen(seed=13), 8.0):
        if fr.t < T0 and fr.t - (T0 - JUMP_S) > 12.0:
            break
        pipe.push(fr)
    after = [m.t for m in msgs if m.t < T0]
    assert len(after) >= 7  # heartbeat every 0.5 s right after the jump
    assert after[0] - (T0 + 8.0 - JUMP_S) < 0.2
    np.testing.assert_allclose(np.diff(after), 0.5, atol=1e-6)


# ------------------------------------------------------------------ #6 out-of-focus bins at slow rates


SLOW_SEG_S = 1.0 / 24.0  # 24 segments/s: 4 full sweeps/s, 1.7 full sweeps/s once locked
DRONE_58 = (5.800e9, 10e6, -60.0)
DRONE_24 = (2.440e9, 10e6, -40.0)


class _SlowRsa(FakeRsaDevice):
    """Fake RSA at 24 segments/s: drone at 5800 MHz from 6 s, second drone at 2440 MHz from 12 s."""

    def __init__(self) -> None:
        super().__init__((), seed=4)

    def now(self) -> float:
        return T0 + self.calls * SLOW_SEG_S

    def acquire(self, center_hz: float):
        t = self.now() - T0
        self.emitters = tuple(e for e, on in ((DRONE_58, t >= 6.0), (DRONE_24, t >= 12.0)) if on)
        return super().acquire(center_hz)


def test_06_second_drone_seen_outside_the_locked_band_at_slow_rates():
    devs: list[_SlowRsa] = []

    def factory():
        devs.append(_SlowRsa())
        return devs[-1]

    args = build_parser().parse_args(
        ["--source", "rsa", "--baseline", "4", "--max-seconds", "20", "--cal", "/nonexistent/c.json"]
    )
    msgs: list[RsaMsg] = []
    tel: list[dict] = []
    logs: list[str] = []
    clock = lambda: devs[-1].now() if devs else T0
    assert run(args, msgs, tel, clock=clock, device_factory=factory, log=logs.append) == 0
    assert any(s.startswith("Verrou de bande : ") for s in logs)
    late = [x for x in tel if x["t"] - T0 > 16.0]
    assert late
    for x in late:  # the contract stays on the locked drone, the other one is listed
        others = [e for e in x["emitters"] if not e["primary"]]
        assert any(abs(e["f_center_hz"] - 2.44e9) < 1e6 for e in others), x["emitters"]
    on = [m for m in msgs if m.t - T0 > 10.0]
    assert on and all(m.detected and abs(m.f_center_hz - 5.8e9) < 0.5e6 for m in on)
