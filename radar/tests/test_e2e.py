"""L10: end-to-end chain IQSimulator -> Channelizer -> DopplerProcessor -> messages (spec §8 L10).

Everything runs at 2.4 MS/s through `run_pipeline` with in-memory sinks. Truth comes from
`IQSimulator.truth(t)` at the frame centre; true Doppler = -2 v / lambda.
"""

from __future__ import annotations

import functools
import json
import os
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pytest

from radar.config import C, RadarConfig
from radar.messages import detection_to_message, encode, parse, validate
from radar.pipeline import run_pipeline
from radar.sim import IQSimulator, Target, scenario
from radar.types import Detection

ROOT = Path(__file__).resolve().parents[1]
T_UNIX = 1765500000.0  # Unix time of the first sample (exercises the absolute timestamps)


# ---- running the chain -------------------------------------------------------------

class _BoundedSim:
    """IQSource over an IQSimulator, ending after `seconds` of signal."""

    def __init__(self, sim: IQSimulator, seconds: float):
        self.sim = sim
        self.sample_rate = sim.sample_rate
        self._left = int(round(seconds * sim.sample_rate))

    def read(self, n: int):
        n = min(int(n), self._left)
        if n <= 0:
            return None
        self._left -= n
        return self.sim.read(n)

    def close(self) -> None:
        pass


@dataclass
class Frame:
    det: Detection
    msg: dict
    t_sim: float  # frame centre, simulator time (s)
    truth: list[tuple[float, float]]  # (R, v) of the active targets at t_sim


@dataclass
class Run:
    cfg: RadarConfig
    frames: list[Frame]
    stats: dict

    @property
    def lam(self) -> float:
        return C / float(np.mean(self.cfg.tones_hz))

    def true_doppler(self, v: float) -> float:
        return -2.0 * v / self.lam

    def after(self, t_start: float = 1.0) -> list[Frame]:
        """Frames lying entirely after `t_start` (default: excludes the first second)."""
        half = self.cfg.frame_len / 2 / self.cfg.slow_rate
        return [f for f in self.frames if f.t_sim - half >= t_start - 1e-9]

    def within(self, t_a: float, t_b: float) -> list[Frame]:
        """Frames lying entirely inside [t_a, t_b]."""
        half = self.cfg.frame_len / 2 / self.cfg.slow_rate
        return [f for f in self.frames if f.t_sim - half >= t_a - 1e-9 and f.t_sim + half <= t_b + 1e-9]


def run_chain(cfg: RadarConfig, params, targets, seconds: float) -> Run:
    sim = IQSimulator(cfg, params, targets)
    frames: list[Frame] = []

    def sink(det: Detection) -> None:
        msg = detection_to_message(det)
        validate(msg)
        assert parse(encode(msg)) == msg  # the wire round trip is lossless
        t_sim = det.t - T_UNIX
        frames.append(Frame(det, msg, t_sim, sim.truth(t_sim)))

    st = run_pipeline(cfg, _BoundedSim(sim, seconds), [sink], t0=T_UNIX)
    return Run(cfg, frames, st)


@functools.lru_cache(maxsize=None)
def run_scenario(name: str, profile: str = "wide", echo_dbc: float | None = None,
                 seconds: float | None = None, seed: int = 0) -> Run:
    cfg = RadarConfig.from_profile(profile)
    params, targets, duration = scenario(name)
    params = replace(params, seed=seed)
    if echo_dbc is not None:
        params = replace(params, echo_dbc_override=echo_dbc)
    return run_chain(cfg, params, targets, duration if seconds is None else seconds)


def _detected(frames: list[Frame]) -> list[Frame]:
    return [f for f in frames if f.det.detected]


def _range_errors(run: Run, frames: list[Frame]) -> np.ndarray:
    return np.array([f.det.range_m - f.truth[0][0] for f in _detected(frames) if f.det.range_m is not None])


def _doppler_errors(run: Run, frames: list[Frame]) -> np.ndarray:
    return np.array([f.det.doppler_hz - run.true_doppler(f.truth[0][1]) for f in _detected(frames)])


def _sign_ok(run: Run, frames: list[Frame]) -> np.ndarray:
    return np.array([np.sign(f.det.doppler_hz) == np.sign(run.true_doppler(f.truth[0][1])) for f in _detected(frames)])


# ---- framing, timestamps, messages -------------------------------------------------

