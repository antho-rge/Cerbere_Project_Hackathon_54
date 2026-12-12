"""L6 — RSA306B backend on FakeRsaDevice (SPEC §7.8, §9.3)."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import numpy as np
import pytest

import pf.spectrum.rsa as rsa_mod
from pf.cli import rsa_check
from pf.config import BANDS_HZ
from pf.spectrum.rsa import FakeRsaDevice, RsaError, RsaSource, TekRsaDevice, segment_plan

VENDOR = Path("/home/nathan/hackdrone/vendor/tekrsa")


def _in_bands(f: np.ndarray) -> np.ndarray:
    m = np.zeros(f.shape, dtype=bool)
    for lo, hi in BANDS_HZ:
        m |= (f >= lo) & (f < hi)
    return m


def _integrated_dbm(frame, lo: float, hi: float) -> float:
    """Same formula as the detector (§7.6 step 7): 10·log10(Σ lin × bin_hz / rbw_hz)."""
    m = (frame.freqs_hz >= lo) & (frame.freqs_hz < hi)
    lin = 10.0 ** (frame.power_dbm[m].astype(np.float64) / 10.0)
    return float(10.0 * np.log10(np.sum(lin) * frame.bin_hz / frame.rbw_hz))


# ------------------------------------------------------------------ plan & grid


def test_default_plan():
    src = RsaSource(FakeRsaDevice())
    assert src.plan == (2.42e9, 2.46e9, 5.745e9, 5.785e9, 5.825e9, 5.865e9)
    assert segment_plan(BANDS_HZ, 40e6) == src.plan


def test_frame_grid():
    src = RsaSource(FakeRsaDevice())
    frames = [src.sweep(), src.sweep()]
    for fr in frames:
        f = fr.freqs_hz
        assert f.dtype == np.float64 and fr.power_dbm.dtype == np.float32
        assert f.shape == fr.power_dbm.shape == (1200,)
        assert np.all(np.diff(f) > 0)
        assert np.all(_in_bands(f))
        assert fr.calibrated is True and fr.overrange is False
        assert fr.bin_hz == pytest.approx(200e3)
        assert fr.rbw_hz == pytest.approx(100e3)
        # 200 kHz spacing inside each band, one jump between bands
        d = np.diff(f)
        steps = d[d < 1e9]
        assert np.allclose(steps, 200e3)
        assert np.sum(d >= 1e9) == 1
        assert np.all(np.isfinite(fr.power_dbm))
    assert np.array_equal(frames[0].freqs_hz, frames[1].freqs_hz)
    # noise floor per bin = noise per trace point (linear mean of equal levels)
    assert float(np.median(frames[0].power_dbm)) == pytest.approx(-105.0, abs=0.5)


def test_frames_iterator_and_close():
    dev = FakeRsaDevice()
    src = RsaSource(dev)
    it = src.frames()
    a, b = next(it), next(it)
    assert b.t >= a.t
    assert dev.calls == 12
    src.close()
    assert list(it) == []
    src.close()  # idempotent


# ------------------------------------------------------------------ power conservation


@pytest.mark.parametrize("noise_jitter_db", [0.0, 0.5])
def test_emitter_integrated_power(noise_jitter_db):
    dev = FakeRsaDevice([(5.800e9, 10e6, -60.0)], noise_jitter_db=noise_jitter_db, seed=3)
    fr = RsaSource(dev).sweep()
    p = _integrated_dbm(fr, 5.800e9 - 6e6, 5.800e9 + 6e6)
    assert p == pytest.approx(-60.0, abs=1.0)
    # emitter straddles the 5785/5825 segment boundary (5805 MHz): still conserved
    dev = FakeRsaDevice([(5.805e9, 10e6, -60.0)], noise_jitter_db=0.0)
    fr = RsaSource(dev).sweep()
    assert _integrated_dbm(fr, 5.805e9 - 6e6, 5.805e9 + 6e6) == pytest.approx(-60.0, abs=1.0)
    # and the peak is where the emitter is
    assert abs(fr.freqs_hz[np.argmax(fr.power_dbm)] - 5.805e9) <= 5e6


def test_power_conserved_with_other_bin_and_rbw():
    dev = FakeRsaDevice([(2.44e9, 20e6, -50.0)], noise_jitter_db=0.0)
    fr = RsaSource(dev, rbw_hz=300e3, bin_hz=500e3).sweep()
    assert fr.bin_hz == pytest.approx(500e3) and fr.rbw_hz == pytest.approx(300e3)
    assert _integrated_dbm(fr, 2.425e9, 2.455e9) == pytest.approx(-50.0, abs=0.5)


def test_actual_device_settings_are_used():
    class Dev(FakeRsaDevice):
        def configure(self, **kw):
            super().configure(**kw)
            self.actual_rbw_hz = 97_000.0

    fr = RsaSource(Dev()).sweep()
    assert fr.rbw_hz == 97_000.0


# ------------------------------------------------------------------ overrange & errors


def test_overrange_propagates():
    fr = RsaSource(FakeRsaDevice(overrange_centers=[5.825e9])).sweep()
    assert fr.overrange is True
    fr = RsaSource(FakeRsaDevice(overrange_centers=[1e9])).sweep()
    assert fr.overrange is False


def test_isolated_error_is_retried():
    dev = FakeRsaDevice(fail_at=[2])
    fr = RsaSource(dev).sweep()
    assert dev.calls == 7  # 6 segments + 1 retry
    assert fr.power_dbm.shape == (1200,)


def test_two_consecutive_errors_raise():
    dev = FakeRsaDevice(fail_at=[2, 3])
    with pytest.raises(RsaError, match="MHz"):
        RsaSource(dev).sweep()
    dev = FakeRsaDevice(fail_after=8)
    src = RsaSource(dev)
    src.sweep()
    with pytest.raises(RsaError):
        src.sweep()


def test_fake_is_deterministic():
    a = RsaSource(FakeRsaDevice([(2.44e9, 5e6, -70.0)], seed=7)).sweep()
    b = RsaSource(FakeRsaDevice([(2.44e9, 5e6, -70.0)], seed=7)).sweep()
    assert np.array_equal(a.power_dbm, b.power_dbm)


# ------------------------------------------------------------------ TekRsaDevice


def test_tek_missing_library_message(tmp_path):
    with pytest.raises(RsaError) as ei:
        TekRsaDevice(lib_dir=tmp_path)
    msg = str(ei.value)
    assert "libRSA_API.so" in msg and str(tmp_path) in msg and "INSTALL-passive-fusion.md" in msg
    (tmp_path / "libRSA_API.so").write_bytes(b"")
    with pytest.raises(RsaError, match="libcyusb_shared.so"):
        TekRsaDevice(lib_dir=tmp_path)


def test_tek_lib_dir_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PF_RSA_LIB_DIR", str(tmp_path))
    with pytest.raises(RsaError, match=str(tmp_path)):
        TekRsaDevice()


def _fake_rsa_api(
    ready_after: int = 0,
    status: int = 0,
    fail_connect: bool = False,
    settings: dict | None = None,
    raise_on: frozenset[str] = frozenset(),
):
    """A stand-in `rsa_api` module recording calls, to check the §7.8.1 sequence."""
    mod = types.ModuleType("rsa_api")
    calls: list[tuple] = []

    class RSAError(Exception):
        pass

    class RSA:
        def __init__(self, so_dir="/drivers/"):
            calls.append(("RSA", so_dir))
            self._waits = 0

        def __getattr__(self, name):
            def f(*a):
                calls.append((name, *a))
                if name in raise_on:
                    raise RSAError(f"{name} failed")

            return f

        def DEVICE_SearchAndConnect(self, verbose=False):
            calls.append(("DEVICE_SearchAndConnect",))
            if fail_connect:
                raise RSAError("No devices found")

        def DEVICE_GetInfo(self):
            return {"nomenclature": "RSA306B", "serialNum": "B0123", "apiVersion": "1.0.0014", "fwVersion": "x"}

        def SPECTRUM_GetSettings(self):
            return settings if settings is not None else {"actualFreqStepSize": 50e3, "actualRBW": 101e3}

        def SPECTRUM_WaitForTraceReady(self, timeout_msec):
            calls.append(("SPECTRUM_WaitForTraceReady", timeout_msec))
            self._waits += 1
            return self._waits > ready_after

        def SPECTRUM_GetTrace(self, trace, n):
            calls.append(("SPECTRUM_GetTrace", trace, n))
            return np.full(n, -100.0), n

        def SPECTRUM_GetTraceInfo(self):
            return {"timestamp": 0, "acqDataStatus": status}

    mod.RSA = RSA
    mod.RSAError = RSAError
    return mod, calls


@pytest.fixture
def fake_libdir(tmp_path):
    for name in ("libRSA_API.so", "libcyusb_shared.so"):
        (tmp_path / name).write_bytes(b"")
    return tmp_path


def test_tek_sequence_with_stub_wrapper(fake_libdir, monkeypatch):
    mod, calls = _fake_rsa_api(ready_after=2, status=1)
    monkeypatch.setitem(sys.modules, "rsa_api", mod)
    dev = TekRsaDevice(lib_dir=fake_libdir)
    src = RsaSource(dev)
    assert src.info["model"] == "RSA306B"
    assert calls[0] == ("RSA", str(fake_libdir) + "/")
    names = [c[0] for c in calls]
    assert names[1:3] == ["DEVICE_SearchAndConnect", "CONFIG_Preset"]
    assert ("SPECTRUM_SetSettings", 40e6, 100e3, False, 100e3, 801, "Kaiser", "dBm") in calls
    assert ("SPECTRUM_SetTraceType", "Trace1", True, "AverageVRMS") in calls
    calls.clear()
    fr = src.sweep()
    assert fr.rbw_hz == 101e3 and fr.overrange is True
    names = [c[0] for c in calls]
    assert names[:5] == [
        "DEVICE_Stop", "CONFIG_SetCenterFreq", "DEVICE_Run", "SPECTRUM_AcquireTrace", "SPECTRUM_WaitForTraceReady",
    ]
    assert calls[1] == ("CONFIG_SetCenterFreq", 2.42e9)
    assert ("SPECTRUM_WaitForTraceReady", 50) in calls
    src.close()
    assert [c[0] for c in calls[-2:]] == ["DEVICE_Stop", "DEVICE_Disconnect"]


def test_tek_wait_timeout_and_connect_errors(fake_libdir, monkeypatch):
    mod, _ = _fake_rsa_api(ready_after=10**9)
    monkeypatch.setitem(sys.modules, "rsa_api", mod)
    monkeypatch.setattr(rsa_mod, "WAIT_TOTAL_S", 0.05)
    dev = TekRsaDevice(lib_dir=fake_libdir)
    dev.connect()
    dev.configure(span_hz=40e6, rbw_hz=100e3, trace_points=801, ref_level_dbm=-30)
    with pytest.raises(RsaError, match="non prête"):
        dev.acquire(2.42e9)
    mod, _ = _fake_rsa_api(fail_connect=True)
    monkeypatch.setitem(sys.modules, "rsa_api", mod)
    with pytest.raises(RsaError, match="lsusb"):
        TekRsaDevice(lib_dir=fake_libdir).connect()
    with pytest.raises(RsaError, match="non connecté"):
        TekRsaDevice(lib_dir=fake_libdir).acquire(2.42e9)


def test_tek_missing_python_module(fake_libdir, monkeypatch):
    monkeypatch.setitem(sys.modules, "rsa_api", None)  # makes `import rsa_api` raise ImportError
    with pytest.raises(RsaError, match="--extra rsa"):
        TekRsaDevice(lib_dir=fake_libdir).connect()


@pytest.mark.skipif(
    not (VENDOR / "libRSA_API.so").is_file() or importlib.util.find_spec("rsa_api") is None,
    reason="bibliothèque Tektronix absente ou extra `rsa` non synchronisé",
)
def test_vendor_library_loads():
    import rsa_api

    lib = rsa_api.RSA(so_dir=str(VENDOR) + "/")  # load only, never DEVICE_SearchAndConnect
    assert lib.rsa is not None and lib.usb_api is not None


# ------------------------------------------------------------------ pf-rsa-check


def test_rsa_check_fake(capsys):
    assert rsa_check.main(["--fake"]) == 0
    out = capsys.readouterr().out
    assert "balayages/s" in out and "Plancher" in out and "Saturation : non" in out
    assert "5800" in out or "5801" in out or "5799" in out


def test_rsa_check_missing_lib(tmp_path, capsys):
    assert rsa_check.main(["--lib-dir", str(tmp_path), "--sweeps", "2"]) == 2
    err = capsys.readouterr().err
    assert "libRSA_API.so" in err and "RUNBOOK" in err and "Traceback" not in err


def test_rsa_check_device_failure(monkeypatch, capsys):
    class Broken(FakeRsaDevice):
        def acquire(self, center_hz):
            raise RuntimeError("boom")

    monkeypatch.setattr(rsa_check, "FakeRsaDevice", lambda *a, **k: Broken())
    assert rsa_check.main(["--fake", "--sweeps", "1"]) == 2
    assert "boom" in capsys.readouterr().err


# ------------------------------------------------------------------ review fixes (R2)


def test_non_finite_trace_points_give_finite_frame():
    """Review #4: a NaN/Inf trace point must not reach the frame (np.maximum lets NaN through)."""

    class Dev(FakeRsaDevice):
        def acquire(self, center_hz):
            trace, ovr = super().acquire(center_hz)
            trace[10] = np.nan
            trace[20:24] = np.nan  # a whole bin of invalid points
            trace[30] = np.inf
            trace[40] = -np.inf
            return trace, ovr

    fr = RsaSource(Dev(noise_jitter_db=0.0)).sweep()
    assert np.all(np.isfinite(fr.power_dbm))
    # a bin with one bad point keeps the level of its valid points
    assert float(fr.power_dbm[2]) == pytest.approx(-105.0, abs=0.01)


