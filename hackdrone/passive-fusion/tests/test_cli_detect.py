"""pf-detect wiring (SPEC §7.14, §5.2, §5.3; acceptance criteria L9 in §9.3)."""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from pf import calibration
from pf.cli import detect
from pf.cli.detect import build_parser, decimate_max, main, parse_bands, run
from pf.contract import RsaMsg, UdpReceiver, decode, decode_datagram, encode
from pf.detect.detector import Reference
from pf.model import DEFAULT_MODELS
from pf.scenario import SCENARIOS
from pf.spectrum.rsa import FakeRsaDevice, RsaError

T0 = 1_797_000_000.0
DEMO = SCENARIOS["demo"]
FIXTURES = Path(__file__).parent / "fixtures"
SPECTRUM_KEYS = [
    "src", "t", "backend", "state", "baseline_progress", "calibrated", "overrange",
    "f_hz", "p_dbm", "ref_dbm", "band_hz", "kind", "excess_db", "signature", "emitters",
    "bin_hz", "rbw_hz", "sweep_hz", "grid_bands_hz", "listen_hz", "locked_band_hz", "control_port",
    "full_spectrum", "full_spectrum_supported", "receiver_bounds_hz",
]  # fmt: skip


def _args(*extra: str, cal: Path | None = None):
    argv = ["--source", "sim", "--scenario", "demo", "--no-realtime", "--t0", str(T0), *extra]
    if "--cal" not in extra:
        argv += ["--cal", str(cal if cal is not None else "/nonexistent/calibration.json")]
    return build_parser().parse_args(argv)


def _run(*extra: str, cal: Path | None = None, sink=None):
    msgs = sink if sink is not None else []
    tel: list[dict] = []
    logs: list[str] = []
    rc = run(_args(*extra, cal=cal), msgs, tel, log=logs.append)
    return rc, msgs, tel, logs


@pytest.fixture(scope="module")
def demo_run():
    return _run("--baseline", "8", "--max-seconds", "130")


# --------------------------------------------------------------------------- main criteria


def test_demo_messages_valid_and_spaced(demo_run):
    rc, msgs, _, _ = demo_run
    assert rc == 0
    assert len(msgs) >= 255
    for m in msgs:
        assert isinstance(m, RsaMsg)
        line = encode(m)
        assert decode(line) is not None
        assert list(json.loads(line)) == [
            "src", "t", "detected", "f_center_hz", "bw_hz", "p_dbm", "range_m", "range_sigma_m",
        ]  # fmt: skip
        if not m.detected:
            assert (m.f_center_hz, m.bw_hz, m.p_dbm, m.range_m, m.range_sigma_m) == (None,) * 5
    t = np.array([m.t for m in msgs])
    assert t[0] == pytest.approx(T0)
    np.testing.assert_allclose(np.diff(t), 0.5, atol=1e-6)
    assert t[-1] - t[0] <= 130.0 + 1e-6