def test_frames_timestamps_and_messages():
    run = run_scenario("approach", echo_dbc=-60.0)
    cfg = run.cfg
    n_slow = int(round(7.0 * cfg.slow_rate))
    assert len(run.frames) == (n_slow - cfg.frame_len) // cfg.hop + 1
    t = np.array([f.t_sim for f in run.frames])
    # first frame centred on frame_len/2, then one frame per hop
    assert t[0] == pytest.approx(cfg.frame_len / 2 / cfg.slow_rate, abs=1e-6)
    assert np.allclose(np.diff(t), cfg.hop / cfg.slow_rate, atol=1e-6)
    for f in run.frames:
        assert f.msg["t"] == round(f.det.t, 3)
        assert f.msg["src"] == "radar"
        if f.det.detected:
            assert f.msg["v_radial_mps"] == pytest.approx(-f.msg["doppler_hz"] * run.lam / 2, abs=0.02)


def test_accelerating_target_doppler_follows_frame_centre():
    """A frame time error of one hop would show as 2·a·0.128/λ ≈ 1.5 Hz here."""
    cfg = RadarConfig()
    params, _, _ = scenario("approach")
    params = replace(params, echo_dbc_override=-60.0, seed=3)
    a = -2.0
    run = run_chain(cfg, params, [Target(40.0, -3.0, accel_mps2=a)], 4.5)
    frames = _detected(run.after(0.5))
    assert len(frames) >= 0.9 * len(run.after(0.5))
    err = _doppler_errors(run, frames)
    assert abs(np.median(err)) < 0.3, np.median(err)
    # one hop of timing error would be clearly visible
    shift = 2 * abs(a) * cfg.hop / cfg.slow_rate / run.lam
    assert shift > 1.0 and np.median(np.abs(err)) < shift / 3


# ---- detection criteria (spec §8 L10) ---------------------------------------------

def test_approach_m60():
    run = run_scenario("approach", echo_dbc=-60.0)
    frames = run.after(1.0)
    det = _detected(frames)
    assert len(det) >= 0.90 * len(frames), f"{len(det)}/{len(frames)} trames détectées"
    assert np.median(np.abs(_doppler_errors(run, frames))) <= 2.0
    rerr = _range_errors(run, frames)
    assert len(rerr) >= 0.8 * len(det)
    assert np.median(np.abs(rerr)) <= 2.0, np.median(np.abs(rerr))
    assert _sign_ok(run, frames).mean() >= 0.95


def test_weak_m70():
    run = run_scenario("weak")
    frames = run.after(1.0)
    det = _detected(frames)
    assert len(det) >= 0.80 * len(frames), f"{len(det)}/{len(frames)} trames détectées"
    rerr = _range_errors(run, frames)
    assert len(rerr) >= 0.5 * len(det)
    assert np.median(np.abs(rerr)) <= 4.0, np.median(np.abs(rerr))


def test_recede_m60_sign():
    run = run_scenario("recede", echo_dbc=-60.0)
    det = _detected(run.after(1.0))
    assert len(det) >= 0.9 * len(run.after(1.0))
    neg = np.array([f.det.doppler_hz < 0 for f in det])
    assert neg.mean() >= 0.95
    assert all(f.msg["v_radial_mps"] > 0 for f in det if f.det.doppler_hz < 0)


def test_legal_profile_m60_range():
    run = run_scenario("approach", profile="legal", echo_dbc=-60.0)
    frames = run.after(1.0)
    det = _detected(frames)
    assert len(det) >= 0.9 * len(frames)
    rerr = _range_errors(run, frames)
    assert len(rerr) >= 0.8 * len(det)
    assert np.median(np.abs(rerr)) <= 6.0, np.median(np.abs(rerr))


def test_large_frequency_offset():
    """Oscillator offset near the ±20 kHz bound of §5.3, drifting: still locked and accurate."""
    params, targets, _ = scenario("approach")
    params = replace(params, echo_dbc_override=-60.0, cfo_hz=-19000.0, cfo_drift_hz_s=3.0, seed=7)
    run = run_chain(RadarConfig(), params, targets, 4.0)
    assert not any(f.det.reason == "unlocked" for f in run.frames)
    assert run.frames[-1].det.freq_offset_hz[0] == pytest.approx(-19000.0 + 3.0 * 4.0, abs=20.0)
    frames = run.after(1.0)
    assert len(_detected(frames)) >= 0.9 * len(frames)
    assert np.median(np.abs(_range_errors(run, frames))) <= 2.0


def test_walker_mostly_rejected():
    run = run_scenario("walker")
    n = sum(f.det.detected for f in run.frames)
    assert n <= 0.02 * len(run.frames), f"{n}/{len(run.frames)}"


@pytest.mark.slow
def test_hover_no_detection():
    run = run_scenario("hover")
    assert sum(f.det.detected for f in run.frames) == 0
    assert all(f.msg["doppler_hz"] == 0.0 and f.msg["range_m"] is None for f in run.frames)


