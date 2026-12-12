import math
import time

import numpy as np
import pytest

from radar.channelizer import Channelizer, ChannelizerOutput
from radar.config import RadarConfig
from radar.iqformat import complex_to_cu8, cu8_to_complex

FS = 2_400_000
CFO_HZ = 7_300.0
DRIFT_HZ_S = 2.0
AMP = 0.25
NOISE_LSB = 0.7


def cfg_wide() -> RadarConfig:
    return RadarConfig.from_profile("wide")


def true_offset(t, cfo_hz=CFO_HZ):
    return cfo_hz + DRIFT_HZ_S * np.asarray(t)


def make_signal(cfg, duration_s, *, seed=0, amp_fn=None, quantize=True, cfo_hz=CFO_HZ, tone_shift_hz=None,
                drift_hz_s=DRIFT_HZ_S):
    """Tones at the nominal rx offsets + common CFO with linear drift + noise, as seen after cu8."""
    n = int(round(duration_s * FS))
    t = np.arange(n) / FS
    common = 2 * np.pi * (cfo_hz * t + 0.5 * drift_hz_s * t * t)
    x = np.zeros(n, dtype=np.complex128)
    for k, o in enumerate(cfg.rx_offsets_hz):
        a = AMP if amp_fn is None else amp_fn(k, t)
        o = o + (tone_shift_hz[k] if tone_shift_hz else 0.0)
        x += a * np.exp(1j * (2 * np.pi * o * t + common + 0.7 * k))
    rng = np.random.default_rng(seed)
    sigma = NOISE_LSB / 127.5
    x += sigma * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    if quantize:
        return cu8_to_complex(complex_to_cu8(x))
    return x.astype(np.complex64)


def run_chunks(ch, x, sizes):
    outs = []
    i = 0
    for s in sizes:
        outs.append(ch.process(x[i : i + s]))
        i += s
    assert i == x.size
    z = np.concatenate([o.z for o in outs], axis=1)
    locked = np.concatenate([o.locked for o in outs], axis=1)
    return z, locked, outs


@pytest.fixture(scope="module")
def sig2s():
    return make_signal(cfg_wide(), 2.0)


@pytest.fixture(scope="module")
def nominal(sig2s):
    ch = Channelizer(cfg_wide())
    return run_chunks(ch, sig2s, [240_000] * 20)


def test_output_shape_and_types(nominal):
    z, locked, outs = nominal
    assert z.shape == (2, 2000)
    assert locked.shape == (2, 2000)
    o = outs[0]
    assert isinstance(o, ChannelizerOutput)
    assert o.z.dtype == np.complex64 and o.z.shape == (2, 100)
    assert o.locked.dtype == bool
    assert len(o.level_dbfs) == 2 and len(o.freq_offset_hz) == 2
    assert all(isinstance(v, float) for v in o.level_dbfs + o.freq_offset_hz)


def test_length_not_multiple_raises():
    ch = Channelizer(cfg_wide())
    with pytest.raises(ValueError):
        ch.process(np.zeros(2401, dtype=np.complex64))


def test_empty_input():
    ch = Channelizer(cfg_wide())
    o = ch.process(np.zeros(0, dtype=np.complex64))
    assert o.z.shape == (2, 0) and o.locked.shape == (2, 0)
    assert o.level_dbfs == (-200.0, -200.0)
    assert o.clip_fraction == 0.0


def test_first_nominal_block_is_locked(nominal):
    z, locked, _ = nominal
    assert locked.all()


def test_frequency_estimate_follows_truth(nominal):
    _, _, outs = nominal
    for i, o in enumerate(outs):
        t_end = (i + 1) * 0.1
        for k in range(2):
            assert abs(o.freq_offset_hz[k] - true_offset(t_end)) < 10.0, (i, k, o.freq_offset_hz)


def test_envelope_constant(nominal):
    z, _, _ = nominal
    env = np.abs(z[:, 100:])
    rel = env / env.mean(axis=1, keepdims=True) - 1
    assert np.max(np.abs(rel)) < 0.01


def test_level_dbfs(nominal):
    _, _, outs = nominal
    expected = 20 * math.log10(AMP)
    for o in outs:
        for lv in o.level_dbfs:
            assert abs(lv - expected) < 0.5