def test_tek_uses_effective_trace_length(fake_libdir, monkeypatch):
    """Review #6: the device may adjust traceLength; acquire must use the effective one."""
    settings = {"actualFreqStepSize": 40e3, "actualRBW": 100e3, "traceLength": 1001}
    mod, calls = _fake_rsa_api(settings=settings)
    monkeypatch.setitem(sys.modules, "rsa_api", mod)
    src = RsaSource(TekRsaDevice(lib_dir=fake_libdir))  # requests 801 points
    fr = src.sweep()
    assert ("SPECTRUM_GetTrace", "Trace1", 1001) in calls
    assert fr.power_dbm.shape == (1200,) and fr.bin_hz == pytest.approx(200e3)
    assert np.allclose(np.diff(fr.freqs_hz)[np.diff(fr.freqs_hz) < 1e9], 200e3)


def test_tek_close_disconnects_even_if_stop_fails(fake_libdir, monkeypatch):
    mod, calls = _fake_rsa_api(raise_on=frozenset({"DEVICE_Stop"}))
    monkeypatch.setitem(sys.modules, "rsa_api", mod)
    dev = TekRsaDevice(lib_dir=fake_libdir)
    dev.connect()
    dev.close()
    assert [c[0] for c in calls[-2:]] == ["DEVICE_Stop", "DEVICE_Disconnect"]


