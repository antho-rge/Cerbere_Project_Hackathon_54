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


# ---- review F7: `radar plot x.cu8` takes the recording's config, like `radar replay` ----------

def _legal_cu8(tmp_path: Path) -> Path:
    from radar.sim import main as sim_main

    out = tmp_path / "legal.cu8"
    assert sim_main(["--profile", "legal", "--scenario", "approach", "--echo-dbc", "-50", "--seconds", "2",
                     "--out", str(out)]) == 0
    return out


def test_plot_cu8_uses_recording_config(tmp_path, monkeypatch):
    """Runs without matplotlib: the figure step is replaced, the .cu8 processing is real."""
    import types

    from radar import plot
    from radar.plot import load_detections, load_run_config

    cu8 = _legal_cu8(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(sys.modules, "matplotlib", types.ModuleType("matplotlib"))
    seen = {}

    def fake_figures(run_dir, out_dir, title=None):
        seen["cfg"] = load_run_config(run_dir)
        seen["dets"] = load_detections(run_dir / "detections.jsonl")
        return []

    monkeypatch.setattr(plot, "make_figures", fake_figures)
    assert cli.main(["plot", str(cu8), "--out", str(tmp_path / "figs")]) == 0
    assert seen["cfg"].profile == "legal"
    assert seen["cfg"].tones_hz == RadarConfig.from_profile("legal").tones_hz
    dets = seen["dets"]
    assert dets and sum(bool(d["detected"]) for d in dets) >= len(dets) // 2
    assert not any(d.get("reason") == "unlocked" for d in dets[-4:])


def test_plot_legal_cu8(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")
    cu8 = _legal_cu8(tmp_path)
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "figs"
    assert cli.main(["plot", str(cu8), "--out", str(out)]) == 0
    _check_pngs(out)
