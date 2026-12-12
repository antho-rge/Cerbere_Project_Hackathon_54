import sys
from pathlib import Path

import pytest

from radar import cli
from radar.config import RadarConfig
from radar.pipeline import run_pipeline
from radar.recorder import Recorder
from radar.sources import SimSource


def _make_run(tmp_path: Path, record_iq_s: float = 0.0) -> Path:
    cfg = RadarConfig()
    src = SimSource(cfg, scenario="approach", seed=1)
    with Recorder(cfg, tmp_path / "runs", record_iq_s=record_iq_s) as rec:
        run_pipeline(cfg, src, [], recorder=rec, max_seconds=3.0, t0=1_765_500_000.0)
    src.close()
    return rec.path


def _check_pngs(out: Path) -> None:
    for name in ("doppler.png", "distance.png", "snr.png"):
        f = out / name
        assert f.is_file() and f.stat().st_size > 1000
        assert f.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_plot_run_dir(tmp_path, capsys):
    pytest.importorskip("matplotlib")
    run = _make_run(tmp_path)
    out = tmp_path / "figs"
    assert cli.main(["plot", str(run), "--out", str(out)]) == 0
    _check_pngs(out)
    assert "doppler.png" in capsys.readouterr().out


def test_plot_default_out(tmp_path):
    pytest.importorskip("matplotlib")
    run = _make_run(tmp_path)
    assert cli.main(["plot", str(run)]) == 0
    _check_pngs(run / "figures")


def test_plot_cu8(tmp_path):
    pytest.importorskip("matplotlib")
    run = _make_run(tmp_path, record_iq_s=2.0)
    out = tmp_path / "cu8figs"
    assert cli.main(["plot", str(run / "iq.cu8"), "--out", str(out)]) == 0
    _check_pngs(out)


def test_spectrogram_matches_framer(tmp_path):
    from radar.plot import doppler_spectrogram, load_detections, load_run_config
    from radar.recorder import load_slow

    run = _make_run(tmp_path)
    cfg = load_run_config(run)
    t, freqs, S = doppler_spectrogram(cfg, load_slow(sorted(run.glob("slow_*.npz"))))
    dets = load_detections(run / "detections.jsonl")
    assert len(t) == len(dets) and S.shape == (len(freqs), len(t))
    assert freqs[-1] <= 200.0
    assert [round(d["t"], 6) for d in dets] == [round(float(x), 6) for x in t]


def test_plot_missing_path(tmp_path):
    pytest.importorskip("matplotlib")
    assert cli.main(["plot", str(tmp_path / "nope")]) == 2


def test_plot_without_matplotlib(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    assert cli.main(["plot", str(tmp_path)]) == 2
    assert "uv sync --extra plot" in capsys.readouterr().err