def test_level_large_offset():
    # stage-1 droop compensation: the level stays right even far from the nominal offset
    cfg = cfg_wide()
    x = make_signal(cfg, 0.5, seed=3, cfo_hz=19_000.0)
    ch = Channelizer(cfg)
    _, _, outs = run_chunks(ch, x, [240_000] * 5)
    for o in outs:
        for k in range(2):
            assert abs(o.level_dbfs[k] - 20 * math.log10(AMP)) < 0.2
            assert abs(o.freq_offset_hz[k] - 19_000.0) < 10


def test_amplitude_modulation_recovered():
    cfg = cfg_wide()
    m, fm = 0.01, 30.0
    x = make_signal(cfg, 1.2, seed=1, amp_fn=lambda k, t: AMP * (1 + m * np.cos(2 * np.pi * fm * t)))
    ch = Channelizer(cfg)
    z, locked, _ = run_chunks(ch, x, [240_000] * 12)
    assert locked.all()
    ts = (np.arange(z.shape[1]) + 0.5) / 1000.0
    sel = slice(100, 1100)  # one second after acquisition -> integer number of periods
    for k in range(2):
        env = np.abs(z[k, sel]).astype(np.float64)
        a = env / env.mean() - 1
        amp = 2 * abs(np.mean(a * np.exp(-2j * np.pi * fm * ts[sel])))
        assert abs(amp - m) < 0.1 * m, amp


def test_other_tone_does_not_leak_into_envelope():
    # Received spacing differs from Δf by ~20 Hz (clock ppm) and the common offset is large:
    # the other tone, folded by the stage-1 decimation, must not show up as a 20 Hz envelope line.
    cfg = cfg_wide()
    x = make_signal(cfg, 2.1, seed=6, cfo_hz=17_000.0, tone_shift_hz=(0.0, 20.0))
    ch = Channelizer(cfg)
    z, locked, _ = run_chunks(ch, x, [240_000] * 21)
    assert locked.all()
    sel = slice(100, 2100)
    ts = np.arange(z.shape[1])[sel] / 1000.0
    for k in range(2):
        env = np.abs(z[k, sel]).astype(np.float64)
        a = env / env.mean() - 1
        line = 2 * abs(np.mean(a * np.exp(-2j * np.pi * 20.0 * ts)))
        assert line < 1e-4, line  # < -80 dBc (a single 24-tap boxcar gives ~2e-2)


@pytest.mark.parametrize(
    "sizes",
    [
        [4_800_000],
        [24_000] * 200,
        [7_200, 4_800] * 400,  # internal blocks straddle calls
    ],
    ids=["1x4.8M", "200x24k", "irregular"],
)
def test_chunking_invariance(sig2s, nominal, sizes):
    z_ref, locked_ref, outs_ref = nominal
    ch = Channelizer(cfg_wide())
    z, locked, outs = run_chunks(ch, sig2s, sizes)
    assert z.shape == z_ref.shape
    s = slice(100, None)  # skip the acquisition transient (first internal block)
    err = np.max(np.abs(z[:, s] - z_ref[:, s])) / np.max(np.abs(z_ref[:, s]))
    assert err < 1e-4
    np.testing.assert_array_equal(locked[:, s], locked_ref[:, s])
    np.testing.assert_allclose(outs[-1].freq_offset_hz, outs_ref[-1].freq_offset_hz, atol=1e-3)


def test_small_chunks_unlocked_zero_before_acquisition(sig2s):
    ch = Channelizer(cfg_wide())
    z, locked, outs = run_chunks(ch, sig2s[:240_000], [24_000] * 10)
    assert not locked[:, :90].any()
    assert np.all(z[:, :90] == 0)
    assert outs[0].level_dbfs == (-200.0, -200.0)
    assert outs[0].freq_offset_hz == (0.0, 0.0)
    # acquisition completes with the 10th call: its samples come out locked
    assert locked[:, 90:].all()
    assert np.all(np.abs(z[:, 90:]) > 0.2)


