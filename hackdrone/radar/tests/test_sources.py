import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from radar.config import RadarConfig
from radar.iqformat import complex_to_cu8
from radar.sim import IQSimulator, scenario
from radar.sim import main as sim_main
from radar.sources import (
    FileSource,
    RtlSdrSource,
    SimSource,
    add_source_args,
    make_source,
)

ROOT = Path(__file__).resolve().parent.parent
FAKE_RTL = ROOT / "tools" / "fake_rtl_sdr.py"
CHUNK = 240_000


@pytest.fixture
def cfg():
    return RadarConfig.from_profile("wide")


@pytest.fixture
def fake_rtl(monkeypatch, tmp_path):
    """Points RADAR_RTL_SDR_BIN at tools/fake_rtl_sdr.py (via a wrapper if the shebang's python3 lacks numpy)."""
    binary = str(FAKE_RTL)
    probe = subprocess.run(["/usr/bin/env", "python3", "-c", "import numpy"], capture_output=True)
    if probe.returncode != 0:
        wrapper = tmp_path / "rtl_sdr"
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_RTL}" "$@"\n')
        wrapper.chmod(0o755)
        binary = str(wrapper)
    monkeypatch.setenv("RADAR_RTL_SDR_BIN", binary)
    monkeypatch.setenv("FAKE_RTL_FAST", "1")
    monkeypatch.delenv("FAKE_RTL_FAIL", raising=False)
    return binary


# ---- FileSource ------------------------------------------------------------------------

def test_file_source_reads_radar_sim_output(tmp_path, cfg):
    out = tmp_path / "a.cu8"
    assert sim_main(["--scenario", "approach", "--seconds", "0.35", "--out", str(out)]) == 0
    src = FileSource(out)
    assert src.meta["scenario"] == "approach"
    assert src.sample_rate == 2_400_000
    assert src.t0 is None

    ref = IQSimulator(cfg, *scenario("approach")[:2]).read(840_000)
    ref = complex_to_cu8(ref)
    blocks = []
    while (x := src.read(CHUNK)) is not None:
        assert x.dtype == np.complex64
        blocks.append(x)
    assert [len(b) for b in blocks] == [CHUNK, CHUNK, CHUNK, 120_000]
    assert np.array_equal(complex_to_cu8(np.concatenate(blocks)), ref)
    assert src.read(CHUNK) is None
    src.close()


def test_file_source_truncates_partial_block_and_reads_t0(tmp_path, cfg):
    x = IQSimulator(cfg).read(2400 * 3 + 1000)
    p = tmp_path / "b.cu8"
    p.write_bytes(complex_to_cu8(x).tobytes())
    (tmp_path / "b.cu8.json").write_text(json.dumps({"t0": 1700000000.5, "sample_rate": 2400000}))
    src = FileSource(p)
    assert src.t0 == 1700000000.5
    assert len(src.read(4800)) == 4800
    assert len(src.read(4800)) == 2400
    assert src.read(4800) is None


def test_file_source_without_meta_and_tiny_tail(tmp_path):
    p = tmp_path / "c.cu8"
    p.write_bytes(bytes([127, 128]) * 1000)
    src = FileSource(p)
    assert src.meta == {} and src.t0 is None and src.sample_rate == 2_400_000
    assert src.read(2400) is None


def test_file_source_missing_file(tmp_path):
    with pytest.raises(RuntimeError, match="impossible d'ouvrir"):
        FileSource(tmp_path / "absent.cu8")


# ---- SimSource -------------------------------------------------------------------------

def test_sim_source_matches_simulator(cfg):
    src = SimSource(cfg, "flyby", seed=3)
    params, targets, _ = scenario("flyby")
    params.seed = 3
    ref = IQSimulator(cfg, params, targets).read(2 * 24_000)
    got = np.concatenate([src.read(24_000), src.read(24_000)])
    assert np.array_equal(got, ref)
    assert src.t0 is None and src.sample_rate == 2_400_000
    assert src.truth(0.0) == [(45.0, -5.0)]


def test_sim_source_infinite_by_default(cfg):
    src = SimSource(cfg, "walker")  # 5 s
    for _ in range(6):
        assert len(src.read(2_400_000)) == 2_400_000


