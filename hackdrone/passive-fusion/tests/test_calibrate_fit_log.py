"""pf-calibrate fit-log input validation (review #21)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pf.cli import calibrate
from pf.contract import RsaMsg, encode

T0 = 1_797_066_000.0


def _log(tmp_path: Path) -> Path:
    path = tmp_path / "msgs-x.jsonl"
    lines = []
    for i in range(10):
        msg = RsaMsg(t=T0 + i, detected=True, f_center_hz=5.8e9, bw_hz=1e7, p_dbm=-60.0 - (i % 3),
                     range_m=50.0, range_sigma_m=30.0)  # fmt: skip
        lines.append(json.dumps({"t_rx": T0 + i, "port": 5005, "raw": encode(msg).decode()}))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _fit(tmp_path: Path, ground: str, alt: str, t_from: str = str(T0), t_to: str = str(T0 + 9)) -> int:
    return calibrate.main(["fit-log", str(_log(tmp_path)), "--ground", ground, "--alt", alt,
                           f"--from={t_from}", f"--to={t_to}", "--cal", str(tmp_path / "cal.json")])  # fmt: skip


def test_valid_fit_log_still_works(tmp_path):
    assert _fit(tmp_path, "20", "10") == 0
    assert (tmp_path / "cal.json").exists()


@pytest.mark.parametrize(("ground", "alt"), [("-20", "10"), ("20", "-10"), ("nan", "10"), ("20", "inf"),
                                             ("0", "0")])  # fmt: skip
def test_bad_distances_rejected(tmp_path, capsys, ground, alt):
    assert _fit(tmp_path, ground, alt) == 1
    assert not (tmp_path / "cal.json").exists()
    assert "distance" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf"])
def test_non_finite_time_rejected(tmp_path, capsys, bad):
    assert _fit(tmp_path, "20", "10", t_from=bad) == 1
    assert "heure invalide" in capsys.readouterr().err
    assert _fit(tmp_path, "20", "10", t_to=bad) == 1
    assert "heure invalide" in capsys.readouterr().err
    assert not (tmp_path / "cal.json").exists()


# --- add: --seconds / --lookback checked before any HTTP request (final review #15) ---


@pytest.mark.parametrize(("opt", "bad"), [("--seconds", "nan"), ("--seconds", "inf"), ("--seconds", "-1"),
                                          ("--seconds", "150"), ("--lookback", "nan"), ("--lookback", "-5"),
                                          ("--lookback", "61"), ("--lookback", "inf")])  # fmt: skip
def test_add_rejects_bad_durations_without_request(monkeypatch, capsys, opt, bad):
    def no_request(*a, **k):
        raise AssertionError("no HTTP request expected")

    monkeypatch.setattr(calibrate, "_request", no_request)
    assert calibrate.main(["add", "--ground", "20", "--alt", "10", f"{opt}={bad}"]) == 1
    err = capsys.readouterr().err
    assert opt in err and "invalide" in err


@pytest.mark.parametrize("args", [["--seconds", "0", "--lookback", "0"], ["--seconds", "120", "--lookback", "60"]])
def test_add_accepts_duration_bounds(monkeypatch, args):
    sent = {}

    def fake_request(url, method="GET", body=None, timeout=10.0):
        sent.update(body=body, timeout=timeout)
        return {"band": "5g8", "point": {"range_m": 22.4, "p_dbm": -60.0, "p_std_db": 1.0, "n_samples": 10},
                "model": {"p0_dbm": -40.0, "d0_m": 1.0, "n": 2.0, "sigma_db": 6.0}}  # fmt: skip

    monkeypatch.setattr(calibrate, "_request", fake_request)
    assert calibrate.main(["add", "--ground", "20", "--alt", "10", *args]) == 0
    assert sent["body"]["seconds"] == float(args[1]) and sent["body"]["lookback_s"] == float(args[3])
