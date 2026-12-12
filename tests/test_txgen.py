from pathlib import Path

import numpy as np
import pytest

from radar import txgen
from radar.config import PROFILES, RadarConfig


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_buffer_length_integer_periods(profile):
    cfg = RadarConfig.from_profile(profile)
    n = txgen.tx_buffer_length(cfg.tx_offsets_hz, cfg.tx_sample_rate)
    assert n % 131072 == 0
    for o in cfg.tx_offsets_hz:
        assert (n * int(round(o))) % cfg.tx_sample_rate == 0


def test_buffer_length_known_values():
    assert txgen.tx_buffer_length([-725e3, 275e3], 2_000_000) == 5 * 131072
    assert txgen.tx_buffer_length([0.0], 2_000_000) == 131072
    assert txgen.tx_buffer_length([1000.0], 2_000_000) == 125 * 131072


def test_non_khz_offset_rejected():
    with pytest.raises(ValueError):
        txgen.tx_buffer_length([100_500.0], 2_000_000)
    with pytest.raises(ValueError):
        txgen.make_tone_buffer([100_000.0, 37.0], 2_000_000)


def test_m_too_large_rejected():
    # 1 kHz offset at an odd sample rate: no N = 131072·m with m ≤ 125
    with pytest.raises(ValueError):
        txgen.tx_buffer_length([1000.0], 2_000_003)


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_amplitude_and_range(profile):
    cfg = RadarConfig.from_profile(profile)
    buf = txgen.make_tone_buffer(cfg.tx_offsets_hz, cfg.tx_sample_rate)
    assert buf.dtype == np.int8
    assert np.abs(buf.astype(np.int16)).max() <= 127
    x = buf[0::2].astype(np.float64) + 1j * buf[1::2]
    amp = 120 // cfg.n_tones
    for o in cfg.tx_offsets_hz:
        n = np.arange(len(x))
        a = np.abs(np.mean(x * np.exp(-2j * np.pi * o * n / cfg.tx_sample_rate)))
        assert a == pytest.approx(amp, rel=0.01)


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_seamless_loop_spectrum(profile):
    cfg = RadarConfig.from_profile(profile)
    fs = cfg.tx_sample_rate
    buf = txgen.make_tone_buffer(cfg.tx_offsets_hz, fs)
    x = buf[0::2].astype(np.float64) + 1j * buf[1::2]
    y = np.tile(x, 3)
    spec = np.abs(np.fft.fft(y)) ** 2
    tone_bins = [int(round(o * len(y) / fs)) % len(y) for o in cfg.tx_offsets_hz]
    carrier = min(spec[b] for b in tone_bins)
    rest = spec.copy()
    rest[tone_bins] = 0.0
    assert 10 * np.log10(rest.max() / carrier) < -40.0


def test_write_tone_file_explicit_path(tmp_path):
    cfg = RadarConfig.from_profile("legal")
    p = txgen.write_tone_file(cfg, tmp_path / "t.cs8")
    assert p == tmp_path / "t.cs8"
    data = np.fromfile(p, dtype=np.int8)
    assert np.array_equal(data, txgen.make_tone_buffer(cfg.tx_offsets_hz, cfg.tx_sample_rate))


def test_write_tone_file_default_path(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = RadarConfig.from_profile("cw")
    p = txgen.write_tone_file(cfg)
    assert p.parent == tmp_path / ".cache" / "radar"
    assert p.name.startswith("tones_") and p.suffix == ".cs8"
    assert p.stat().st_size == 2 * txgen.tx_buffer_length(cfg.tx_offsets_hz, cfg.tx_sample_rate)
    # fingerprint depends on the offsets
    assert txgen.default_tone_path(RadarConfig.from_profile("wide")) != p


def test_build_command_exact(tmp_path, monkeypatch):
    monkeypatch.delenv("RADAR_HACKRF_BIN", raising=False)
    cfg = RadarConfig.from_profile("wide")
    f = tmp_path / "t.cs8"
    assert txgen.build_command(cfg, f) == [
        "hackrf_transfer", "-t", str(f), "-R", "-f", "869675000",
        "-s", "2000000", "-b", "1750000", "-a", "0", "-x", "30",
    ]
    monkeypatch.setenv("RADAR_HACKRF_BIN", "/opt/fake")
    assert txgen.build_command(cfg, f)[0] == "/opt/fake"


def test_build_command_amp(tmp_path):
    cfg = RadarConfig.from_profile("wide").replace(tx_amp_enable=True)
    with pytest.raises(ValueError):
        txgen.build_command(cfg, tmp_path / "t.cs8")
    cmd = txgen.build_command(cfg, tmp_path / "t.cs8", allow_amp=True)
    assert cmd[cmd.index("-a") + 1] == "1"


def test_main_txgen(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "f.cs8"
    assert txgen.main(["--out", str(out), "--profile", "legal"]) == 0
    s = capsys.readouterr().out
    assert out.exists()
    assert "durée" in s and "-f 869850000" in s


def test_main_txgen_bad_offset(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rc = txgen.main(["--out", str(tmp_path / "f.cs8"), "--tones", "869.8505e6", "--profile", "cw"])
    assert rc == 1
    assert not (tmp_path / "f.cs8").exists()


def test_empty_offsets_rejected():
    """#19: an empty tone list used to return 131072."""
    with pytest.raises(ValueError):
        txgen.tx_buffer_length([], 2_000_000)
    with pytest.raises(ValueError):
        txgen.make_tone_buffer([], 2_000_000)


@pytest.mark.parametrize("amp", [0, -10])
def test_non_positive_amplitude_rejected(amp):
    """#19: amplitude ≤ 0 used to give a silent or sign-inverted buffer."""
    with pytest.raises(ValueError):
        txgen.make_tone_buffer([50_000.0], 2_000_000, amplitude=amp)