@pytest.mark.slow
def test_empty_30s_no_detection():
    run = run_scenario("empty", seconds=30.0)
    assert len(run.frames) >= 225
    # all frames, acquisition transient included
    assert sum(f.det.detected for f in run.frames) == 0
    assert max(f.det.snr_db for f in run.frames) < run.cfg.detect_snr_db


@pytest.mark.slow
def test_flyby_segments():
    """45 m -> 6 m, hover 3 s, back: no detection while hovering, right sign while moving."""
    run = run_scenario("flyby")
    hover = run.within(7.8, 10.8)
    assert hover and sum(f.det.detected for f in hover) == 0
    moving = [f for f in run.within(0.0, 7.8) + run.within(10.8, 18.6)]
    det = _detected(moving)
    assert len(det) >= 30
    assert _sign_ok(run, det).mean() >= 0.95
    assert np.median(np.abs(_doppler_errors(run, det))) <= 2.0
    # close-in part (R < 20 m, strong echo): accurate range
    close = [f for f in det if f.truth[0][0] < 20.0]
    assert np.median(np.abs(_range_errors(run, close))) <= 2.0


# ---- the real command line ----------------------------------------------------------

def _radar_cmd() -> list[str]:
    """The `radar` console script of the running interpreter (what `uv run radar` runs)."""
    exe = Path(sys.executable).with_name("radar")
    return [str(exe)] if exe.is_file() else [sys.executable, "-m", "radar"]


def test_cli_run_with_fake_tx_and_rtl(tmp_path):
    """FAKE_RTL_FAST=1 RADAR_RTL_SDR_BIN=… RADAR_HACKRF_BIN=… radar run --tx --max-seconds 5 --port P."""
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(0.5)
    port = rx.getsockname()[1]
    log = tmp_path / "hackrf.log"
    env = dict(os.environ)
    env.update(
        FAKE_RTL_FAST="1",
        RADAR_RTL_SDR_BIN=str(ROOT / "tools" / "fake_rtl_sdr.py"),
        RADAR_HACKRF_BIN=str(ROOT / "tools" / "fake_hackrf_transfer.py"),
        FAKE_HACKRF_LOG=str(log),
        HOME=str(tmp_path),  # tone file goes to ~/.cache/radar
    )
    try:
        r = subprocess.run([*_radar_cmd(), "run", "--tx", "--max-seconds", "5", "--host", "127.0.0.1",
                            "--port", str(port), "--quiet"],
                           cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr
        msgs = []
        while True:
            try:
                data, _ = rx.recvfrom(65536)
            except socket.timeout:
                break
            assert data.endswith(b"\n") and data.count(b"\n") == 1
            msg = json.loads(data)
            validate(msg)
            msgs.append(msg)
    finally:
        rx.close()
    cfg = RadarConfig()
    expected = (5 * cfg.slow_rate - cfg.frame_len) // cfg.hop + 1
    assert len(msgs) == expected, r.stderr
    t = np.array([m["t"] for m in msgs])
    assert np.all(np.diff(t) > 0)
    assert np.allclose(np.diff(t), cfg.hop / cfg.slow_rate, atol=2e-3)
    assert any(m["detected"] for m in msgs)  # fake rtl_sdr plays `approach`
    assert "temps réel" in r.stderr and "erreurs UDP 0" in r.stderr
    assert log.is_file()
    assert list((tmp_path / ".cache" / "radar").glob("tones_*.cs8"))


def test_blas_single_thread_by_default():
    """Importing radar before numpy pins BLAS to one thread, unless the user chose otherwise."""
    code = ("import os, radar, numpy; "
            "print(os.environ['OPENBLAS_NUM_THREADS'], os.environ['OMP_NUM_THREADS'])")
    env = {k: v for k, v in os.environ.items() if k not in {"OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"}}
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["1", "1"]
    env["OPENBLAS_NUM_THREADS"] = "4"
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert r.stdout.split() == ["4", "1"]


def test_scripts_radar_help_without_uv(tmp_path):
    """`scripts/radar --help` with a PATH free of uv (system python3, or this interpreter)."""
    system_path = "/usr/local/bin:/usr/bin:/bin"
    env = {k: v for k, v in os.environ.items()
           if k not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "UV_PROJECT_ENVIRONMENT"}}
    env["PATH"] = system_path
    py = shutil.which("python3", path=system_path)
    has_numpy = py is not None and subprocess.run([py, "-c", "import numpy"], capture_output=True,
                                                  env={"PATH": system_path}).returncode == 0
    if not has_numpy:
        env["RADAR_PYTHON"] = sys.executable
    for args in (["--help"], ["run", "--help"]):
        r = subprocess.run([str(ROOT / "scripts" / "radar"), *args], cwd=tmp_path, env=env,
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
    assert "--tx" in r.stdout
