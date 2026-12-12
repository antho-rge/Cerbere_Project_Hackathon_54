import json
import os
import subprocess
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
