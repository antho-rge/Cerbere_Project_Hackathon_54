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
    # CPU time of this process (not wall clock): insensitive to the load of other processes
    sim = _sim()
    sim.read(24_000)
    t0 = time.process_time()
    for _ in range(30):
        sim.read(240_000)
    elapsed = time.process_time() - t0
    assert elapsed < 3.0 / 2.0, f"3 s de signal en {elapsed:.2f} s CPU"


def test_common_phase_exact_with_drift():
    # cfo + drift, far from t = 0: the float32 common phase must still match the model
    cfg = RadarConfig.from_profile("cw")
    p = SimParams(noise_rms_lsb=0.0, quantize=False, phase_noise_rw=0.0, cfo_hz=19_000.0, cfo_drift_hz_s=200.0)
    sim = IQSimulator(cfg, p, [])
    sim.read(int(3.0 * FS))
    x = sim.read(48_000).astype(np.complex128)
    t = 3.0 + np.arange(48_000) / FS
    o = cfg.rx_offsets_hz[0]
    ref = np.exp(2j * np.pi * (o * t + p.cfo_hz * t + 0.5 * p.cfo_drift_hz_s * t * t))
    ref *= 10 ** (p.direct_dbfs / 20) * np.exp(-2j * np.pi * cfg.tones_hz[0] * cfg.baseline_m / C)
    assert np.max(np.abs(x - ref)) < 1e-3 * np.abs(ref[0])


def test_velocity_zero_while_range_clamped():
    t = Target(2.0, -5.0)
    assert float(t.velocity_at(0.1)) == -5.0
    assert float(t.velocity_at(10.0)) == 0.0
    assert t.velocity_at(np.array([0.0, 0.5])).tolist() == [-5.0, 0.0]
    p, tg, _ = scenario("approach")
    sim = IQSimulator(RadarConfig(), p, tg)
    assert sim.truth(10.0) == [(1.0, 0.0)]


def test_new_params_default_off():
    p = SimParams()
    assert p.dc_offset_lsb == 0 and p.spur_offset_hz is None and p.tx_on_s == 0.0
    assert p.clock_ppm == 0.0


def test_clock_ppm_scales_tone_offsets():
    """clock_ppm: tone k received at o_k·(1 + ppm·1e-6) (+ the common CFO): the received tone
    spacing differs from the nominal one by ppm·1e-6·Δo (40 ppm × 1 MHz = 40 Hz for `wide`)."""
    cfg = RadarConfig()
    p = SimParams(clock_ppm=40.0, cfo_drift_hz_s=0.0, phase_noise_rw=0.0, noise_rms_lsb=0.0,
                  quantize=False, seed=3)
    x = IQSimulator(cfg, p, []).read(240_000)
    for o in cfg.rx_offsets_hz:
        z = _slow_baseband(x, o + p.cfo_hz)
        r = np.sum(z[1:] * np.conj(z[:-1]))
        f_res = np.angle(r) * 1000.0 / (2 * np.pi)
        assert f_res == pytest.approx(40e-6 * o, abs=0.05)


def _line_dbfs(x, f):
    t = np.arange(len(x)) / FS
    return 20 * np.log10(abs(np.mean(x.astype(np.complex128) * np.exp(-2j * np.pi * f * t))))


def test_dc_offset_and_spur():
    cfg = RadarConfig.from_profile("legal")
    p = SimParams(dc_offset_lsb=2 - 1j, spur_offset_hz=5_000.0, spur_dbfs=-50.0, seed=1)
    x = IQSimulator(cfg, p, []).read(240_000)
    dc = x.astype(np.complex128).mean() * 127.5
    assert abs(dc - (2 - 1j)) < 0.05
    assert _line_dbfs(x, 5_000.0) == pytest.approx(-50.0, abs=0.3)
    # the spur does not share the TX frequency offset; the tones still do
    assert _line_dbfs(x, cfg.rx_offsets_hz[0] + p.cfo_hz) == pytest.approx(p.direct_dbfs, abs=0.5)


def test_tx_on_delay():
    cfg = RadarConfig()
    p = SimParams(tx_on_s=0.0355, noise_rms_lsb=0.0, quantize=False, spur_offset_hz=3_000.0)
    x = IQSimulator(cfg, p, [Target(10.0, -5.0)]).read(240_000)
    n_on = int(0.0355 * FS)
    spur = 1e-3 * np.exp(2j * np.pi * 3_000.0 * np.arange(n_on) / FS)
    assert np.max(np.abs(x[:n_on] - spur)) < 1e-6  # only the spur before the TX is on
    a = 10 ** (p.direct_dbfs / 20)
    assert np.mean(np.abs(x[n_on + 1 :]) ** 2) == pytest.approx(2 * a * a, rel=0.01)  # two tones on


def test_cli_meta_with_complex_dc(tmp_path):
    from radar import sim as simmod

    out = tmp_path / "d.cu8"
    orig = simmod.scenario

    def with_dc(name):
        p, tg, d = orig(name)
        return replace(p, dc_offset_lsb=1.5 + 0.5j), tg, d

    simmod.scenario = with_dc
    try:
        assert main(["--scenario", "empty", "--seconds", "0.01", "--out", str(out)]) == 0
    finally:
        simmod.scenario = orig
    meta = json.loads((tmp_path / "d.cu8.json").read_text())
    assert meta["params"]["dc_offset_lsb"] == [1.5, 0.5]