def test_lock_loss_and_reacquisition():
    cfg = cfg_wide()
    drop = 10 ** (-30 / 20)

    def amp_fn(k, t):
        if k == 0:
            return AMP
        return np.where((t >= 1.0) & (t < 1.5), AMP * drop, AMP)

    x = make_signal(cfg, 2.5, seed=2, amp_fn=amp_fn)
    ch = Channelizer(cfg)
    z, locked, outs = run_chunks(ch, x, [240_000] * 25)
    assert locked[0].all()  # the other tone is untouched
    assert locked[1, :1000].all()
    assert not locked[1, 1000:1500].any()
    assert locked[1, 1500:].all()  # re-acquired as soon as it comes back
    for i in range(15, 25):
        assert abs(outs[i].freq_offset_hz[1] - true_offset((i + 1) * 0.1)) < 10.0
    env = np.abs(z[1, 1600:])
    assert np.max(np.abs(env / env.mean() - 1)) < 0.01


def test_lock_loss_with_small_chunks():
    cfg = cfg_wide()
    drop = 10 ** (-30 / 20)
    x = make_signal(cfg, 2.0, seed=4, amp_fn=lambda k, t: np.where((k == 1) & (t >= 0.8) & (t < 1.2), AMP * drop, AMP))
    ch = Channelizer(cfg)
    z, locked, _ = run_chunks(ch, x, [24_000] * 200)
    assert not locked[1, 900:1200].any()
    assert locked[1, 1300:].all()
    assert locked[0, 100:].all()


def test_clip_fraction():
    ch = Channelizer(cfg_wide())
    u = np.full(2 * 4800, 128, dtype=np.uint8)
    u[0:200:2] = 255  # 100 I samples at +1
    u[1:61:2] = 0  # 30 Q samples at -1
    x = cu8_to_complex(u)
    o = ch.process(x)
    assert o.clip_fraction == pytest.approx(130 / (2 * 4800))
    o = ch.process(np.full(2400, 0.5 + 0.5j, dtype=np.complex64))
    assert o.clip_fraction == 0.0


def test_reset_restarts_cleanly(sig2s):
    ch = Channelizer(cfg_wide())
    a = ch.process(sig2s[:480_000])
    ch.process(sig2s[480_000:720_000])
    ch.reset()
    b = ch.process(sig2s[:480_000])
    np.testing.assert_array_equal(a.z, b.z)
    np.testing.assert_array_equal(a.locked, b.locked)


def test_single_tone_profile():
    cfg = RadarConfig.from_profile("cw")
    x = make_signal(cfg, 0.5, seed=5)
    ch = Channelizer(cfg)
    z, locked, outs = run_chunks(ch, x, [240_000] * 5)
    assert z.shape == (1, 500) and locked.all()
    assert abs(outs[-1].freq_offset_hz[0] - true_offset(0.5)) < 10


@pytest.mark.slow
def test_throughput_realtime(sig2s):
    ch = Channelizer(cfg_wide())
    ch.process(sig2s[:240_000])  # warm-up
    best = float("inf")
    for _ in range(3):  # best of 3: the machine may be loaded by other processes
        ch.reset()
        t0 = time.perf_counter()
        for i in range(0, sig2s.size, 240_000):
            ch.process(sig2s[i : i + 240_000])
        best = min(best, time.perf_counter() - t0)
    assert best < 2.0 / 5.0, f"{best:.3f} s pour 2 s de signal"


def _pure_tones(cfg, n, shift_hz, amp=AMP, seed=0):
    t = np.arange(n) / FS
    x = sum(amp * np.exp(2j * np.pi * (o + shift_hz) * t) for o in cfg.rx_offsets_hz)
    rng = np.random.default_rng(seed)
    x = x + NOISE_LSB / 127.5 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    return x.astype(np.complex64)


def test_acquisition_interpolation_bounded_at_band_edge():
    # carrier just beyond the ±40 kHz search band: the acquisition must not extrapolate
    # outside the band (it reached 40 006.8 Hz for a tone at 40 010 Hz before the fix)
    from radar.channelizer import ACQ_NFFT, ACQ_SEARCH_HZ, _ToneTracker

    tr = _ToneTracker(100e3, 1e3, 24, float(FS), 100, 100)
    df = 100e3 / ACQ_NFFT
    for shift in (40_003.0, 40_010.0, -40_010.0, 40_050.0, 45_000.0):
        n = tr.block1
        t = np.arange(n) / 100e3
        y = (AMP * np.exp(2j * np.pi * shift * t)).astype(np.complex64)
        f, _ = tr._acquire(y)
        assert abs(f) <= ACQ_SEARCH_HZ + 0.5 * df, (shift, f)
    # inside the band the interpolation still refines to a fraction of a bin
    t = np.arange(tr.block1) / 100e3
    f, ok = tr._acquire((AMP * np.exp(2j * np.pi * 12_345.6 * t)).astype(np.complex64))
    assert ok and abs(f - 12_345.6) < 0.2 * df


