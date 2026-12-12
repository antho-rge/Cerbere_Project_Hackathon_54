import json
import time
from itertools import islice

import numpy as np
import pytest

from pf.scenario import SCENARIOS
from pf.spectrum.base import SpectrumFrame
from pf.spectrum.replay import FrameRecorder, ReplaySource
from pf.spectrum.sim import SimSource


def record(path, n=50, meta=None):
    frames = list(islice(SimSource(SCENARIOS["demo"], t0=1000.0, seed=7).frames(), n))
    rec = FrameRecorder(path, meta=meta)
    for f in frames:
        rec.write(f)
    rec.close()
    return frames


def test_record_50_then_replay_identical(tmp_path):
    path = tmp_path / "spectra.npz"
    frames = record(path, meta={"backend": "sim", "scenario": "demo"})
    src = ReplaySource(path)
    out = list(src.frames())
    assert len(out) == 50
    for a, b in zip(frames, out, strict=True):
        assert a.t == b.t
        assert np.array_equal(a.freqs_hz, b.freqs_hz)
        assert np.array_equal(a.power_dbm, b.power_dbm)
        assert b.power_dbm.dtype == np.float32 and b.freqs_hz.dtype == np.float64
        assert (b.bin_hz, b.rbw_hz, b.calibrated, b.overrange) == (
            a.bin_hz,
            a.rbw_hz,
            a.calibrated,
            a.overrange,
        )
    assert src.name == "replay"
    assert src.meta["backend"] == "sim" and src.meta["scenario"] == "demo"
    assert src.meta["bin_hz"] == 200e3 and src.meta["rbw_hz"] == 200e3 and src.meta["calibrated"] is True


def test_file_format(tmp_path):
    path = tmp_path / "spectra.npz"
    record(path, n=10)
    with np.load(path) as z:
        assert z["freqs_hz"].shape == (1200,) and z["freqs_hz"].dtype == np.float64
        assert z["power_dbm"].shape == (10, 1200) and z["power_dbm"].dtype == np.float32
        assert z["t"].shape == (10,) and z["t"].dtype == np.float64
        meta = json.loads(str(z["meta"]))
    assert set(meta) >= {"bin_hz", "rbw_hz", "calibrated", "backend"}
    assert not list(tmp_path.glob("*.tmp"))


def test_overrange_and_uncalibrated_roundtrip(tmp_path):
    f = np.array([1e9, 1.0002e9])
    frames = [
        SpectrumFrame(
            t=float(i),
            freqs_hz=f,
            power_dbm=np.array([i, -i], np.float32),
            bin_hz=200e3,
            rbw_hz=100e3,
            calibrated=False,
            overrange=(i == 1),
        )
        for i in range(3)
    ]
    path = tmp_path / "r.npz"
    with FrameRecorder(path, meta={"backend": "hackrf"}) as rec:
        for fr in frames:
            rec.write(fr)
    out = list(ReplaySource(path).frames())
    assert [o.overrange for o in out] == [False, True, False]
    assert all(o.rbw_hz == 100e3 and not o.calibrated for o in out)


def test_buffering_and_periodic_flush(tmp_path):
    path = tmp_path / "r.npz"
    frames = list(islice(SimSource(SCENARIOS["hover"], t0=0.0).frames(), 4))
    rec = FrameRecorder(path)
    rec.write(frames[0])
    assert not path.exists()  # buffered, nothing on disk before 60 s
    rec.flush_period_s = 0.0
    rec.write(frames[1])
    assert len(ReplaySource(path).t) == 2
    rec.flush_period_s = 60.0
    rec.write(frames[2])
    rec.write(frames[3])
    assert len(ReplaySource(path).t) == 2
    rec.close()
    rec.close()  # idempotent
    assert len(ReplaySource(path).t) == 4


def test_close_without_frames_writes_nothing(tmp_path):
    path = tmp_path / "r.npz"
    FrameRecorder(path).close()
    assert not path.exists()


def test_grid_change_rejected(tmp_path):
    rec = FrameRecorder(tmp_path / "r.npz")
    a = SpectrumFrame(0.0, np.array([1.0, 2.0]), np.zeros(2, np.float32), 1.0, 1.0, True)
    b = SpectrumFrame(1.0, np.array([1.0, 3.0]), np.zeros(2, np.float32), 1.0, 1.0, True)
    rec.write(a)
    with pytest.raises(ValueError):
        rec.write(b)


def _ramp(path, ts):
    f = np.array([1e9, 1.0002e9])
    with FrameRecorder(path, meta={"backend": "sim"}) as rec:
        for t in ts:
            rec.write(SpectrumFrame(t, f, np.full(2, t, np.float32), 200e3, 200e3, True))


def test_loop_keeps_time_increasing(tmp_path):
    path = tmp_path / "r.npz"
    _ramp(path, [10.0, 10.5, 11.0])
    out = list(islice(ReplaySource(path, loop=True).frames(), 7))
    assert [o.t for o in out] == [10.0, 10.5, 11.0, 11.5, 12.0, 12.5, 13.0]
    assert [float(o.power_dbm[0]) for o in out] == [10.0, 10.5, 11.0, 10.0, 10.5, 11.0, 10.0]
    assert len(list(ReplaySource(path).frames())) == 3


def test_realtime_respects_gaps(tmp_path):
    path = tmp_path / "r.npz"
    _ramp(path, [0.0, 0.1, 0.3])
    start = time.monotonic()
    list(ReplaySource(path, realtime=True).frames())
    assert time.monotonic() - start >= 0.29
    start = time.monotonic()
    list(ReplaySource(path).frames())
    assert time.monotonic() - start < 0.1


def test_replay_close_stops(tmp_path):
    path = tmp_path / "r.npz"
    _ramp(path, [0.0, 1.0])
    src = ReplaySource(path, loop=True)
    it = src.frames()
    next(it)
    src.close()
    assert list(it) == []
