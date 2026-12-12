"""L7: real-time chain, recorder, replay (spec §6.9, §8 L7)."""

from __future__ import annotations

import io
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from radar.config import C, RadarConfig
from radar.messages import parse, validate
from radar.pipeline import ConsoleSink, Framer, UdpSink, format_detection, main_replay, replay_slow, run_pipeline
from radar.recorder import Recorder, load_slow
from radar.types import Detection

ROOT = Path(__file__).resolve().parents[1]


class FakeSource:
    """Two direct tones + one moving echo, in numpy (independent of sim.py)."""

    def __init__(self, cfg: RadarConfig, seconds: float = 6.0, r0: float = 25.0, v: float = -5.0,
                 echo_dbc: float = -45.0, cfo_hz: float = 7300.0, noise: float = 2e-3, seed: int = 1):
        self.cfg = cfg
        self.sample_rate = cfg.rx_sample_rate
        self.total = int(round(seconds * self.sample_rate))
        self.pos = 0
        self.r0, self.v = r0, v
        self.b = 10 ** (echo_dbc / 20)
        self.cfo = cfo_hz
        self.noise = noise
        self.rng = np.random.default_rng(seed)
        self.closed = False

    def read(self, n: int):
        n = min(n, self.total - self.pos)
        if n <= 0:
            return None
        t = (self.pos + np.arange(n)) / self.sample_rate
        r = self.r0 + self.v * t
        x = np.zeros(n, dtype=np.complex128)
        L = self.cfg.baseline_m
        for f, o in zip(self.cfg.tones_hz, self.cfg.rx_offsets_hz):
            carrier = np.exp(2j * np.pi * ((o + self.cfo) * t))
            direct = 0.25 * np.exp(-2j * np.pi * f * L / C)
            echo = 0.25 * self.b * np.exp(-2j * np.pi * f * 2 * r / C)
            x += carrier * (direct + echo)
        x += self.noise * (self.rng.standard_normal(n) + 1j * self.rng.standard_normal(n))
        self.pos += n
        return x.astype(np.complex64)

    def close(self):
        self.closed = True


@pytest.fixture
def cfg():
    return RadarConfig.from_profile("wide")


def _udp_listener():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 22)
    s.settimeout(0.5)
    return s, s.getsockname()[1]


def _drain(s) -> list[bytes]:
    out = []
    while True:
        try:
            out.append(s.recv(65536))
        except (socket.timeout, BlockingIOError):
            return out


class Collect(list):
    def __call__(self, det):
        self.append(det)


# ---- live chain ----------------------------------------------------------------------

def test_six_seconds_gives_43_frames_at_128ms(cfg):
    dets = Collect()
    st = run_pipeline(cfg, FakeSource(cfg, 6.0), [dets], t0=1_765_500_000.0)
    assert st["blocks"] == 60
    assert st["seconds"] == pytest.approx(6.0)
    assert st["frames"] == len(dets) == 43
    t = np.array([d.t for d in dets])
    assert t[0] == pytest.approx(1_765_500_000.0 + 0.256)
    assert np.allclose(np.diff(t), 0.128, atol=1e-6)
    det = [d for d in dets if d.detected]
    assert st["detections"] == len(det)
    assert len(det) >= 30
    assert np.median([d.doppler_hz for d in det]) == pytest.approx(29.0, abs=1.5)
    assert all(len(d.direct_dbfs) == 2 and len(d.freq_offset_hz) == 2 for d in dets)
    assert dets[-1].freq_offset_hz[0] == pytest.approx(7300, abs=10)