def test_sim_source_stop_at_end(cfg):
    src = SimSource(cfg, "walker", stop_at_end=True)
    sizes = []
    while (x := src.read(960_000)) is not None:
        sizes.append(len(x))
    assert sum(sizes) == 12_000_000
    assert all(s % 2400 == 0 for s in sizes)


def test_sim_source_realtime(cfg):
    src = SimSource(cfg, "approach", realtime=True)
    t = time.monotonic()
    for _ in range(10):
        src.read(CHUNK)
    dt = time.monotonic() - t
    assert 0.8 <= dt <= 1.2, dt


def test_file_source_realtime(tmp_path, cfg):
    p = tmp_path / "d.cu8"
    p.write_bytes(complex_to_cu8(IQSimulator(cfg).read(1_200_000)).tobytes())
    src = FileSource(p, realtime=True)
    t = time.monotonic()
    while src.read(CHUNK) is not None:
        pass
    assert 0.4 <= time.monotonic() - t <= 0.7


# ---- RtlSdrSource ----------------------------------------------------------------------

def test_build_command(cfg, monkeypatch):
    monkeypatch.delenv("RADAR_RTL_SDR_BIN", raising=False)
    assert RtlSdrSource(cfg).build_command() == ["rtl_sdr", "-f", "869450000", "-s", "2400000", "-g", "20.7", "-p", "0", "-"]
    monkeypatch.setenv("RADAR_RTL_SDR_BIN", "/opt/x/rtl_sdr")
    c = cfg.replace(rx_gain_db=40.2, rx_ppm=-3, profile="legal", tones_hz=(869.73e6, 869.97e6),
                    tx_center_hz=869.85e6, rx_center_hz=869.85e6)
    assert RtlSdrSource(c).build_command() == ["/opt/x/rtl_sdr", "-f", "869850000", "-s", "2400000", "-g", "40.2", "-p", "-3", "-"]


def test_rtl_source_with_fake_binary(cfg, fake_rtl):
    src = RtlSdrSource(cfg, settle_s=0.5)
    try:
        for n in (CHUNK, CHUNK, 2400, 7):
            x = src.read(n)
            assert x.dtype == np.complex64 and len(x) == n
        assert 0.0 <= src.clip_fraction < 0.01
        # settle discarded: the first block read equals the simulator after 0.5 s
    finally:
        src.close()
    assert src.returncode is not None


def test_rtl_source_settle_discards_start(cfg, fake_rtl):
    src = RtlSdrSource(cfg, settle_s=0.1)
    try:
        x = src.read(24_000)
    finally:
        src.close()
    sim = IQSimulator(cfg, *scenario("approach")[:2])
    sim.read(240_000)
    ref = complex_to_cu8(sim.read(24_000))
    assert np.array_equal(complex_to_cu8(x), ref)


def test_rtl_source_missing_binary(cfg, monkeypatch):
    monkeypatch.setenv("RADAR_RTL_SDR_BIN", "/nonexistent/rtl_sdr")
    src = RtlSdrSource(cfg)
    with pytest.raises(RuntimeError, match="binaire introuvable.*RADAR_RTL_SDR_BIN"):
        src.read(2400)
    src.close()


def test_rtl_source_process_dies(cfg, fake_rtl, monkeypatch):
    monkeypatch.setenv("FAKE_RTL_FAIL", "nodevice")
    src = RtlSdrSource(cfg)
    with pytest.raises(RuntimeError) as ei:
        src.read(2400)
    msg = str(ei.value)
    assert "rtl_sdr s'est arrêté (code 1)" in msg
    assert "No supported devices found." in msg
    assert "aucun RTL-SDR détecté" in msg
    src.close()


def test_rtl_source_close_stops_realtime_fake(cfg, fake_rtl, monkeypatch):
    monkeypatch.delenv("FAKE_RTL_FAST")
    src = RtlSdrSource(cfg, settle_s=0.0)
    src.start()
    assert len(src.read(24_000)) == 24_000
    t = time.monotonic()
    src.close()
    assert time.monotonic() - t < 2.5
    assert src.returncode is not None
    assert any("RTL-SDR Blog V4 Detected" in line for line in src._lines)


def test_fake_rtl_sdr_num_samples(fake_rtl):
    r = subprocess.run([fake_rtl, "-f", "869850000", "-s", "2400000", "-n", "5000", "-"],
                       capture_output=True, env={**os.environ, "FAKE_RTL_SCENARIO": "hover"}, timeout=30)
    assert r.returncode == 0
    assert len(r.stdout) == 10_000
    assert b"Found 1 device(s)" in r.stderr


