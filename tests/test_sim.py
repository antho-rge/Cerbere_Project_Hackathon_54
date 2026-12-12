import json
import time
from dataclasses import replace

import numpy as np
import pytest

from radar.config import C, RadarConfig
from radar.iqformat import cu8_to_complex
from radar.sim import SCENARIOS, IQSimulator, SimParams, Target, main, scenario

FS = 2_400_000


def _sim(name="approach", seed=0, **changes):
    p, tg, _ = scenario(name)
    p = replace(p, seed=seed, **changes)
    return IQSimulator(RadarConfig(), p, tg)


def test_deterministic_for_seed():
    a = _sim(seed=3).read(48_000)
    b = _sim(seed=3).read(48_000)
    c = _sim(seed=4).read(48_000)
    assert np.array_equal(a, b)
    assert not np.array_equal(a, c)


def test_chunking_independent():
    one = _sim(seed=1).read(240_000)
    s = _sim(seed=1)
    ten = np.concatenate([s.read(24_000) for _ in range(10)])
    assert np.array_equal(one, ten)
    # odd chunk sizes too
    s = _sim(seed=1)
    sizes = [1, 2399, 7, 50_000, 100_000, 87_593]
    odd = np.concatenate([s.read(n) for n in sizes])
    assert np.array_equal(one, odd)


def test_dtype_and_bounds():
    x = _sim().read(240_000)
    assert x.dtype == np.complex64 and x.shape == (240_000,)
    assert np.all(np.abs(x.real) <= 1.0) and np.all(np.abs(x.imag) <= 1.0)
    # strong signal without quantization is still clipped to +-1
    y = _sim(direct_dbfs=0.0, quantize=False).read(24_000)
    assert np.all(np.abs(y.real) <= 1.0) and np.all(np.abs(y.imag) <= 1.0)


def test_quantized_output_on_cu8_grid():
    x = _sim().read(24_000)
    u = np.round(x.real * 127.5 + 127.5)
    assert np.allclose(x.real * 127.5 + 127.5, u, atol=1e-4)


def test_spectrum_two_tones_at_level():
    cfg = RadarConfig()
    p = SimParams(seed=2)
    x = IQSimulator(cfg, p, []).read(240_000).astype(np.complex128)
    w = np.hanning(len(x))
    nfft = 4 * len(x)
    spec = np.abs(np.fft.fft(x * w, nfft)) / w.sum()
    freqs = np.fft.fftfreq(nfft, 1 / FS)
    for o in cfg.rx_offsets_hz:
        expected = o + p.cfo_hz
        sel = np.abs(freqs - expected) < 2000
        i = np.argmax(np.where(sel, spec, 0))
        assert abs(freqs[i] - expected) <= 20
        level = 20 * np.log10(spec[i])
        assert level == pytest.approx(p.direct_dbfs, abs=1.0)


def _slow_baseband(x, offset, spb=2400):
    n = np.arange(len(x))
    y = x.astype(np.complex128) * np.exp(-2j * np.pi * offset * n / FS)
    return y[: len(y) // spb * spb].reshape(-1, spb).mean(axis=1)


def test_weak_echo_sideline_level():
    cfg = RadarConfig()
    p, tg, _ = scenario("weak")
    assert p.echo_dbc_override == -70.0
    p = replace(p, noise_rms_lsb=0.0, quantize=False, phase_noise_rw=0.0, cfo_hz=0.0, cfo_drift_hz_s=0.0)
    x = IQSimulator(cfg, p, tg).read(FS)  # 1 s
    nfft = 16384
    f = np.fft.fftfreq(nfft, 1e-3)
    for tone, o in zip(cfg.tones_hz, cfg.rx_offsets_hz):
        z = _slow_baseband(x, o)
        w = np.hanning(len(z))
        s = np.abs(np.fft.fft(z * w, nfft))
        direct = s[np.abs(f) < 3].max()
        fd = 2 * 5.0 * tone / C  # approaching -> positive frequency
        sel = np.abs(f - fd) < 3
        i = np.argmax(np.where(sel, s, 0))
        assert abs(f[i] - fd) < 1.0
        assert 20 * np.log10(s[i] / direct) == pytest.approx(-70.0, abs=2.0)
        # no mirror line: echo is single-sided
        mirror = s[np.abs(f + fd) < 3].max()
        assert 20 * np.log10(mirror / direct) < -90


def test_echo_level_from_link_budget():
    cfg = RadarConfig()
    p = SimParams(noise_rms_lsb=0.0, quantize=False, phase_noise_rw=0.0, cfo_hz=0.0, cfo_drift_hz_s=0.0)
    x = IQSimulator(cfg, p, [Target(10.0, 0.0, t_start=0.5)]).read(FS)
    z = _slow_baseband(x, cfg.rx_offsets_hz[0])
    # before t_start: only direct; after: direct + echo at ~ -57.9 dBc
    before, after = z[100:450].mean(), z[600:].mean()
    echo = abs(after - before) / abs(before)
    assert 20 * np.log10(echo) == pytest.approx(-57.9, abs=0.5)


def test_truth_and_targets():
    p, tg, d = scenario("flyby")
    sim = IQSimulator(RadarConfig(), p, tg)
    assert sim.truth(0.0) == [(45.0, -5.0)]
    r, v = sim.truth(1.0)[0]
    assert r == pytest.approx(40.0) and v == -5.0
    assert sim.truth(9.0) == [(6.0, 0.0)]
    r, v = sim.truth(12.8)[0]
    assert r == pytest.approx(16.0) and v == 5.0
    assert sim.truth(d + 1) == []
    # range clamped at 1 m
    t = Target(2.0, -5.0)
    assert float(t.range_at(10.0)) == 1.0


@pytest.mark.parametrize("name", SCENARIOS)
def test_scenarios(name):
    p, tg, d = scenario(name)
    assert isinstance(p, SimParams) and d > 0
    x = IQSimulator(RadarConfig(), p, tg).read(24_000)
    assert np.all(np.isfinite(x))
    if name == "empty":
        assert tg == []
    if name == "walker":
        assert tg[0].rcs_m2 == 0.5


def test_unknown_scenario():
    with pytest.raises(ValueError):
        scenario("nope")


def test_legal_and_cw_profiles():
    for prof in ("legal", "cw"):
        cfg = RadarConfig.from_profile(prof)
        x = IQSimulator(cfg, SimParams(), [Target(20, -5)]).read(24_000)
        assert x.shape == (24_000,)


def test_cli_writes_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "f.cu8"
    assert main(["--scenario", "approach", "--seconds", "0.25", "--out", str(out), "--seed", "5"]) == 0
    raw = out.read_bytes()
    assert len(raw) == 2 * 600_000
    meta = json.loads((tmp_path / "f.cu8.json").read_text())
    assert meta["scenario"] == "approach" and meta["seed"] == 5 and meta["t0"] is None
    assert meta["sample_rate"] == FS and meta["rx_center_hz"] == 869.45e6
    assert meta["tones_hz"] == [868.95e6, 869.95e6] and meta["profile"] == "wide"
    # file content equals the simulator output
    p, tg, _ = scenario("approach")
    ref = IQSimulator(RadarConfig(), replace(p, seed=5), tg).read(600_000)
    assert np.array_equal(cu8_to_complex(raw), ref)


@pytest.mark.slow
def test_speed_at_least_twice_realtime():
    sim = _sim()
    sim.read(24_000)
    t0 = time.perf_counter()
    for _ in range(30):
        sim.read(240_000)
    elapsed = time.perf_counter() - t0
    assert elapsed < 3.0 / 2.0, f"3 s de signal en {elapsed:.2f} s"