# ---- end to end: simulator -> channelizer -> doppler --------------------------------


def _e2e(cfg, params, targets, seconds, skip_s=1.0):
    """Detections of every frame starting after skip_s (radar.doppler on the channelizer output)."""
    from radar.doppler import DopplerProcessor
    from radar.sim import IQSimulator

    sim = IQSimulator(cfg, params, targets)
    ch = Channelizer(cfg)
    outs = [ch.process(sim.read(240_000)) for _ in range(int(round(seconds * 10)))]
    z = np.concatenate([o.z for o in outs], axis=1)
    locked = np.concatenate([o.locked for o in outs], axis=1)
    dp = DopplerProcessor(cfg)
    dets = []
    first = -(-int(skip_s * cfg.slow_rate) // cfg.hop) * cfg.hop
    for s in range(first, z.shape[1] - cfg.frame_len + 1, cfg.hop):
        e = s + cfg.frame_len
        dets.append(dp.process_frame(z[:, s:e], (s + cfg.frame_len / 2) / cfg.slow_rate, locked=bool(locked[:, s:e].all())))
    return dets, z, locked


def _line(z_k, f_hz, sel):
    env = np.abs(z_k[sel]).astype(np.float64)
    a = env / env.mean() - 1
    ts = np.arange(a.size) / 1000.0
    return 2 * abs(np.mean(a * np.exp(-2j * np.pi * f_hz * ts)))


def test_dc_residual_removed_legal_envelope():
    # legal profile, common offset -20 020 Hz: the RTL-SDR DC folds to ~-20 kHz at 100 kHz,
    # i.e. ~20 Hz from the tone. Before the fix: 20 Hz envelope line at ~-61 dBc (5 LSB DC).
    cfg = RadarConfig.from_profile("legal")
    x = _pure_tones(cfg, 1_200_000 + 2_400_000, -20_020.0, seed=7)
    x = x + np.complex64((5.0 + 2.0j) / 127.5)
    ch = Channelizer(cfg)
    z, locked, outs = run_chunks(ch, x, [240_000] * 15)
    assert locked[:, 500:].all()
    sel = slice(500, 1500)
    for k in range(2):
        assert _line(z[k], 20.0, sel) < 1e-4  # < -80 dBc
        assert abs(outs[-1].level_dbfs[k] - 20 * math.log10(AMP)) < 0.1


@pytest.mark.parametrize("dc_lsb", [2.0, 5.0 - 3.0j])
def test_e2e_legal_empty_with_dc_no_false_alarm(dc_lsb):
    # review #4: 81 % (2 LSB) to 100 % (5 LSB) false detections at ~+20 Hz before the fix
    from radar.sim import SimParams

    cfg = RadarConfig.from_profile("legal")
    p = SimParams(cfo_hz=-20_020.0, dc_offset_lsb=dc_lsb, seed=3)
    dets, _, _ = _e2e(cfg, p, [], 4.0)
    assert len(dets) >= 20
    assert sum(d.detected for d in dets) == 0, [(d.doppler_hz, d.snr_db) for d in dets if d.detected]


# ---- strong frequency drift (review #5) ------------------------------------------------


@pytest.fixture(scope="module")
def drift200():
    cfg = cfg_wide()
    x = make_signal(cfg, 3.0, seed=11, cfo_hz=20_000.0, drift_hz_s=200.0)
    z, locked, outs = run_chunks(Channelizer(cfg), x, [240_000] * 30)
    return x, z, locked, outs


def test_strong_drift_no_envelope_lines(drift200):
    # 200 Hz/s (cold start): a first-order loop with a stepped NCO left 10/20/30 Hz lines
    # at ~-60 dBc in |z_k|; required < -80 dBc
    _, z, locked, _ = drift200
    assert locked.all()
    sel = slice(1000, 3000)
    for k in range(2):
        for f in (10.0, 20.0, 30.0):
            assert _line(z[k], f, sel) < 1e-4, (k, f, 20 * math.log10(_line(z[k], f, sel)))


def test_strong_drift_frequency_and_rate_tracked(drift200):
    _, _, _, outs = drift200
    for i in range(10, 30):
        for k in range(2):
            assert abs(outs[i].freq_offset_hz[k] - (20_000.0 + 200.0 * (i + 1) * 0.1)) < 1.0
    # no stepped-NCO droop jumps: level stays put
    for o in outs[10:]:
        for lv in o.level_dbfs:
            assert abs(lv - 20 * math.log10(AMP)) < 0.05


def test_strong_drift_chunking_invariance(drift200):
    x, z_ref, locked_ref, _ = drift200
    z, locked, _ = run_chunks(Channelizer(cfg_wide()), x, [7_200, 4_800] * 600)
    s = slice(100, None)
    err = np.max(np.abs(z[:, s] - z_ref[:, s])) / np.max(np.abs(z_ref[:, s]))
    assert err < 1e-4
    np.testing.assert_array_equal(locked[:, s], locked_ref[:, s])


def test_e2e_empty_with_strong_drift_no_false_alarm():
    # review #5: 35/35 frames falsely detected at 10 Hz (v_min = 1 m/s) before the fix
    from dataclasses import replace as dc_replace

    from radar.sim import scenario

    cfg = dc_replace(cfg_wide(), v_min_mps=1.0)
    p, tg, _ = scenario("empty")
    dets, _, _ = _e2e(cfg, dc_replace(p, cfo_hz=20_000.0, cfo_drift_hz_s=200.0, seed=1), tg, 4.0)
    assert len(dets) >= 20
    assert sum(d.detected for d in dets) == 0, [(d.doppler_hz, d.snr_db) for d in dets if d.detected]


def test_e2e_weak_with_strong_drift_still_detected():
    # review #5: the 10 Hz artefact blinded the radar (all frames slow_clutter) before the fix
    from dataclasses import replace as dc_replace

    from radar.sim import scenario

    cfg = cfg_wide()
    p, tg, _ = scenario("weak")
    dets, _, _ = _e2e(cfg, dc_replace(p, cfo_drift_hz_s=200.0, seed=2), tg, 4.0)
    assert len(dets) >= 20
    assert not any(d.reason == "slow_clutter" for d in dets)
    assert sum(d.detected for d in dets) >= 0.9 * len(dets)
    good = [d for d in dets if d.detected]
    assert all(abs(d.doppler_hz - 29.0) < 1.5 for d in good), [d.doppler_hz for d in good]


# ---- lock on a weak spur before the transmitter is switched on (review #12) -----------


def test_relock_from_weak_spur_when_tx_appears():
    # block 0: spur at o+5000 Hz (-60 dBFS) only; then the real carrier at o+7050 Hz (-12 dBFS).
    # Before the fix the tracker stayed locked on the spur (delta ~5040 Hz, level ~-55 dBFS).
    cfg = cfg_wide()
    n = 240_000 * 25
    t = np.arange(n) / FS
    x = np.zeros(n, dtype=np.complex128)
    for o in cfg.rx_offsets_hz:
        x += 1e-3 * np.exp(2j * np.pi * (o + 5_000.0) * t)
        x += np.where(t >= 0.1, 10 ** (-12 / 20), 0.0) * np.exp(2j * np.pi * (o + 7_050.0) * t)
    rng = np.random.default_rng(9)
    x += NOISE_LSB / 127.5 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    ch = Channelizer(cfg)
    z, locked, outs = run_chunks(ch, x.astype(np.complex64), [240_000] * 25)
    assert abs(outs[0].freq_offset_hz[0] - 5_000.0) < 10  # first lock on the spur (only signal)
    # the periodic check (once per second) fires at the end of block 10 at the latest
    assert not locked[:, 1000:1100].any()  # the check block is flagged unlocked
    assert locked[:, 1200:].all()
    for o in outs[12:]:
        for k in range(2):
            assert abs(o.freq_offset_hz[k] - 7_050.0) < 1.0
            assert abs(o.level_dbfs[k] + 12.0) < 0.2


def test_e2e_spur_before_tx_on():
    # simulator: CW spur 2 kHz below where tone 0 will appear, TX switched on at 0.35 s
    from dataclasses import replace as dc_replace

    from radar.sim import IQSimulator, scenario

    cfg = cfg_wide()
    p, tg, _ = scenario("approach")
    p = dc_replace(p, spur_offset_hz=cfg.rx_offsets_hz[0] + p.cfo_hz - 2_000.0, spur_dbfs=-60.0, tx_on_s=0.35, seed=4,
                   echo_dbc_override=-50.0)
    sim = IQSimulator(cfg, p, tg)
    ch = Channelizer(cfg)
    outs = [ch.process(sim.read(240_000)) for _ in range(30)]
    assert abs(outs[0].freq_offset_hz[0] - (p.cfo_hz - 2_000.0)) < 10  # locked on the spur first
    locked = np.concatenate([o.locked for o in outs], axis=1)
    assert locked[:, 1200:].all()
    for i in range(12, 30):
        for k in range(2):
            assert abs(outs[i].freq_offset_hz[k] - (p.cfo_hz + p.cfo_drift_hz_s * (i + 1) * 0.1)) < 2.0
    # and the radar then detects the approaching target
    from radar.doppler import DopplerProcessor

    z = np.concatenate([o.z for o in outs], axis=1)
    dp = DopplerProcessor(cfg)
    dets = [dp.process_frame(z[:, s : s + 512], 0.0, locked=True) for s in range(1280, 3000 - 512 + 1, 128)]
    assert all(d.detected and abs(d.doppler_hz - 29.0) < 1.5 for d in dets), [(d.detected, d.doppler_hz) for d in dets]


# ---- review F6: periodic check compares droop-corrected levels ----------------------------

def _tone_and_spur(tone_hz, spur_hz, spur_rel_db, seconds=3.0, spur_on_s=0.5, tone_dbfs=-12.0, seed=1):
    """`cw` profile: tone at o + tone_hz, CW spur at o + spur_hz switched on at spur_on_s."""
    cfg = RadarConfig.from_profile("cw")
    o = cfg.rx_offsets_hz[0]
    n = int(seconds * FS)
    t = np.arange(n) / FS
    a = 10 ** (tone_dbfs / 20)
    x = a * np.exp(2j * np.pi * (o + tone_hz) * t)
    x += np.where(t >= spur_on_s, a * 10 ** (spur_rel_db / 20), 0.0) * np.exp(2j * np.pi * (o + spur_hz) * t + 0.3j)
    rng = np.random.default_rng(seed)
    x += (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * NOISE_LSB / 127.5
    ch = Channelizer(cfg)
    states = []
    for i in range(0, n, 240_000):
        out = ch.process(x[i:i + 240_000].astype(np.complex64))
        states.append((bool(out.locked[0].all()), out.freq_offset_hz[0]))
    return states


def test_check_ignores_spur_only_4db_stronger_than_edge_tone():
    """Tone tracked at +38 kHz (CIC droop −6.6 dB) and a spur at 0 Hz only +4 dB stronger in RF:
    raw spectra put it 10.6 dB above, which used to drop the tone for the spur (lock lost at the
    first check after the spur, then locked on 0 Hz)."""
    states = _tone_and_spur(38_000.0, 0.0, 4.0)
    assert all(locked for locked, _ in states)
    assert all(abs(f - 38_000.0) < 50.0 for _, f in states)


def test_check_reacquires_spur_15db_stronger():
    states = _tone_and_spur(38_000.0, 0.0, 15.0)
    assert all(abs(f - 38_000.0) < 50.0 for _, f in states[:10])
    assert not all(locked for locked, _ in states[10:12])  # one block flagged at the check
    assert all(abs(f) < 50.0 for _, f in states[13:]) and all(locked for locked, _ in states[13:])


def test_check_reacquires_edge_spur_stronger_in_rf():
    """Symmetric case: tone at 0 Hz, spur at +38 kHz 12 dB stronger in RF (only ~5 dB in the raw
    spectrum): the corrected check sees it and re-acquires."""
    states = _tone_and_spur(0.0, 38_000.0, 12.0)
    assert all(abs(f) < 50.0 for _, f in states[:10])
    assert all(abs(f - 38_000.0) < 50.0 for _, f in states[13:])