# ---- factory ---------------------------------------------------------------------------

def _args(*argv):
    ap = argparse.ArgumentParser()
    add_source_args(ap)
    return ap.parse_args(list(argv))


def test_make_source(cfg, tmp_path):
    a = _args()
    assert a.source == "rtl" and a.scenario == "approach" and a.seed == 0 and a.file is None
    assert isinstance(make_source(cfg, a), RtlSdrSource)

    s = make_source(cfg, _args("--source", "sim", "--scenario", "hover", "--seed", "4"))
    assert isinstance(s, SimSource) and s.scenario == "hover" and s.sim.params.seed == 4
    assert s._pacer is not None
    a = _args("--source", "sim")
    a.realtime = False
    assert make_source(cfg, a)._pacer is None

    p = tmp_path / "e.cu8"
    p.write_bytes(bytes(4800))
    f = make_source(cfg, _args("--source", "file", "--file", str(p)))
    assert isinstance(f, FileSource) and f._pacer is None
    with pytest.raises(ValueError, match="--file"):
        make_source(cfg, _args("--source", "file"))


def test_fake_tool_is_executable():
    assert os.access(FAKE_RTL, os.X_OK)
    assert FAKE_RTL.read_text().startswith("#!/usr/bin/env python3")
    assert shutil.which(str(FAKE_RTL))


# ---- review fixes (#1, #6, #22) ----------------------------------------------------------

def test_build_command_zero_gain_is_manual_not_agc(cfg):
    # real rtl_sdr: gain = (int)(atof(arg) * 10); 0 -> AGC. 0.1 -> nearest_gain -> 0 dB manual.
    cmd = RtlSdrSource(cfg.replace(rx_gain_db=0.0)).build_command()
    assert cmd[cmd.index("-g") + 1] == "0.1"
    cmd = RtlSdrSource(cfg.replace(rx_gain_db=0.9)).build_command()
    assert cmd[cmd.index("-g") + 1] == "0.9"


@pytest.mark.parametrize("gain,arg", [(0.05, "0.1"), (0.09, "0.1"), (0.0999, "0.1"), (0.0, "0.1"),
                                      (-3.0, "0.1"), (0.1, "0.1"), (0.15, "0.15"), (20.7, "20.7")])
def test_rtl_gain_arg_never_selects_agc(gain, arg):
    """Review F5: rtl_sdr computes (int)(atof(arg) * 10) and selects AGC when it is 0, so every
    gain below 0.1 dB (0.05, 0.09 included) must go out as -g 0.1 (manual, nearest_gain -> 0 dB)."""
    from radar.sources import rtl_gain_arg

    out = rtl_gain_arg(gain)
    assert out == arg
    assert int(float(out) * 10) != 0  # what the real tool (and tools/fake_rtl_sdr.py) computes


def test_rtl_source_uses_cfg_sample_rate(cfg):
    # `legal`: at 1.2 MS/s the 1 MHz spacing of `wide` wraps to 200 kHz, a refused CIC fold (F2)
    c = RadarConfig.from_profile("legal", rx_sample_rate=1_200_000)
    c.validate()
    src = RtlSdrSource(c)
    assert src.sample_rate == 1_200_000
    cmd = src.build_command()
    assert cmd[cmd.index("-s") + 1] == "1200000"


@pytest.fixture
def hung_rtl(monkeypatch, tmp_path):
    """rtl_sdr that starts then never delivers a sample (frozen USB)."""
    b = tmp_path / "rtl_sdr_hung"
    b.write_text('#!/bin/sh\necho "Found 1 device(s):" >&2\nexec sleep 60\n')
    b.chmod(0o755)
    monkeypatch.setenv("RADAR_RTL_SDR_BIN", str(b))
    return b


def test_rtl_source_read_timeout(cfg, hung_rtl):
    src = RtlSdrSource(cfg, settle_s=0.0, read_timeout_s=0.5, start_timeout_s=0.5)
    t = time.monotonic()
    try:
        with pytest.raises(RuntimeError, match="ne fournit plus d'échantillons.*USB"):
            src.read(2400)
    finally:
        src.close()
    assert time.monotonic() - t < 6.0