def test_tek_connect_disconnects_if_preset_fails(fake_libdir, monkeypatch):
    mod, calls = _fake_rsa_api(raise_on=frozenset({"CONFIG_Preset"}))
    monkeypatch.setitem(sys.modules, "rsa_api", mod)
    dev = TekRsaDevice(lib_dir=fake_libdir)
    with pytest.raises(RsaError, match="CONFIG_Preset"):
        dev.connect()
    assert "DEVICE_Disconnect" in [c[0] for c in calls]
    with pytest.raises(RsaError, match="non connecté"):
        dev.acquire(2.42e9)


def test_source_closes_device_if_configure_fails(fake_libdir, monkeypatch):
    mod, calls = _fake_rsa_api(raise_on=frozenset({"SPECTRUM_SetSettings"}))
    monkeypatch.setitem(sys.modules, "rsa_api", mod)
    with pytest.raises(RsaError, match="configure"):
        RsaSource(TekRsaDevice(lib_dir=fake_libdir))
    assert "DEVICE_Disconnect" in [c[0] for c in calls]


def test_source_closes_device_if_grid_validation_fails():
    class Dev(FakeRsaDevice):
        closed = 0

        def close(self):
            self.closed += 1
            super().close()

    dev = Dev()
    with pytest.raises(RsaError, match="bin_hz"):
        RsaSource(dev, bin_hz=100e6)
    assert dev.closed == 1


