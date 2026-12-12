import json
import math
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from radar import diag
from radar.config import RadarConfig
from radar.doppler import DopplerProcessor
from radar.sim import scenario
from radar.sources import SimSource

ROOT = Path(__file__).resolve().parent.parent
FAKE_RTL = ROOT / "tools" / "fake_rtl_sdr.py"


@pytest.fixture
def cfg():
    return RadarConfig.from_profile("wide")


@pytest.fixture(autouse=True)
def in_tmp(tmp_path, monkeypatch):
    """Never read or write radar_calib.json at the repo root."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def fake_rtl(monkeypatch, tmp_path):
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


# ---- gain-scan ----------------------------------------------------------------------

def test_measure_block():
    x = np.full(1000, 0.5 + 0.0j, dtype=np.complex64)
    x[0] = 1.0 + 1.0j
    m = diag.measure_block(x, 10.0)
    assert m.gain_db == 10.0
    assert m.peak_dbfs == pytest.approx(0.0, abs=1e-3)
    assert m.clip_fraction == pytest.approx(2 / 2000)
    rng = np.random.default_rng(0)
    n = (rng.standard_normal((2, 100_000)) * (2.0 / 127.5)).astype(np.float32)
    m = diag.measure_block((n[0] + 1j * n[1]).astype(np.complex64), 0.0)
    assert m.rms_lsb == pytest.approx(2.0, rel=0.02)
    assert m.clip_fraction == 0.0


def test_recommend_gain():
    G = diag.GainMeasure
    ms = [G(10.0, 5, -10.0, 0.0), G(20.0, 9, -2.0, 0.0), G(25.0, 12, -0.5, 0.0), G(30.0, 20, 0.0, 0.2)]
    assert diag.recommend_gain(ms).gain_db == 20.0
    ms[1] = G(20.0, 9, -2.0, 2e-4)  # clipping too frequent
    assert diag.recommend_gain(ms).gain_db == 10.0
    assert diag.recommend_gain([G(0.0, 1, 0.0, 0.5)]) is None


def test_sim_gain_model(cfg):
    lo = diag.measure_block(diag.sim_source_at_gain(cfg, "empty", 0, 0.0).read(240_000), 0.0)
    ref = diag.measure_block(diag.sim_source_at_gain(cfg, "empty", 0, 20.7).read(240_000), 20.7)
    hi = diag.measure_block(diag.sim_source_at_gain(cfg, "empty", 0, 40.2).read(240_000), 40.2)
    assert lo.peak_dbfs < ref.peak_dbfs < hi.peak_dbfs
    assert lo.rms_lsb < ref.rms_lsb
    assert lo.clip_fraction == 0.0 and ref.clip_fraction == 0.0
    assert hi.clip_fraction > 0.01


def test_gain_scan_sim(capsys, in_tmp):
    assert diag.main_gain_scan(["--source", "sim"]) == 0
    out = capsys.readouterr().out
    assert "Gain recommandé : 22.9 dB" in out
    assert not (in_tmp / "radar_calib.json").exists()


def test_gain_scan_save_merges(capsys, in_tmp):
    calib = in_tmp / "radar_calib.json"
    calib.write_text(json.dumps({"range_offset_m": -1.5, "rx_gain_db": 3.0}))
    assert diag.main_gain_scan(["--source", "sim", "--save"]) == 0
    d = json.loads(calib.read_text())
    assert d == {"range_offset_m": -1.5, "rx_gain_db": 22.9}


def test_gain_scan_rejects_file_source(capsys):
    assert diag.main_gain_scan(["--source", "file", "--file", "x.cu8"]) == 2


def test_gain_scan_rtl_fake(fake_rtl, monkeypatch, capsys):
    monkeypatch.setattr(diag, "RTL_GAINS_DB", (0.0, 20.7, 49.6))
    assert diag.main_gain_scan(["--source", "rtl"]) == 0
    out = capsys.readouterr().out
    # the fake honours -g: 49.6 dB clips, 0 dB is manual (sent as -g 0.1, not the AGC of -g 0)
    assert "Gain recommandé : 20.7 dB" in out
    rows = {float(r.split("|")[0]): [float(v) for v in r.split("|")[1:]]
            for r in out.splitlines() if r.count("|") == 3 and "gain" not in r}
    assert rows[0.0][2] == 0.0 and rows[0.0][0] < rows[20.7][0] / 5
    assert rows[49.6][2] > 1.0


def test_fake_rtl_g0_is_agc(fake_rtl):
    r = subprocess.run([fake_rtl, "-f", "869450000", "-s", "2400000", "-g", "0", "-n", "240000", "-"],
                       capture_output=True, timeout=60)
    assert r.returncode == 0
    assert b"automatic" in r.stderr and b"AGC" in r.stderr
    b = np.frombuffer(r.stdout, np.uint8)
    assert np.mean((b == 0) | (b == 255)) > 0.01  # AGC pumped up: the direct path clips


def test_gain_scan_refuses_zero_gain(monkeypatch, capsys, in_tmp):
    """Only 0 dB qualifies: not recommended nor saved (0 = AGC for rtl_sdr -g 0)."""
    monkeypatch.setattr(diag, "RTL_GAINS_DB", (0.0, 49.6))
    assert diag.main_gain_scan(["--source", "sim", "--save"]) == 1
    out = capsys.readouterr().out
    assert "Gain recommandé" not in out and "AGC" in out
    assert not (in_tmp / "radar_calib.json").exists()
    assert diag.recommend_gain([diag.GainMeasure(0.0, 1.0, -30.0, 0.0)]) is None


def test_gain_scan_ctrl_c(monkeypatch, capsys, in_tmp):
    def boom(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(diag, "scan_gains", boom)
    assert diag.main_gain_scan(["--source", "sim", "--save"]) == 1
    assert "interrompu" in capsys.readouterr().err
    assert not (in_tmp / "radar_calib.json").exists()


@pytest.mark.parametrize("cmd", ["gain-scan", "check"])
def test_missing_config_file(cmd, capsys, in_tmp):
    fn = diag.main_gain_scan if cmd == "gain-scan" else diag.main_check
    assert fn(["--source", "sim", "--config", str(in_tmp / "absent.json")]) == 2
    err = capsys.readouterr().err
    assert "absent.json" in err and "Traceback" not in err


def test_check_floor_needs_whole_frame_locked(capsys):
    """frame_len > slow_rate: the floor window spans the previous second, which must be locked too."""
    import io
    cfg = RadarConfig.from_profile("wide", frame_len=1024, nfft=2048)
    cfg.validate()

    class Src:
        def __init__(self):
            self.sim = SimSource(cfg, "hover")
            self.i = 0
            self.rng = np.random.default_rng(1)

        def read(self, n):
            x = self.sim.read(n)
            self.i += 1
            if self.i == 20:  # last block of second 2: tones lost
                return (0.003 * (self.rng.standard_normal(n) + 1j * self.rng.standard_normal(n))).astype(np.complex64)
            return x

    out = io.StringIO()
    diag.run_check(cfg, Src(), 4, out=out)
    lines = {ln[:7]: ln for ln in out.getvalue().splitlines() if ln.startswith("[")}
    assert "plancher" not in lines["[  3 s]"]
    assert "plancher" in lines["[  4 s]"]


def test_gain_scan_rtl_missing_device(fake_rtl, monkeypatch, capsys):
    monkeypatch.setattr(diag, "RTL_GAINS_DB", (0.0,))
    monkeypatch.setenv("FAKE_RTL_FAIL", "nodevice")
    assert diag.main_gain_scan(["--source", "rtl"]) == 1
    assert "aucun RTL-SDR" in capsys.readouterr().err


def test_merge_calib_keeps_other_keys(in_tmp):
    p = in_tmp / "radar_calib.json"
    p.write_text("{not json")
    assert diag.merge_calib({"rx_gain_db": 12.5}, str(p)) == {"rx_gain_db": 12.5}
    diag.merge_calib({"baseline_m": 2.0}, str(p))
    assert json.loads(p.read_text()) == {"rx_gain_db": 12.5, "baseline_m": 2.0}


# ---- detection floor ----------------------------------------------------------------

def test_floor_formula_matches_detector(cfg):
    """An echo injected exactly at the computed floor gives an SNR ≈ detect_snr_db (13 dB)."""
    rng = np.random.default_rng(3)
    n = cfg.frame_len
    t = np.arange(n) / cfg.slow_rate
    sigma = 3e-4
    noise = sigma * (rng.standard_normal((2, n)) + 1j * rng.standard_normal((2, n)))
    fe = diag.FloorEstimator(cfg)
    floor = fe.floor_dbc(1.0 + noise)
    assert floor[0] == pytest.approx(floor[1], abs=2.0)
    dp = DopplerProcessor(cfg)
    snrs = []
    for f_d in (40.0, 61.3, 97.7):
        rho = 10.0 ** (np.mean(floor) / 20.0)
        z = 1.0 + rho * np.exp(2j * np.pi * f_d * t)[None, :] + noise
        snrs.append(dp.process_frame(z, 0.0).snr_db)
    assert np.median(snrs) == pytest.approx(cfg.detect_snr_db, abs=2.0)


# ---- check --------------------------------------------------------------------------

def test_check_sim_ok(capsys):
    assert diag.main_check(["--source", "sim", "--seconds", "3", "--no-realtime"]) == 0
    out = capsys.readouterr().out
    lines = [l for l in out.splitlines() if l.startswith("[")]
    assert len(lines) == 3
    assert lines[-1].count("accroché") == 2 and "NON" not in lines[-1]
    floor = float(out.split("Plancher retenu (ton le moins bon) : ")[1].split()[0])
    assert -85.0 <= floor <= -60.0
    for c in ("-30", "-40", "-50"):
        assert f"couplage   {c} dB" in out
    assert "OK" in out


def _run_check_with(cfg, params, seconds=2):
    src = SimSource(cfg, "empty", params=params)
    return diag.run_check(cfg, src, seconds)


def test_check_detects_clipping(cfg, capsys):
    p, _, _ = scenario("empty")
    assert _run_check_with(cfg, replace(p, direct_dbfs=-2.0)) == 1
    out = capsys.readouterr().out
    assert "ÉCHEC" in out and "écrêtage" in out


def test_check_detects_missing_tones(cfg, capsys):
    p, _, _ = scenario("empty")
    assert _run_check_with(cfg, replace(p, direct_dbfs=-200.0, noise_rms_lsb=2.0)) == 1
    out = capsys.readouterr().out
    assert "ÉCHEC" in out and "n'est pas accroché" in out
    assert "non mesuré" in out


def test_check_range_uses_link(cfg, capsys):
    from radar.link import detection_range_m

    p, _, _ = scenario("empty")
    assert _run_check_with(cfg, p) == 0
    out = capsys.readouterr().out
    floor = float(out.split("Plancher retenu (ton le moins bon) : ")[1].split()[0])
    r40 = float(out.split("couplage   -40 dB :")[1].split()[0])
    freq = sum(cfg.tones_hz) / 2
    assert r40 == pytest.approx(detection_range_m(floor, coupling_db=-40.0, freq_hz=freq), rel=0.02)
    assert math.isfinite(r40)



def _frames_with_mains(cfg, n, m=0.001, sigma=1e-3, seed=5):
    """Two tones, slow-time noise, envelope lines at 50 and 100 Hz (~20 dB above the noise:
    below the Hann-sidelobe limit of the notch, F9.2)."""
    rng = np.random.default_rng(seed)
    t = np.arange(n) / cfg.slow_rate
    noise = sigma * (rng.standard_normal((2, n)) + 1j * rng.standard_normal((2, n)))
    am = 1.0 + m * np.cos(2 * np.pi * 50.0 * t + 0.3) + m * np.cos(2 * np.pi * 100.0 * t + 1.1)
    return (1.0 + noise) * am[None, :], 1.0 + noise


def test_floor_ignores_notched_lines(cfg):
    """Review F9.1: the floor uses the detector's noise bins (Doppler band minus --notch)."""
    notched = cfg.replace(notch_hz=(50.0, 100.0))
    fe_n, fe = diag.FloorEstimator(notched), diag.FloorEstimator(cfg)
    assert np.array_equal(np.asarray(fe_n.noise_bins), DopplerProcessor(notched).noise_bins)
    bias_n, bias = [], []
    for seed in range(8):
        z_lines, z_clean = _frames_with_mains(cfg, cfg.frame_len, seed=seed)
        ref = np.array(fe_n.floor_dbc(z_clean))
        bias_n.append(np.array(fe_n.floor_dbc(z_lines)) - ref)
        bias.append(np.array(fe.floor_dbc(z_lines)) - ref)
    assert abs(float(np.mean(bias_n))) < 0.15, np.mean(bias_n)
    assert float(np.mean(bias)) > 0.3, np.mean(bias)  # control: the lines bias an un-notched floor up


def test_spectrogram_noise_ignores_notched_lines(cfg):
    from radar.plot import doppler_spectrogram

    notched = cfg.replace(notch_hz=(50.0, 100.0))
    n = 16 * cfg.frame_len
    z_lines, z_clean = _frames_with_mains(cfg, n)
    bins = DopplerProcessor(notched).noise_bins

    def med_db(c, z):
        rec = {"z": z.astype(np.complex64), "locked": np.ones(z.shape, bool), "clip": np.zeros(n, np.float32),
               "index0": 0, "t0": 0.0, "slow_rate": cfg.slow_rate, "path": "x"}
        _, _, S = doppler_spectrogram(c, [rec])
        return float(np.median(S[bins[bins < S.shape[0]]]))

    ref = med_db(notched, z_clean)
    assert abs(med_db(notched, z_lines) - ref) < 0.15
    assert med_db(cfg, z_lines) - ref < -0.3  # control: un-notched noise is biased up, SNR down