def test_demo_detection_quality(demo_run):
    _, msgs, _, _ = demo_run
    before = [m for m in msgs if m.t < T0 + DEMO.t_on_s]
    assert before and not any(m.detected for m in before)
    during = [m for m in msgs if T0 + DEMO.t_on_s + 3 <= m.t <= T0 + DEMO.t_off_s]
    assert sum(m.detected for m in during) >= 0.9 * len(during)
    measured = [m for m in msgs if m.detected and m.f_center_hz is not None]
    assert len(measured) > 100
    err = np.abs(np.array([m.f_center_hz for m in measured]) - 5.800e9)
    assert np.median(err) < 1e6
    assert np.mean(err < 1e6) >= 0.9  # weak edges (≈ 200 m) can shift the centroid, see NOTES.md
    for m in measured:
        assert m.range_m is not None and m.range_m > 0
        assert m.range_sigma_m is not None and m.range_sigma_m > 0
    # Range follows the default 5g8 model (no calibration file).
    m = measured[len(measured) // 2]
    assert (m.range_m, m.range_sigma_m) == DEFAULT_MODELS["5g8"].range_from_power(m.p_dbm)


def test_demo_telemetry(demo_run):
    _, msgs, tel, _ = demo_run
    assert len(tel) == len(msgs)  # one per message: ≤ 2 per second of frame time
    ts = np.array([x["t"] for x in tel])
    assert np.all(np.diff(ts) >= 0.5 - 1e-3)
    for x in tel:
        assert list(x) == SPECTRUM_KEYS
        assert x["src"] == "rsa_spectrum" and x["backend"] == "sim"
        assert x["state"] in ("baseline", "armed")
        assert 2 <= len(x["f_hz"]) <= 512
        assert len(x["p_dbm"]) == len(x["f_hz"])
        assert all(round(v, 1) == v for v in x["p_dbm"] if v is not None)
        if x["ref_dbm"] is not None:
            assert len(x["ref_dbm"]) == len(x["f_hz"])
        json.dumps(x, allow_nan=False)
    assert tel[0]["state"] == "baseline" and tel[0]["ref_dbm"] is None
    assert tel[-1]["state"] == "armed" and tel[-1]["baseline_progress"] == 1.0
    det = [x for x in tel if x["band_hz"] is not None]
    assert det
    lo, hi = det[len(det) // 2]["band_hz"]
    assert lo < 5.800e9 < hi
    assert det[0]["kind"] in ("continuous", "bursty") and det[0]["excess_db"] > 0
    assert all(x["band_hz"] is None and x["kind"] is None for x in tel if x["t"] < T0 + DEMO.t_on_s)


def test_demo_state_lines(demo_run):
    *_, logs = demo_run
    assert logs[0] == "Référence : 0/8 s"
    assert "Référence : 8/8 s" in logs
    assert "RAS" in logs
    drone = [line for line in logs if line.startswith("DRONE ")]
    assert drone
    assert "5800," in drone[0] and " MHz, " in drone[0] and " dBm, ≈ " in drone[0] and drone[0].endswith(" m")
    assert "−" in drone[0]  # real minus sign
    assert len(logs) < 60  # only on state changes


# --------------------------------------------------------------------------- reference


def test_save_ref_then_ref_skips_learning(tmp_path):
    ref_path = tmp_path / "runs" / "reference.npz"
    rc, _, tel, logs = _run("--baseline", "8", "--max-seconds", "9", "--save-ref", str(ref_path))
    assert rc == 0 and ref_path.exists()
    assert any("Référence enregistrée" in line for line in logs)
    ref = Reference.load(ref_path)
    assert ref.meta["backend"] == "sim" and ref.meta["calibrated"] is True
    assert ref.levels_db.shape == (2, ref.freqs_hz.size)

    rc, msgs, tel, logs = _run("--ref", str(ref_path), "--max-seconds", "20")
    assert rc == 0
    assert all(x["state"] == "armed" and x["ref_dbm"] is not None for x in tel)
    assert not any(line.startswith("Référence :") for line in logs)
    assert any("Référence chargée" in line for line in logs)
    # The drone (on at 10 s) is detected without any learning phase.
    assert any(m.detected and m.f_center_hz is not None for m in msgs)


def test_record_then_replay_same_detections(tmp_path):
    rec = tmp_path / "spectra.npz"
    rc, msgs, _, _ = _run("--baseline", "5", "--max-seconds", "25", "--record", str(rec))
    assert rc == 0 and rec.exists()
    argv = [
        "--source", "replay", "--replay-file", str(rec), "--no-realtime", "--baseline", "5",
        "--cal", "/nonexistent/calibration.json",
    ]  # fmt: skip
    replayed: list[RsaMsg] = []
    tel: list[dict] = []
    assert run(build_parser().parse_args(argv), replayed, tel, log=lambda _s: None) == 0
    assert replayed == msgs
    assert any(m.detected for m in msgs)
    assert tel[0]["backend"] == "replay"


def test_bad_replay_file_exit_2(tmp_path):
    argv = ["--source", "replay", "--replay-file", str(tmp_path / "missing.npz"), "--no-realtime"]
    logs: list[str] = []
    assert run(build_parser().parse_args(argv), [], [], log=logs.append) == 2
    assert logs[-1].startswith("ÉCHEC")


# --------------------------------------------------------------------------- calibration reload


class _CalChangingSink(list):
    """Rewrites the calibration file once, after `at` messages."""

    def __init__(self, path: Path, at: int) -> None:
        super().__init__()
        self.path = path
        self.at = at
        self.changed_at: float | None = None

    def append(self, msg) -> None:
        super().append(msg)
        if len(self) == self.at:
            self.path.write_text(
                json.dumps({"version": 1, "bands": {"5g8": {"p0_dbm": -50.0, "n": 2.5, "sigma_db": 4.0}}})
            )
            self.changed_at = msg.t


def test_calibration_change_mid_run(tmp_path):
    cal = tmp_path / "calibration.json"
    calibration.reset(cal)  # {"bands": {}} -> default models
    sink = _CalChangingSink(cal, at=100)  # t = 49.5 s, drone detected
    rc, msgs, _, _ = _run("--baseline", "8", "--max-seconds", "70", cal=cal, sink=sink)
    assert rc == 0 and sink.changed_at is not None
    new_model = calibration.load(cal)["5g8"]
    assert new_model.p0_dbm == -50.0
    old = [m for m in msgs if m.t <= sink.changed_at and m.p_dbm is not None]
    new = [m for m in msgs if m.t > sink.changed_at and m.p_dbm is not None]
    assert old and new
    for m in old:
        assert (m.range_m, m.range_sigma_m) == DEFAULT_MODELS["5g8"].range_from_power(m.p_dbm)
    for m in new:
        assert (m.range_m, m.range_sigma_m) == new_model.range_from_power(m.p_dbm)


# --------------------------------------------------------------------------- RSA


def test_fake_rsa_through_main_and_udp(free_udp_port):
    rx = UdpReceiver("127.0.0.1", free_udp_port)
    tel_rx = UdpReceiver("127.0.0.1", 0)
    try:
        rc = main([
            "--source", "rsa", "--fake-rsa", "--baseline", "0.3", "--max-seconds", "1.2",
            "--port", str(rx.port), "--telemetry-port", str(tel_rx.port),
            "--cal", "/nonexistent/calibration.json",
        ])  # fmt: skip
        assert rc == 0
        msgs = []
        # main() has returned: every datagram is already queued on the loopback sockets
        while (got := rx.recv(0.05)) is not None:
            ok, bad = decode_datagram(got[0])
            assert bad == 0
            msgs += ok
        tel = []
        while (got := tel_rx.recv(0.05)) is not None:
            tel.append(json.loads(got[0]))
    finally:
        rx.close()
        tel_rx.close()
    assert len(msgs) >= 2 and all(isinstance(m, RsaMsg) for m in msgs)
    assert tel and tel[0]["backend"] == "rsa" and tel[0]["src"] == "rsa_spectrum"
    assert len(tel[-1]["f_hz"]) <= 512


def test_rsa_reconnect_gives_up_after_5_attempts():
    sleeps: list[float] = []
    logs: list[str] = []
    made: list[FakeRsaDevice] = []

    def factory():
        dev = FakeRsaDevice(fail_after=0)  # connects, but every acquisition fails
        made.append(dev)
        return dev

    args = build_parser().parse_args(["--source", "rsa", "--cal", "/nonexistent/calibration.json"])
    rc = run(args, [], [], sleep=sleeps.append, device_factory=factory, log=logs.append)
    assert rc == 2
    assert sleeps == [2.0] * 5
    assert len(made) == 6  # first connection + 5 reconnections, each a fresh device
    assert logs[-1].startswith("ÉCHEC") and "pf-rsa-check" in logs[-1]


def test_rsa_reconnect_recovers():
    sleeps: list[float] = []
    calls = {"n": 0}

    def factory():
        calls["n"] += 1
        if calls["n"] <= 3:
            raise RsaError("câble débranché (simulé)")
        return FakeRsaDevice(((5.8e9, 10e6, -60.0),))

    args = build_parser().parse_args(
        ["--source", "rsa", "--max-seconds", "0.6", "--baseline", "0.2", "--cal", "/nonexistent/c.json"]
    )
    msgs: list[RsaMsg] = []
    rc = run(args, msgs, None, sleep=sleeps.append, device_factory=factory, log=lambda _s: None)
    assert rc == 0
    assert sleeps == [2.0] * 3
    assert msgs and msgs[0].detected is False


# --------------------------------------------------------------------------- hackrf


def test_hackrf_source_with_injected_lines(monkeypatch):
    from pf.spectrum import hackrf

    lines = (FIXTURES / "hackrf_sweep_sample.csv").read_text().splitlines()
    real = hackrf.HackrfSweepSource
    ticks = iter(np.arange(100) * 0.25)
    monkeypatch.setattr(
        hackrf,
        "HackrfSweepSource",
        lambda **kw: real(**kw, lines=lines, clock=lambda: T0 + float(next(ticks))),
    )
    args = build_parser().parse_args(["--source", "hackrf", "--cal", "/nonexistent/c.json"])
    msgs: list[RsaMsg] = []
    tel: list[dict] = []
    assert run(args, msgs, tel, log=lambda _s: None) == 0
    assert msgs and tel
    assert tel[0]["backend"] == "hackrf" and tel[0]["calibrated"] is False


# --------------------------------------------------------------------------- helpers


def test_parse_bands():
    assert parse_bands("5725:5885,2400:2480") == ((2.4e9, 2.48e9), (5.725e9, 5.885e9))
    with pytest.raises(argparse.ArgumentTypeError):
        parse_bands("2480:2400")
    args = build_parser().parse_args(["--ignore", "2400:2480"])
    assert args.ignore == ((2.4e9, 2.48e9),)


def test_decimate_max_by_band():
    f = np.concatenate([2.4e9 + 1e5 + np.arange(400) * 2e5, 5.725e9 + 1e5 + np.arange(800) * 2e5])
    p = np.full(f.size, -100.0)
    p[123] = -40.0
    fo, (po,) = decimate_max(f, [p], 2e5)
    assert len(fo) <= 512 and len(po) == len(fo)
    assert po.max() == -40.0
    assert np.all(np.diff(fo) > 0)
    # No packet straddles the gap between bands.
    assert not np.any((fo > 2.48e9) & (fo < 5.725e9))
    small_f, (_small_p,) = decimate_max(f[:100], [p[:100]], 2e5)
    np.testing.assert_array_equal(small_f, f[:100])


def test_bands_option_restricts_sim_grid():
    rc, _, tel, _ = _run("--baseline", "2", "--max-seconds", "3", "--bands", "5725:5885")
    assert rc == 0
    assert min(tel[-1]["f_hz"]) > 5.7e9


def test_bands_outside_sim_grid_fail_clearly():
    """Review #12: --source sim --bands 5150:5250 gives an empty grid -> clear error, exit 2."""
    rc, msgs, _, logs = _run("--baseline", "2", "--max-seconds", "3", "--bands", "5150:5250")
    assert rc == 2
    assert msgs == []
    assert any("aucune case dans --bands pour cette source" in s for s in logs), logs


def test_restrict_cache_follows_grid_content_not_identity():
    """Review #12: the mask cache must not be keyed on id(): same array object, new values."""
    from pf.spectrum.base import SpectrumFrame

    bands = ((5.725e9, 5.885e9),)
    f = np.concatenate([2.4e9 + np.arange(10) * 1e6, 5.73e9 + np.arange(10) * 1e6])
    p = np.zeros(f.size)
    frame = SpectrumFrame(t=0.0, freqs_hz=f, power_dbm=p, bin_hz=1e6, rbw_hz=1e6, calibrated=True)
    cache: dict = {}
    r1 = detect._restrict(frame, bands, cache)
    assert r1.freqs_hz.size == 10
    f[:] = 5.73e9 + np.arange(20) * 1e6  # same object, the whole grid now in the band
    r2 = detect._restrict(frame, bands, cache)
    np.testing.assert_array_equal(r2.freqs_hz, f)
    assert r2.power_dbm.size == 20


def test_decimate_max_more_bands_than_points_terminates():
    """Review #13: more separate bands than max_points must not loop forever."""
    import threading

    f = 2.4e9 + np.arange(40) * 10e6  # 40 single-bin bands (10 MHz gaps, 1 MHz bins)
    p = np.arange(40, dtype=np.float64)
    result: list = []
    th = threading.Thread(target=lambda: result.append(decimate_max(f, [p], 1e6, max_points=8)), daemon=True)
    th.start()
    th.join(5)
    assert not th.is_alive(), "decimate_max loops forever"
    fo, (po,) = result[0]
    assert 0 < len(fo) <= 8 and len(po) == len(fo)
    assert po.max() == 39.0


def test_telemetry_non_finite_fields_become_null():
    """Review #13: no NaN/Inf may reach send_raw(allow_nan=False); every number is finite or null."""
    from pf.detect.detector import Detection
    from pf.spectrum.base import SpectrumFrame

    args = _args("--baseline", "2")
    pipe = detect.Pipeline(args, lambda _m: None, None, lambda _s: None, lambda: 0.0)
    pipe.detector.baseline_progress = math.nan
    f = 5.73e9 + np.arange(8) * 1e6
    f[3] = math.nan
    frame = SpectrumFrame(t=1.0, freqs_hz=f, power_dbm=np.full(8, -80.0), bin_hz=1e6, rbw_hz=1e6,
                          calibrated=True)  # fmt: skip
    det = Detection(t=1.0, detected=True, f_center_hz=math.inf, bw_hz=math.nan, p_dbm=-50.0,
                    kind="continuous", excess_db=math.nan)  # fmt: skip
    tel = pipe._telemetry(math.inf, frame, det)
    text = json.dumps(tel, allow_nan=False)  # raises on NaN/Inf
    back = json.loads(text)
    assert back["t"] is None and back["excess_db"] is None and back["band_hz"] is None
    assert None in back["f_hz"]


def test_no_realtime_never_sleeps(monkeypatch):
    monkeypatch.setattr(detect.time, "sleep", lambda _s: pytest.fail("slept"))
    rc, msgs, _, _ = _run("--baseline", "2", "--max-seconds", "2")
    assert rc == 0 and len(msgs) == 5


# --------------------------------------------------------------------------- review #1: SIGTERM/SIGHUP


def _detect_cmd() -> list[str]:
    script = Path(sys.executable).parent / "pf-detect"
    return [str(script)] if script.exists() else [sys.executable, "-m", "pf.cli.detect"]


SIGNALS = [signal.SIGTERM, signal.SIGHUP]


@pytest.fixture(scope="module", autouse=True)
def signal_procs(request, tmp_path_factory):
    """pf-detect subprocesses of test_signal_runs_finally_and_writes_record, started with the module.

    Start-up and the first realtime frames then overlap the other tests of the module instead of
    being waited for one after the other; each test still checks its own process from the start.
    """
    selected = {it.name for it in request.session.items if it.module is sys.modules[__name__]}
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    procs: dict[int, tuple[subprocess.Popen, UdpReceiver, Path]] = {}
    sinks: list[UdpReceiver] = []
    for sig in SIGNALS:
        if f"test_signal_runs_finally_and_writes_record[{int(sig)}]" not in selected:
            continue
        tmp = tmp_path_factory.mktemp(f"signal{int(sig)}")
        record = tmp / "spectra.npz"
        tel_rx = UdpReceiver("127.0.0.1", 0)  # one telemetry datagram per realtime frame
        # contract datagrams go to a socket kept bound until clean-up: no other test can take the port
        sinks.append(UdpReceiver("127.0.0.1", 0))
        port = sinks[-1].port
        proc = subprocess.Popen(
            [*_detect_cmd(), "--source", "sim", "--baseline", "2", "--record", str(record),
             "--port", str(port), "--telemetry-port", str(tel_rx.port),
             "--cal", str(tmp / "none.json")],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env=env,
        )  # fmt: skip
        procs[int(sig)] = (proc, tel_rx, record)
    yield procs
    for proc, tel_rx, _ in procs.values():
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if proc.stderr is not None:
            proc.stderr.close()
        tel_rx.close()
    for sink in sinks:
        sink.close()


@pytest.mark.parametrize("sig", SIGNALS)
def test_signal_runs_finally_and_writes_record(signal_procs, sig):
    proc, tel_rx, record = signal_procs[int(sig)]
    try:
        assert proc.stderr is not None
        seen: list[str] = []
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            line = proc.stderr.readline()
            if not line:
                break
            seen.append(line)
            if "Enregistrement des spectres" in line:
                break
        assert any("Enregistrement des spectres" in s for s in seen), "".join(seen)
        # a few realtime frames (waited for on the telemetry channel, not with a fixed sleep)
        n_frames = 0
        deadline = time.monotonic() + 10
        while n_frames < 3 and time.monotonic() < deadline:
            n_frames += tel_rx.recv(0.5) is not None
        assert n_frames >= 3
        # A periodic flush (every 60 s) may already have written the file if the run was slow: then
        # the final write must rewrite it. "Spectres enregistrés" is only logged by that final write.
        before = record.stat().st_mtime_ns if record.exists() else None
        proc.send_signal(sig)
        rc = proc.wait(timeout=10)
        rest = proc.stderr.read()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert rc == 0, rest
    assert "Spectres enregistrés" in rest
    assert before is None or record.stat().st_mtime_ns != before
    with np.load(record) as z:
        assert z["power_dbm"].shape[0] >= 2


def test_telemetry_goes_to_localhost_even_with_lan_host():
    """Review #22: the side channel defaults to 127.0.0.1 whatever --host is (pf-fusion binds it there)."""
    tel = UdpReceiver(port=0)
    try:
        args = _args("--baseline", "1", "--max-seconds", "1", "--host", "127.0.0.2", "--port", "9",
                     "--telemetry-port", str(tel.port))  # fmt: skip
        assert args.telemetry_host == "127.0.0.1"
        assert run(args, log=lambda _s: None) == 0
        got = tel.recv(1.0)
        assert got is not None and json.loads(got[0])["src"] == "rsa_spectrum"
    finally:
        tel.close()
    assert build_parser().parse_args(["--telemetry-host", "10.0.0.5"]).telemetry_host == "10.0.0.5"