@pytest.mark.parametrize(
    "bands",
    [
        ((2.400e9, 2.435e9), (2.425e9, 2.480e9)),  # overlapping
        ((2.400e9, 2.420e9), (2.420e9, 2.480e9)),  # adjacent
        ((2.400e9, 2.420e9), (2.421e9, 2.480e9)),  # gap narrower than a segment
    ],
)
def test_overlapping_bands_no_duplicate_bins(bands):
    """Review #11: no duplicate frequency, no double-counted power in the overlap."""
    dev = FakeRsaDevice([(2.4305e9, 10e6, -60.0)], noise_jitter_db=0.0)
    fr = RsaSource(dev, bands_hz=bands).sweep()
    assert np.all(np.diff(fr.freqs_hz) > 0)
    assert _integrated_dbm(fr, 2.4305e9 - 6e6, 2.4305e9 + 6e6) == pytest.approx(-60.0, abs=0.5)


def test_segment_plan_merges_overlapping_bands():
    assert segment_plan([(2.400e9, 2.435e9), (2.425e9, 2.480e9)], 40e6) == (2.42e9, 2.46e9)
    assert segment_plan([(2.425e9, 2.480e9), (2.400e9, 2.435e9)], 40e6) == (2.42e9, 2.46e9)
    # custom segment step: segments start every `step_hz`
    assert segment_plan([(2.4e9, 2.48e9)], 40e6, step_hz=30e6) == (2.42e9, 2.45e9, 2.48e9)