def test_default_t0_is_arrival_minus_block_duration(cfg):
    """t0 = arrival time of the first block - its duration (0.1 s). Review #25.1/F11: the old
    ±0.5 s window was wider than the test itself; the first block now arrives after a 0.3 s
    delay, measured, and t0 must match it to 20 ms (an off-by-one block would be 100 ms off)."""

    class Slow(FakeSource):
        arrival: float | None = None

        def read(self, n):
            if self.arrival is None:
                time.sleep(0.3)
                x = super().read(n)
                self.arrival = time.time()
                return x
            return super().read(n)

    dets = Collect()
    src = Slow(cfg, 1.0)
    before = time.time()
    run_pipeline(cfg, src, [dets])
    t0 = dets[0].t - 0.256  # first frame centre = t0 + frame_len/2
    assert t0 == pytest.approx(src.arrival - 0.1, abs=0.02)
    assert t0 > before + 0.3 - 0.1 - 0.02  # not the call time


def test_max_seconds(cfg):
    st = run_pipeline(cfg, FakeSource(cfg, 6.0), [], max_seconds=2.05)
    assert st["seconds"] == pytest.approx(2.05)


def test_partial_last_block_is_truncated(cfg):
    class Odd(FakeSource):
        def read(self, n):
            x = super().read(n)
            return None if x is None else x[: len(x) - 1000]

    st = run_pipeline(cfg, Odd(cfg, 1.0), [])
    assert st["blocks"] == 10
    assert st["seconds"] == pytest.approx(10 * (240_000 - 2400) / 2.4e6)


def test_keyboard_interrupt_in_loop_returns_stats(cfg):
    class Boom(FakeSource):
        def read(self, n):
            if self.pos >= 240_000 * 3:
                raise KeyboardInterrupt
            return super().read(n)

    st = run_pipeline(cfg, Boom(cfg, 6.0), [])
    assert st["interrupted"] and st["blocks"] == 3


def test_udp_datagrams_all_valid(cfg):
    s, port = _udp_listener()
    try:
        c = cfg.replace(udp_port=port)
        sink = UdpSink(c)
        st = run_pipeline(c, FakeSource(c, 3.0), [sink], t0=1_765_500_000.0)
        sink.close()
        msgs = [parse(d) for d in _drain(s)]
    finally:
        s.close()
    assert len(msgs) == st["frames"] == 20
    for m in msgs:
        validate(m)
    assert any(m["detected"] for m in msgs)
    assert st["udp_errors"] == 0


def test_udp_mirror(cfg):
    s1, p1 = _udp_listener()
    s2, p2 = _udp_listener()
    try:
        c = cfg.replace(udp_port=p1)
        sink = UdpSink(c, mirrors=[("127.0.0.1", p2)])
        run_pipeline(c, FakeSource(c, 1.0), [sink])
        sink.close()
        a, b = _drain(s1), _drain(s2)
    finally:
        s1.close()
        s2.close()
    assert len(a) == len(b) == 4 and a == b


# ---- framer ------------------------------------------------------------------------------

def test_framer_independent_of_push_sizes(cfg):
    rng = np.random.default_rng(3)
    n = 3000
    z = (0.25 + 1e-3 * (rng.standard_normal((2, n)) + 1j * rng.standard_normal((2, n)))).astype(np.complex64)
    lk = np.ones((2, n), bool)

    def run(sizes):
        f = Framer(cfg, t0=10.0)
        out, a = [], 0
        for sz in sizes:
            out += f.push(z[:, a:a + sz], lk[:, a:a + sz])
            a += sz
        out += f.push(z[:, a:], lk[:, a:])
        return out

    d1 = run([100] * 29)
    d2 = run([1, 511, 37, 900, 1000])
    assert len(d1) == len(d2) == (n - 512) // 128 + 1
    assert [d.t for d in d1] == [d.t for d in d2]
    assert [d.snr_db for d in d1] == [d.snr_db for d in d2]


def test_framer_locked_and_clip_cover_whole_frame(cfg):
    f = Framer(cfg)
    z = np.full((2, 512), 0.25, np.complex64)
    lk = np.ones((2, 512), bool)
    lk[1, 300] = False
    (d,) = f.push(z, lk)
    assert d.reason == "unlocked" and not d.detected
    f = Framer(cfg)
    f.push(z[:, :500], None, 0.0)
    (d,) = f.push(z[:, :12], None, 0.05)
    assert d.reason == "clipping"