# ---- B5: LoRa interferer -------------------------------------------------------------

def _lora_only(**changes):
    """LoRa bursts alone (no tones' impairments): difference with the same sim without bursts."""
    base = dict(quantize=False, noise_rms_lsb=0.0, phase_noise_rw=0.0, seed=5)
    p, _, _ = scenario("empty")
    on = IQSimulator(RadarConfig(), replace(p, lora_bursts=True, **base, **changes), [])
    off = IQSimulator(RadarConfig(), replace(p, **base, **changes), [])
    return on, off


def test_lora_off_by_default_and_params_ignored_when_off():
    assert SimParams().lora_bursts is False
    a = _sim(seed=2).read(48_000)
    b = _sim(seed=2, lora_dbfs=0.0, lora_bw_hz=250e3, lora_sf=7).read(48_000)
    assert np.array_equal(a, b)


def test_lora_deterministic_and_chunking_independent():
    one = _sim("lora", seed=1).read(1_200_000)
    s = _sim("lora", seed=1)
    sizes = [1, 2399, 7, 600_000, 100_000, 497_593]
    assert np.array_equal(one, np.concatenate([s.read(n) for n in sizes]))
    assert not np.array_equal(one, _sim("lora", seed=2).read(1_200_000))
    assert not np.array_equal(one, _sim("approach", seed=1, echo_dbc_override=-60.0).read(1_200_000))


def test_lora_level_duty_and_band():
    on, off = _lora_only(lora_dbfs=-20.0, lora_period_s=1.0, lora_burst_s=0.3, lora_start_s=0.25)
    d = on.read(2 * FS).astype(np.complex128) - off.read(2 * FS).astype(np.complex128)
    active = np.abs(d) > 1e-3
    assert active.mean() == pytest.approx(0.3, abs=1e-3)
    t_on = np.flatnonzero(active) / FS
    assert t_on[0] == pytest.approx(0.25, abs=1e-5) and t_on[-1] == pytest.approx(1.55, abs=1e-5)
    assert 20 * np.log10(np.abs(d[active]).mean()) == pytest.approx(-20.0, abs=0.01)  # constant envelope
    # instantaneous frequency sweeps 75 kHz +- 62.5 kHz, with continuous phase
    seg = d[int(0.4 * FS) : int(0.5 * FS)]
    step = np.angle(seg[1:] * np.conj(seg[:-1]))
    f_inst = step * FS / (2 * np.pi)
    assert f_inst.min() >= 75e3 - 62.5e3 - 100 and f_inst.max() <= 75e3 + 62.5e3 + 100
    assert f_inst.min() < 75e3 - 60e3 and f_inst.max() > 75e3 + 60e3
    # no phase jump: the sample-to-sample step never changes by more than one sweep wrap
    assert np.abs(np.diff(step)).max() <= 2 * np.pi * 125e3 / FS + 1e-6


def test_lora_preamble_upchirps_then_data_symbols():
    sf, bw = 9, 125e3
    on, off = _lora_only(lora_sf=sf, lora_bw_hz=bw, lora_start_s=0.0, lora_offset_hz=0.0)
    d = on.read(FS // 5).astype(np.complex128) - off.read(FS // 5).astype(np.complex128)
    ts = (1 << sf) / bw
    f_inst = np.angle(d[1:] * np.conj(d[:-1])) * FS / (2 * np.pi)
    starts = np.round(np.arange(12) * ts * FS).astype(int) + 5
    f0 = f_inst[starts]
    assert np.all(f0[:8] < -bw / 2 + 2000)  # preamble: each symbol starts at -BW/2
    assert np.any(f0[8:] > -bw / 2 + 5000)  # data: cyclically shifted chirps


@pytest.mark.parametrize("bad", [
    dict(lora_sf=0), dict(lora_bw_hz=0.0), dict(lora_burst_s=2.0), dict(lora_start_s=1.0),
    dict(lora_offset_hz=1.15e6),
])
def test_lora_invalid_params(bad):
    p, tg, _ = scenario("lora")
    with pytest.raises(ValueError):
        IQSimulator(RadarConfig(), replace(p, **bad), tg)


def test_cli_lora_flag(tmp_path):
    out = tmp_path / "x.cu8"
    assert main(["--scenario", "empty", "--seconds", "0.5", "--lora", "--out", str(out)]) == 0
    meta = json.loads((tmp_path / "x.cu8.json").read_text())
    assert meta["params"]["lora_bursts"] is True


def test_cli_missing_config_is_usage_error(tmp_path, capsys):
    """Review F8: --config absent -> French message and code 2, no traceback, no output file."""
    out = tmp_path / "x.cu8"
    assert main(["--config", str(tmp_path / "absent.json"), "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert "radar sim : configuration" in err and "absent.json" in err
    assert not out.exists()