def test_step_not_dividing_span_leaves_no_gap():
    """Review #11: when actualFreqStepSize does not divide span_hz the ragged tail of each
    segment is dropped; segments must then be stepped by the covered width, not span_hz."""
    step = 40e6 / 799  # 799 points per span: 199 bins of 4 points, 3 points dropped
    dev = FakeRsaDevice([(5.805e9, 10e6, -60.0)], noise_jitter_db=0.0, step_hz=step)
    src = RsaSource(dev)
    fr = src.sweep()
    d = np.diff(fr.freqs_hz)
    assert np.all(d > 0)
    assert np.allclose(d[d < 1e9], fr.bin_hz)
    for lo, hi in BANDS_HZ:  # bands still fully covered
        m = (fr.freqs_hz >= lo) & (fr.freqs_hz < hi)
        assert fr.freqs_hz[m][0] - lo < fr.bin_hz and hi - fr.freqs_hz[m][-1] < fr.bin_hz
    # emitter on a segment boundary still conserved
    assert _integrated_dbm(fr, 5.805e9 - 6e6, 5.805e9 + 6e6) == pytest.approx(-60.0, abs=0.5)


@pytest.mark.parametrize("bw", [0.0, -1e6, float("nan")])
def test_fake_rejects_non_positive_emitter_width(bw):
    with pytest.raises(ValueError, match="largeur"):
        FakeRsaDevice([(2.44e9, bw, -60.0)])


def test_tek_reports_unlocked_reference_and_lost_data_once(fake_libdir, monkeypatch, caplog):
    """Review #22: acqDataStatus bit 2 (reference unlocked) and 32 (data lost) are counted
    and reported once each, without raising."""
    mod, _ = _fake_rsa_api(status=2 | 32)
    monkeypatch.setitem(sys.modules, "rsa_api", mod)
    dev = TekRsaDevice(lib_dir=fake_libdir)
    dev.connect()
    dev.configure(span_hz=40e6, rbw_hz=100e3, trace_points=801, ref_level_dbm=-30)
    with caplog.at_level("WARNING", logger="pf.spectrum.rsa"):
        for _ in range(3):
            trace, ovr = dev.acquire(2.42e9)
            assert ovr is False and trace.shape == (801,)
    assert dev.ref_unlocked_count == 3 and dev.data_lost_count == 3
    msgs = [r.getMessage() for r in caplog.records]
    assert sum("référence" in m for m in msgs) == 1
    assert sum("perdues" in m for m in msgs) == 1