def test_framer_start_index_aligns_on_hop(cfg):
    f = Framer(cfg, t0=0.0, start_index=60_000)  # 60 000 is not a multiple of 128
    z = np.full((2, 1000), 0.25, np.complex64)
    dets = f.push(z)
    first = -(-60_000 // 128) * 128
    assert dets[0].t == pytest.approx((first + 256) / 1000)


# ---- console -----------------------------------------------------------------------------

def _det(**kw):
    base = dict(t=1_765_500_000.15, detected=True, doppler_hz=29.3, v_radial_mps=-5.05, snr_db=21.4,
                range_m=17.61, range_sigma_m=1.9, sign_source="mt", direct_dbfs=(-12.0, -12.3),
                freq_offset_hz=(7301.0, 7302.0))
    base.update(kw)
    return Detection(**base)


def test_console_line():
    line = format_detection(_det())
    for piece in ("DET", "21.4", "+29.3", "-5.05", "17.6", "1.9", "mt", "-12.0/-12.3", "+7301/+7302"):
        assert piece in line
    nd = format_detection(_det(detected=False, range_m=None, range_sigma_m=None, reason="below_threshold"))
    assert "---" in nd and "sous le seuil" in nd


def test_console_quiet():
    buf = io.StringIO()
    ConsoleSink(quiet=True, stream=buf)(_det(detected=False))
    assert buf.getvalue() == ""
    ConsoleSink(quiet=True, stream=buf)(_det())
    assert buf.getvalue().count("\n") == 1


# ---- recorder and replay -----------------------------------------------------------------

def test_record_then_replay_same_detections(cfg, tmp_path):
    rec = Recorder(cfg, tmp_path / "runs")
    st = run_pipeline(cfg, FakeSource(cfg, 6.0), [], recorder=rec, t0=1_765_500_000.0)
    rec.close()
    run_dir = rec.path
    assert run_dir.parent == tmp_path / "runs"
    for name in ("config.json", "detections.jsonl", "slow_000.npz"):
        assert (run_dir / name).is_file()
    conf = json.loads((run_dir / "config.json").read_text())
    assert conf["tones_hz"] == list(cfg.tones_hz) and "version" in conf
    live = [json.loads(line) for line in (run_dir / "detections.jsonl").read_text().splitlines()]
    assert len(live) == st["frames"] == 43
    assert set(live[0]) >= {"t", "detected", "sign_source", "reason", "tone_snr_db", "direct_dbfs"}
    with np.load(run_dir / "slow_000.npz") as d:
        assert d["z"].shape == (2, 6000) and d["z"].dtype == np.complex64
        assert d["locked"].shape == (2, 6000)
        assert float(d["t0"]) == pytest.approx(1_765_500_000.0)
        assert int(d["slow_rate"]) == 1000

    s, port = _udp_listener()
    try:
        rc = main_replay([str(run_dir / "slow_000.npz"), "--port", str(port), "--quiet"])
        msgs = [parse(x) for x in _drain(s)]
    finally:
        s.close()
    assert rc == 0
    assert len(msgs) == len(live)
    for m, d in zip(msgs, live):
        validate(m)
        assert m["detected"] == d["detected"]
        assert m["t"] == pytest.approx(d["t"], abs=1e-3)
        if d["detected"]:
            assert m["doppler_hz"] == pytest.approx(d["doppler_hz"], abs=0.1)
    assert sum(d["detected"] for d in live) >= 30


def test_slow_files_split_per_minute_and_dir_replay(cfg, tmp_path, monkeypatch):
    import radar.recorder as recorder_mod

    monkeypatch.setattr(recorder_mod, "SLOW_FILE_SECONDS", 2.5)  # 2 500 samples per file
    rec = Recorder(cfg, tmp_path)
    live = Collect()
    run_pipeline(cfg, FakeSource(cfg, 6.0), [live], recorder=rec, t0=100.0)
    rec.close()
    files = sorted(rec.path.glob("slow_*.npz"))
    assert [f.name for f in files] == ["slow_000.npz", "slow_001.npz", "slow_002.npz"]
    recs = load_slow(files)
    assert [r["index0"] for r in recs] == [0, 2500, 5000]
    assert recs[1]["t0"] == pytest.approx(102.5)
    replayed = Collect()
    st = replay_slow(cfg, recs, [replayed])
    assert st["frames"] == len(live) == len(replayed)
    assert [d.detected for d in replayed] == [d.detected for d in live]
    assert [d.doppler_hz for d in replayed] == pytest.approx([d.doppler_hz for d in live], abs=1e-6)
    # a single later file alone starts on the hop grid, with the right times
    alone = Collect()
    replay_slow(cfg, load_slow(files[1:2]), [alone])
    assert alone[0].t == pytest.approx(100.0 + (2560 + 256) / 1000)


def test_record_iq_capped_and_metadata(cfg, tmp_path):
    rec = Recorder(cfg, tmp_path, record_iq_s=0.25)
    run_pipeline(cfg, FakeSource(cfg, 1.0), [], recorder=rec, t0=5.0)
    rec.close()
    assert (rec.path / "iq.cu8").stat().st_size == 2 * 600_000
    meta = json.loads((rec.path / "iq.cu8.json").read_text())
    assert meta["n_samples"] == 600_000 and meta["sample_rate"] == 2_400_000 and meta["t0"] == 5.0
    assert Recorder(cfg, tmp_path, record_iq_s=1e6).record_iq_s == 120.0


def test_replay_cu8_file(cfg, tmp_path):
    from radar.iqformat import complex_to_cu8

    src = FakeSource(cfg, 2.0)
    path = tmp_path / "x.cu8"
    with open(path, "wb") as f:
        while (x := src.read(240_000)) is not None:
            f.write(complex_to_cu8(x).tobytes())
    s, port = _udp_listener()
    try:
        assert main_replay([str(path), "--port", str(port), "--quiet"]) == 0
        msgs = [parse(x) for x in _drain(s)]
    finally:
        s.close()
    assert len(msgs) == (2000 - 512) // 128 + 1
    for m in msgs:
        validate(m)


def test_replay_missing_path(tmp_path):
    assert main_replay([str(tmp_path / "nope.npz")]) == 2


# ---- CLI in a subprocess -------------------------------------------------------------------

def _env(**extra):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env.update(extra)
    return env


def _free_port() -> int:
    s, port = _udp_listener()
    s.close()
    return port


def test_cli_run_sim_record_max_seconds(tmp_path):
    s, port = _udp_listener()
    try:
        r = subprocess.run(
            [sys.executable, "-m", "radar", "run", "--source", "sim", "--scenario", "approach",
             "--no-realtime", "--max-seconds", "3", "--port", str(port), "--record"],
            cwd=tmp_path, env=_env(), capture_output=True, text=True, timeout=60,
        )
        msgs = [parse(x) for x in _drain(s)]
    finally:
        s.close()
    assert r.returncode == 0, r.stderr
    assert len(msgs) == 20 and len(r.stdout.splitlines()) == 20
    for m in msgs:
        validate(m)
    (run_dir,) = (tmp_path / "runs").iterdir()
    assert (run_dir / "slow_000.npz").is_file()
    assert len((run_dir / "detections.jsonl").read_text().splitlines()) == 20


def _sigint_run(tmp_path, *extra, env=None):
    proc = subprocess.Popen(
        [sys.executable, "-m", "radar", "run", "--source", "sim", "--quiet", "--port", str(_free_port()), *extra],
        cwd=tmp_path, env=env or _env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        # wait for the startup banner, then let it run a bit
        deadline = time.monotonic() + 20
        line = ""
        while "radar run : source" not in line and time.monotonic() < deadline:
            line = proc.stderr.readline()
            if not line and proc.poll() is not None:
                break
        assert "radar run : source" in line, proc.stderr.read()
        time.sleep(1.0)
        t = time.monotonic()
        proc.send_signal(signal.SIGINT)
        proc.wait(timeout=10)
        return proc, time.monotonic() - t
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_sigint_stops_cleanly(tmp_path):
    proc, dt = _sigint_run(tmp_path, "--record")
    err = proc.stderr.read()
    assert proc.returncode == 0, err
    assert dt < 3.0
    (run_dir,) = (tmp_path / "runs").iterdir()
    assert (run_dir / "slow_000.npz").is_file()


def test_sigint_with_fake_tx(tmp_path):
    log = tmp_path / "hackrf.log"
    env = _env(RADAR_HACKRF_BIN=str(ROOT / "tools" / "fake_hackrf_transfer.py"), FAKE_HACKRF_LOG=str(log))
    proc, dt = _sigint_run(tmp_path, "--tx", env=env)
    assert proc.returncode == 0, proc.stderr.read()
    assert dt < 3.0
    assert log.is_file()


def test_bad_mirror_is_usage_error(tmp_path):
    r = subprocess.run([sys.executable, "-m", "radar", "run", "--mirror", "nohost"], cwd=tmp_path, env=_env(),
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 2


@pytest.mark.slow
def test_throughput_at_least_twice_realtime(cfg):
    src = FakeSource(cfg, 1.0)
    block = src.read(240_000)

    class Repeat:
        sample_rate = cfg.rx_sample_rate

        def __init__(self):
            self.n = 0

        def read(self, n):
            self.n += 1
            return block if self.n <= 50 else None

    st = run_pipeline(cfg, Repeat(), [])
    assert st["realtime_ratio"] >= 2.0, st


# ---- review fixes: TX safety, recording config, time origins ---------------------------------

FAKE_TX = ROOT / "tools" / "fake_hackrf_transfer.py"


@pytest.fixture
def fake_tx_env(tmp_path, monkeypatch):
    log = tmp_path / "hackrf.log"
    monkeypatch.setenv("RADAR_HACKRF_BIN", str(FAKE_TX))
    monkeypatch.setenv("FAKE_HACKRF_LOG", str(log))
    monkeypatch.delenv("FAKE_HACKRF_FAIL", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return log


def _run_main(*extra):
    from radar.pipeline import main

    return main(["--source", "sim", "--no-realtime", "--max-seconds", "0.3", "--quiet",
                 "--port", str(_free_port()), *extra])


def test_run_tx_amp_from_config_needs_allow_amp(fake_tx_env, tmp_path, capsys):
    (tmp_path / "amp.json").write_text(json.dumps({"tx_amp_enable": True}))
    rc = _run_main("--tx", "--config", str(tmp_path / "amp.json"))
    assert rc == 1
    assert "--allow-amp" in capsys.readouterr().err
    assert not fake_tx_env.exists()  # hackrf_transfer never launched


def test_run_tx_allow_amp_flag(fake_tx_env, tmp_path, capsys):
    (tmp_path / "amp.json").write_text(json.dumps({"tx_amp_enable": True}))
    assert _run_main("--tx", "--allow-amp", "--config", str(tmp_path / "amp.json")) == 0
    (args,) = [json.loads(line) for line in fake_tx_env.read_text().splitlines()]
    assert args[args.index("-a") + 1] == "1"
    assert "ACTIVÉ (-a 1)" in capsys.readouterr().err


def test_run_tx_prints_rf_warning_before_emitting(fake_tx_env, capsys):
    assert _run_main("--tx", "--profile", "legal") == 0
    err = capsys.readouterr().err
    assert "émission RF : accord des organisateurs requis" in err
    assert "869.730000" in err and "-x 30" in err


def test_run_tx_no_board_is_clean_error(fake_tx_env, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_HACKRF_FAIL", "noboard")
    rc = _run_main("--tx")
    assert rc == 1
    err = capsys.readouterr().err
    assert "aucun HackRF détecté" in err and "Traceback" not in err


def test_run_tx_missing_binary_is_clean_error(fake_tx_env, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RADAR_HACKRF_BIN", str(tmp_path / "no_such_binary"))
    assert _run_main("--tx") == 1
    assert "binaire introuvable" in capsys.readouterr().err


def test_run_notch_covering_band_refused_before_tx(fake_tx_env, capsys):
    """Review F3: a --notch leaving the Doppler band empty passes validate() but used to crash on
    the first block, after the HackRF had started emitting. Now: refused up front, code 2."""
    rc = _run_main("--tx", "--v-min", "2", "--v-max", "4", "--notch", "14,20")
    assert rc == 2
    err = capsys.readouterr().err
    assert "notch" in err and "Traceback" not in err
    assert not fake_tx_env.exists()  # hackrf_transfer never launched


def test_run_impossible_tx_buffer_refused_before_tx(fake_tx_env, tmp_path, capsys):
    # tx offset +1 kHz at 3 MS/s: the buffer needs 375 × 131072 samples > 125 × 131072
    (tmp_path / "bad.json").write_text(json.dumps({"tx_sample_rate": 3_000_000,
                                                   "tones_hz": [868.950e6, 869.676e6]}))
    rc = _run_main("--tx", "--config", str(tmp_path / "bad.json"))
    assert rc == 2
    err = capsys.readouterr().err
    assert "tampon" in err and "Traceback" not in err
    assert not fake_tx_env.exists()
    # without --tx the same config runs (the TX buffer is not needed)
    assert _run_main("--config", str(tmp_path / "bad.json")) == 0


def test_run_tx_start_value_error_is_clean(fake_tx_env, monkeypatch, capsys):
    from radar import hackrf_tx

    def boom(self):
        raise ValueError("tampon impossible")

    monkeypatch.setattr(hackrf_tx.HackrfTx, "start", boom)
    assert _run_main("--tx") == 1
    err = capsys.readouterr().err
    assert "l'émission n'a pas démarré : tampon impossible" in err and "Traceback" not in err


def test_replay_notch_covering_band_is_usage_error(tmp_path, capsys):
    from radar.pipeline import main_replay

    path = tmp_path / "x.cu8"
    path.write_bytes(bytes(4800))
    rc = main_replay([str(path), "--v-min", "2", "--v-max", "4", "--notch", "14,20", "--port", str(_free_port())])
    assert rc == 2
    assert "notch" in capsys.readouterr().err


def test_run_missing_config_is_usage_error(tmp_path, capsys):
    assert _run_main("--config", str(tmp_path / "absent.json")) == 2
    assert "absent.json" in capsys.readouterr().err


def test_health_check_aborts_pipeline(cfg):
    calls = []

    def check():
        calls.append(1)
        if len(calls) > 3:
            raise RuntimeError("tx mort")

    with pytest.raises(RuntimeError, match="tx mort"):
        run_pipeline(cfg, FakeSource(cfg, 2.0), [], health_check=check)
    assert len(calls) == 4


def _pids_with(marker: str) -> list[int]:
    pids = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if marker in cmd and "fake_hackrf_transfer" in cmd:
            pids.append(int(d.name))
    return pids


def _start_run_tx(tmp_path):
    env = _env(RADAR_HACKRF_BIN=str(FAKE_TX), HOME=str(tmp_path))
    env.pop("FAKE_HACKRF_FAIL", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "radar", "run", "--source", "sim", "--quiet", "--tx", "--port", str(_free_port())],
        cwd=tmp_path, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    deadline = time.monotonic() + 20
    line = ""
    while "radar run : source" not in line and time.monotonic() < deadline:
        line = proc.stderr.readline()
        if not line and proc.poll() is not None:
            break
    assert "radar run : source" in line, proc.stderr.read()
    pids = _pids_with(str(tmp_path))
    assert pids, "faux hackrf_transfer introuvable"
    return proc, pids


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc requis")
def test_run_stops_when_transmitter_dies(tmp_path):
    proc, pids = _start_run_tx(tmp_path)
    try:
        for pid in pids:
            os.kill(pid, signal.SIGKILL)
        proc.wait(timeout=10)
        err = proc.stderr.read()
        assert proc.returncode == 1, err
        assert "l'émission HackRF s'est arrêtée" in err and "Traceback" not in err
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc requis")
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP])
def test_run_sigterm_sighup_stop_transmitter(tmp_path, sig):
    proc, pids = _start_run_tx(tmp_path)
    try:
        proc.send_signal(sig)
        deadline = time.monotonic() + 3.0
        while _pids_with(str(tmp_path)) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not _pids_with(str(tmp_path)), "hackrf_transfer émet encore après le signal"
        proc.wait(timeout=10)
        assert proc.returncode == 0, proc.stderr.read()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        for pid in _pids_with(str(tmp_path)):
            os.kill(pid, signal.SIGKILL)


def _parse_common(argv):
    import argparse

    from radar.config import add_common_args

    p = argparse.ArgumentParser()
    add_common_args(p)
    return p.parse_args(argv)


def test_replay_cu8_uses_its_json_config(tmp_path):
    from radar import sim
    from radar.pipeline import _config_for_replay

    out = tmp_path / "legal.cu8"
    assert sim.main(["--profile", "legal", "--scenario", "approach", "--echo-dbc", "-50",
                     "--seconds", "2", "--out", str(out)]) == 0
    c = _config_for_replay(_parse_common([]), out)
    assert c.profile == "legal"
    assert c.tones_hz == RadarConfig.from_profile("legal").tones_hz

    s, port = _udp_listener()
    try:
        assert main_replay([str(out), "--port", str(port), "--quiet"]) == 0
        msgs = [parse(x) for x in _drain(s)]
    finally:
        s.close()
    assert sum(m["detected"] for m in msgs) > 0


def test_run_source_file_uses_its_json_config(tmp_path, capsys):
    from radar import sim
    from radar.pipeline import main

    out = tmp_path / "legal.cu8"
    assert sim.main(["--profile", "legal", "--scenario", "approach", "--seconds", "1", "--out", str(out)]) == 0
    capsys.readouterr()
    assert main(["--source", "file", "--file", str(out), "--quiet", "--port", str(_free_port())]) == 0
    assert "profil legal" in capsys.readouterr().err


def test_replay_cu8_t0_zero_is_kept(cfg, tmp_path):
    from radar.iqformat import complex_to_cu8

    src = FakeSource(cfg, 1.0)
    path = tmp_path / "x.cu8"
    with open(path, "wb") as f:
        while (x := src.read(240_000)) is not None:
            f.write(complex_to_cu8(x).tobytes())
    (tmp_path / "x.cu8.json").write_text(json.dumps({"t0": 0.0, "sample_rate": cfg.rx_sample_rate}))
    s, port = _udp_listener()
    try:
        assert main_replay([str(path), "--port", str(port), "--quiet"]) == 0
        msgs = [parse(x) for x in _drain(s)]
    finally:
        s.close()
    assert msgs and msgs[0]["t"] == pytest.approx(0.256, abs=1e-3)


def test_replay_slow_discontinuous_files_keep_their_t0(cfg):
    def rec(index0, t0):
        n = 1000
        return {"z": np.ones((cfg.n_tones, n), dtype=np.complex64), "locked": np.ones((cfg.n_tones, n), dtype=bool),
                "t0": t0, "slow_rate": cfg.slow_rate, "clip": np.zeros(n, dtype=np.float32),
                "index0": index0, "path": Path(f"slow_{index0}.npz")}

    out = Collect()
    replay_slow(cfg, [rec(0, 1000.0), rec(2000, 5000.0)], [out])
    ts = [d.t for d in out]
    assert ts and ts[0] == pytest.approx(1000.256, abs=1e-3)
    late = [t for t in ts if t > 2000]
    assert late and late[0] == pytest.approx(5000.0 + (2048 - 2000 + 256) / 1000, abs=1e-3), ts


def test_cli_run_and_replay_with_confirm(tmp_path):
    """B1: --confirm 3/5 in radar run and radar replay; the wire format is unchanged."""
    s, port = _udp_listener()
    try:
        r = subprocess.run(
            [sys.executable, "-m", "radar", "run", "--source", "sim", "--scenario", "empty",
             "--no-realtime", "--max-seconds", "3", "--port", str(port), "--record", "--confirm", "3/5"],
            cwd=tmp_path, env=_env(), capture_output=True, text=True, timeout=60,
        )
        msgs = [parse(x) for x in _drain(s)]
    finally:
        s.close()
    assert r.returncode == 0, r.stderr
    assert len(msgs) == 20
    for m in msgs:
        validate(m)
        assert m["detected"] is False
    assert "non confirmées" in r.stderr
    (run_dir,) = (tmp_path / "runs").iterdir()
    r = subprocess.run(
        [sys.executable, "-m", "radar", "replay", str(run_dir), "--port", str(_free_port()), "--confirm", "3/5"],
        cwd=tmp_path, env=_env(), capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, r.stderr
    assert "20 trames, 0 détections" in r.stderr


def test_cli_run_bad_confirm_is_usage_error(capsys):
    from radar.pipeline import main

    with pytest.raises(SystemExit) as e:
        main(["--source", "sim", "--confirm", "3-5"])
    assert e.value.code == 2
    assert "format M/N attendu" in capsys.readouterr().err


def test_replay_slow_confirm_real_detections_and_discontinuity(cfg, tmp_path, monkeypatch):
    """Review F11.1: replay_slow(confirm=...) on real detections. Contiguous: only the first raw
    detections wait for confirmation. Across a gap (a missing file), the history restarts: the
    first two detections after the gap are unconfirmed although the target was seen just before."""
    import radar.recorder as recorder_mod

    monkeypatch.setattr(recorder_mod, "SLOW_FILE_SECONDS", 2.5)
    rec = Recorder(cfg, tmp_path)
    run_pipeline(cfg, FakeSource(cfg, 10.0, r0=60.0), [], recorder=rec, t0=100.0)  # 60 -> 10 m
    rec.close()
    recs = load_slow(sorted(rec.path.glob("slow_*.npz")))
    assert [r["index0"] for r in recs] == [0, 2500, 5000, 7500]

    raw, conf = Collect(), Collect()
    replay_slow(cfg, recs, [raw])
    st = replay_slow(cfg, recs, [conf], confirm=(3, 5))
    assert len(raw) == len(conf) and sum(d.detected for d in raw) >= 50
    assert st["unconfirmed"] == sum(d.reason == "unconfirmed" for d in conf)
    assert st["detections"] == sum(d.detected for d in conf) == sum(d.detected for d in raw) - st["unconfirmed"]
    first = [i for i, d in enumerate(raw) if d.detected][:3]
    assert [conf[i].reason for i in first[:2]] == ["unconfirmed", "unconfirmed"]
    assert conf[first[2]].detected
    assert all(r.detected for c, r in zip(conf, raw) if c.detected)  # never adds a detection
    later = [c for c, r in zip(conf[first[2]:], raw[first[2]:]) if r.detected]
    assert sum(c.detected for c in later) >= 0.9 * len(later)

    gap = [recs[0], recs[1], recs[3]]  # 5000..7500 missing
    raw, conf = Collect(), Collect()
    replay_slow(cfg, gap, [raw])
    replay_slow(cfg, gap, [conf], confirm=(3, 5))
    t_gap = 100.0 + 7.5
    before = [d for d in raw if d.t < t_gap]
    assert before[-3:] and all(d.detected for d in before[-3:])  # seen right before the gap
    after = [(r, c) for r, c in zip(raw, conf) if r.t > t_gap and r.detected]
    assert len(after) >= 3
    assert [c.reason for _, c in after[:2]] == ["unconfirmed", "unconfirmed"]
    assert all(c.detected for _, c in after[2:])
