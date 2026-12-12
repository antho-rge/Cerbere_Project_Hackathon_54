import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from radar import hackrf_tx
from radar.config import RadarConfig
from radar.hackrf_tx import HackrfTx

FAKE = Path(__file__).resolve().parent.parent / "tools" / "fake_hackrf_transfer.py"


@pytest.fixture
def fake_env(tmp_path, monkeypatch):
    log = tmp_path / "hackrf.log"
    monkeypatch.setenv("RADAR_HACKRF_BIN", str(FAKE))
    monkeypatch.setenv("FAKE_HACKRF_LOG", str(log))
    monkeypatch.delenv("FAKE_HACKRF_FAIL", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # never touch the real ~/.cache
    monkeypatch.chdir(tmp_path)
    return log


def _log_lines(log: Path) -> list[list[str]]:
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_fake_binary_is_executable():
    assert os.access(FAKE, os.X_OK)


def test_fake_binary_missing_file(tmp_path):
    r = subprocess.run([str(FAKE), "-t", str(tmp_path / "nope.cs8"), "-R"], capture_output=True, timeout=10)
    assert r.returncode == 1


def test_start_stop_with_fake(fake_env, tmp_path):
    cfg = RadarConfig.from_profile("wide")
    f = tmp_path / "tones.cs8"
    tx = HackrfTx(cfg, path=f)
    tx.start()
    try:
        assert tx.is_alive()
        assert f.exists()
    finally:
        tx.stop()
    assert not tx.is_alive()
    assert tx.returncode == 0
    assert _log_lines(fake_env) == [[
        "-t", str(f), "-R", "-f", "869675000", "-s", "2000000", "-b", "1750000", "-a", "0", "-x", "30",
    ]]
    tail = tx.stderr_tail()
    assert any("hackrf_set_freq(869675000" in line for line in tail)
    assert tail[-1] == "exit"
    assert len(tx.stderr_tail(2)) == 2


def test_default_file_in_home_cache(fake_env, tmp_path):
    with HackrfTx(RadarConfig.from_profile("cw"), startup_wait_s=0.3) as tx:
        assert tx.is_alive()
    assert tx.path.parent == tmp_path / ".cache" / "radar"


def test_amp_refused_without_allow_amp(fake_env):
    cfg = RadarConfig.from_profile("wide").replace(tx_amp_enable=True)
    with pytest.raises(ValueError):
        HackrfTx(cfg)


def test_amp_allowed(fake_env, tmp_path):
    cfg = RadarConfig.from_profile("legal").replace(tx_amp_enable=True)
    with HackrfTx(cfg, allow_amp=True, path=tmp_path / "t.cs8", startup_wait_s=0.3):
        pass
    args = _log_lines(fake_env)[0]
    assert args[args.index("-a") + 1] == "1"


def test_no_board_message(fake_env, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_HACKRF_FAIL", "noboard")
    tx = HackrfTx(RadarConfig.from_profile("wide"), path=tmp_path / "t.cs8")
    with pytest.raises(RuntimeError, match="aucun HackRF détecté"):
        tx.start()
    assert not tx.is_alive()


def test_missing_binary(fake_env, monkeypatch, tmp_path):
    monkeypatch.setenv("RADAR_HACKRF_BIN", str(tmp_path / "no_such_binary"))
    tx = HackrfTx(RadarConfig.from_profile("wide"), path=tmp_path / "t.cs8")
    with pytest.raises(RuntimeError, match="binaire introuvable"):
        tx.start()


def test_main_tx_duration(fake_env, tmp_path, capsys):
    rc = hackrf_tx.main(["--profile", "legal", "--file", str(tmp_path / "t.cs8"), "--duration", "0.3"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "accord des organisateurs requis" in out
    assert "869.730000" in out and "-x 30" in out
    assert len(_log_lines(fake_env)) == 1


def test_main_tx_no_board(fake_env, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("FAKE_HACKRF_FAIL", "noboard")
    rc = hackrf_tx.main(["--file", str(tmp_path / "t.cs8"), "--duration", "0.3"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "aucun HackRF détecté" in err and "No HackRF boards found" in err


def test_main_tx_amp_requires_flag(fake_env, tmp_path, capsys):
    (tmp_path / "c.json").write_text(json.dumps({"tx_amp_enable": True}))
    rc = hackrf_tx.main(["--config", str(tmp_path / "c.json"), "--file", str(tmp_path / "t.cs8")])
    assert rc == 1
    assert "--allow-amp" in capsys.readouterr().err
    assert not fake_env.exists()


def test_cli_dispatch(fake_env, tmp_path):
    from radar import cli

    assert cli.main(["txgen", "--out", str(tmp_path / "x.cs8"), "--profile", "cw"]) == 0
    assert cli.main(["tx", "--profile", "cw", "--file", str(tmp_path / "y.cs8"), "--duration", "0.2"]) == 0


# ---- the transmitter never outlives `radar tx` ---------------------------------------------

ROOT = Path(__file__).resolve().parent.parent


def _pids_with(marker: str) -> list[int]:
    """PIDs whose command line contains `marker` (scan of /proc, like `pgrep -f`)."""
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


def _wait_gone(marker: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pids_with(marker):
            return True
        time.sleep(0.05)
    return not _pids_with(marker)


def _start_radar_tx(tmp_path, tone: Path):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env.update(RADAR_HACKRF_BIN=str(FAKE), HOME=str(tmp_path))
    env.pop("FAKE_HACKRF_FAIL", None)
    proc = subprocess.Popen([sys.executable, "-m", "radar", "tx", "--file", str(tone)], cwd=tmp_path, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 20
    line = ""
    while "émission en cours" not in line and time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line and proc.poll() is not None:
            break
    assert "émission en cours" in line, proc.stderr.read()
    assert _pids_with(str(tone)), "faux hackrf_transfer introuvable"
    return proc


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc requis")
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP])
def test_sigterm_sighup_stop_transmitter(tmp_path, sig):
    tone = tmp_path / f"tones_{sig.name}_{os.getpid()}.cs8"
    proc = _start_radar_tx(tmp_path, tone)
    try:
        proc.send_signal(sig)
        assert _wait_gone(str(tone), 3.0), "hackrf_transfer émet encore après le signal"
        proc.wait(timeout=10)
        assert proc.returncode == 0, proc.stderr.read()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        for pid in _pids_with(str(tone)):
            os.kill(pid, signal.SIGKILL)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="prctl/PDEATHSIG Linux")
def test_sigkill_of_parent_kills_transmitter(tmp_path):
    tone = tmp_path / f"tones_kill_{os.getpid()}.cs8"
    proc = _start_radar_tx(tmp_path, tone)
    try:
        proc.kill()  # no handler, no atexit: only PR_SET_PDEATHSIG can save us
        proc.wait(timeout=10)
        assert _wait_gone(str(tone), 3.0), "hackrf_transfer survit à la mort de radar tx"
    finally:
        for pid in _pids_with(str(tone)):
            os.kill(pid, signal.SIGKILL)


def test_atexit_handler_stops_live_transmitters(fake_env, tmp_path):
    tx = HackrfTx(RadarConfig.from_profile("wide"), path=tmp_path / "t.cs8", startup_wait_s=0.2)
    tx.start()
    try:
        assert tx.is_alive()
        hackrf_tx._kill_all_live()
        assert not tx.is_alive()
    finally:
        tx.stop()


def test_main_tx_missing_config(fake_env, tmp_path, capsys):
    rc = hackrf_tx.main(["--config", str(tmp_path / "absent.json"), "--file", str(tmp_path / "t.cs8")])
    assert rc == 2
    assert "absent.json" in capsys.readouterr().err
    assert not fake_env.exists()
