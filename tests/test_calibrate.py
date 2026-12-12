import json

import numpy as np
import pytest

from radar import calibrate


@pytest.fixture(autouse=True)
def in_tmp(tmp_path, monkeypatch):
    """Never read or write radar_calib.json at the repo root."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _run(*extra):
    return calibrate.main(["--source", "sim", "--no-realtime", "--true-range", "10", "--seconds", "8", *extra])


def test_plate_targets_mean_range():
    tg = calibrate.plate_targets(10.0, 6.0)
    r = []
    for ti in np.arange(0.0, 6.0, 0.01):
        active = [x for x in tg if x.active(ti)]
        assert len(active) == 1
        r.append(float(active[0].range_at(ti)))
    assert np.mean(r) == pytest.approx(10.0, abs=0.1)
    assert min(r) >= 8.8 and max(r) <= 11.2
    assert all(abs(x.v_mps) >= 1.0 for x in tg)


def test_calibrate_recovers_4m_bias(in_tmp, capsys):
    calib = in_tmp / "radar_calib.json"
    calib.write_text(json.dumps({"rx_gain_db": 22.9}))
    assert _run("--sim-bias", "4") == 0
    d = json.loads(calib.read_text())
    assert d["rx_gain_db"] == 22.9  # other keys kept
    assert d["range_offset_m"] == pytest.approx(-4.0, abs=1.5)
    out = capsys.readouterr().out
    assert "écart-type" in out and "médiane" in out


def test_calibrate_adds_existing_offset(in_tmp):
    calib = in_tmp / "radar_calib.json"
    calib.write_text(json.dumps({"range_offset_m": 1.0}))
    # raw bias +4 m, existing correction +1 m: measured ≈ 15 m, total correction ≈ −4 m
    assert _run("--sim-bias", "4") == 0
    assert json.loads(calib.read_text())["range_offset_m"] == pytest.approx(-4.0, abs=1.5)


def test_calibrate_fails_without_enough_frames(in_tmp, capsys):
    assert _run("--scenario", "empty") == 1
    out = capsys.readouterr().out
    assert "ÉCHEC" in out and "au moins 20" in out
    assert not (in_tmp / "radar_calib.json").exists()


def test_calibrate_local_loop(in_tmp):
    """The fallback loop (used without radar.pipeline) frames and measures correctly."""
    from radar.config import RadarConfig
    from radar.sources import SimSource

    cfg = RadarConfig.from_profile("wide", v_min_mps=0.5)
    src = SimSource(cfg, "approach", targets=calibrate.plate_targets(10.0, 6.0))
    seen = []
    calibrate._local_pipeline(cfg, src, [seen.append], 6.0)
    ranges = [d.range_m for d in seen if d.detected and d.range_m is not None]
    assert len(seen) == (6000 - cfg.frame_len) // cfg.hop + 1
    assert len(ranges) >= 20
    assert np.median(ranges) == pytest.approx(10.0, abs=1.5)


def test_calibrate_bad_args(capsys):
    assert calibrate.main(["--true-range", "-1", "--source", "sim"]) == 2
    assert calibrate.main(["--true-range", "10", "--source", "rtl", "--sim-bias", "4"]) == 2


def test_calibrate_uses_run_pipeline(monkeypatch, in_tmp):
    import radar.pipeline as pipeline

    calls = []
    real = pipeline.run_pipeline

    def spy(*a, **kw):
        calls.append(kw)
        return real(*a, **kw)

    monkeypatch.setattr(pipeline, "run_pipeline", spy)
    assert _run("--seconds", "5") == 0
    assert calls and calls[0]["max_seconds"] == 5.0


def test_calibrate_missing_config(in_tmp, capsys):
    assert calibrate.main(["--true-range", "10", "--source", "sim", "--config", str(in_tmp / "absent.json")]) == 2
    err = capsys.readouterr().err
    assert "absent.json" in err and "Traceback" not in err
    assert not (in_tmp / "radar_calib.json").exists()