def test_rtl_source_own_session(cfg, fake_rtl):
    src = RtlSdrSource(cfg, settle_s=0.0)
    try:
        src.start()
        # Ctrl-C in the terminal must not reach rtl_sdr directly
        assert os.getsid(src._proc.pid) != os.getsid(0)
    finally:
        src.close()


def test_rtl_source_close_resets_state(cfg, fake_rtl):
    src = RtlSdrSource(cfg, settle_s=0.0)
    try:
        assert len(src.read(2400)) == 2400
        src.close()
        assert src._proc is None and src.returncode is not None
        assert len(src.read(2400)) == 2400  # restarted lazily
    finally:
        src.close()
    src.close()  # idempotent


def test_truncation_step_follows_slow_rate(tmp_path):
    c = RadarConfig.from_profile("wide", slow_rate=500)
    c.validate()
    unit = c.rx_sample_rate // c.slow_rate  # 4800
    p = tmp_path / "x.cu8"
    p.write_bytes(bytes(2 * (unit + 2400)))
    src = FileSource(p, slow_rate=c.slow_rate)
    assert len(src.read(10 * unit)) == unit
    src.close()

    s = SimSource(c, "hover", stop_at_end=True)
    s._total = 10 * unit + 2400
    assert len(s.read(10 * unit)) == 10 * unit
    assert s.read(10 * unit) is None


class _UnkillableProc:
    """Stand-in for an rtl_sdr stuck in uninterruptible sleep (USB driver): ignores every signal."""

    pid = 424242
    stdout = None
    stderr = None
    returncode = None

    def __init__(self):
        self.signals: list[str] = []
        self.wait_timeouts: list[float | None] = []

    def poll(self):
        return None

    def send_signal(self, sig):
        self.signals.append("INT")

    def kill(self):
        self.signals.append("KILL")

    def wait(self, timeout=None):
        self.wait_timeouts.append(timeout)
        if timeout is None:
            raise AssertionError("wait() sans délai : bloquerait indéfiniment")
        raise subprocess.TimeoutExpired("rtl_sdr", timeout)


def test_rtl_source_close_never_blocks_on_unkillable_process(cfg, capsys):
    """Review F4: after SIGKILL, close() waits at most RTL_KILL_TIMEOUT_S, then gives up with a warning."""
    from radar import sources

    src = RtlSdrSource(cfg)
    proc = _UnkillableProc()
    src._proc = proc
    src.close()
    assert proc.signals == ["INT", "KILL"]
    assert proc.wait_timeouts == [sources.RTL_STOP_TIMEOUT_S, sources.RTL_KILL_TIMEOUT_S]
    assert sources.RTL_KILL_TIMEOUT_S == 5.0
    assert src._proc is None and src.returncode is None
    err = capsys.readouterr().err
    assert "ne s'arrête pas" in err and "424242" in err


def test_close_all_reaches_recorder_after_stuck_source(cfg, capsys):
    from radar.pipeline import _close_all

    src = RtlSdrSource(cfg)
    src._proc = _UnkillableProc()
    closed = []

    class Rec:
        def close(self):
            closed.append("recorder")

    _close_all(None, src, Rec(), None)
    assert closed == ["recorder"]


@pytest.fixture
def freezing_rtl(monkeypatch, tmp_path):
    """rtl_sdr that streams 4 800 samples then freezes (USB stall mid-stream, stdout still open)."""
    b = tmp_path / "rtl_sdr_freeze"
    b.write_text('#!/bin/sh\necho "Found 1 device(s):" >&2\nhead -c 9600 /dev/zero\nexec sleep 60\n')
    b.chmod(0o755)
    monkeypatch.setenv("RADAR_RTL_SDR_BIN", str(b))
    return b


def test_rtl_source_read_timeout_mid_stream(cfg, freezing_rtl):
    """Review F11.2: once samples have flowed, the short read_timeout_s applies (not start_timeout_s)."""
    src = RtlSdrSource(cfg, settle_s=0.0, read_timeout_s=0.5, start_timeout_s=30.0)
    try:
        assert len(src.read(2400)) == 2400
        assert len(src.read(2400)) == 2400
        t = time.monotonic()
        with pytest.raises(RuntimeError, match=r"depuis 0\.5 s.*USB"):
            src.read(2400)
        assert time.monotonic() - t < 3.0  # far below start_timeout_s
    finally:
        src.close()
