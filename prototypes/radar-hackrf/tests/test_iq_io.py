import numpy as np
import pytest

from radar_hackrf.iq_io import guess_format, read_iq, read_siq, write_iq, write_siq


def test_cs8_bytes_decode_as_signed_pairs(tmp_path):
    path = tmp_path / "a.cs8"
    np.array([127, -128, 0, 64], dtype=np.int8).tofile(path)
    samples = read_iq(path).samples
    assert samples.size == 2
    assert samples[0] == pytest.approx(127 / 128 - 1j, abs=1e-6)
    assert samples[1] == pytest.approx(0.5j, abs=1e-6)


def test_cu8_bytes_decode_around_127_5(tmp_path):
    path = tmp_path / "a.cu8"
    np.array([255, 0, 127, 128], dtype=np.uint8).tofile(path)
    samples = read_iq(path).samples
    assert samples[0] == pytest.approx(1 - 1j, abs=1e-6)
    assert abs(samples[1]) < 0.01


@pytest.mark.parametrize("fmt", ["cs8", "cu8", "cs16", "cf32"])
def test_write_then_read_round_trip(tmp_path, fmt):
    rng = np.random.default_rng(0)
    original = (0.5 * (rng.uniform(-1, 1, 1000) + 1j * rng.uniform(-1, 1, 1000))).astype(np.complex64)
    path = tmp_path / f"x.{fmt}"
    write_iq(path, original, fmt)
    restored = read_iq(path).samples
    tolerance = {"cs8": 0.02, "cu8": 0.02, "cs16": 1e-4, "cf32": 1e-6}[fmt]
    assert np.max(np.abs(restored - original)) < tolerance


def test_max_samples_and_offset(tmp_path):
    path = tmp_path / "x.cs8"
    write_iq(path, np.linspace(-0.9, 0.9, 100).astype(np.complex64), "cs8")
    part = read_iq(path, max_samples=10, offset_samples=50).samples
    full = read_iq(path).samples
    assert part.size == 10
    assert np.array_equal(part, full[50:60])


def test_siq_round_trip_keeps_rate_and_centre(tmp_path):
    path = tmp_path / "x.siq"
    samples = (0.01 * np.exp(2j * np.pi * 0.01 * np.arange(500))).astype(np.complex64)
    write_siq(path, samples, 1.0e6, 2.48e9)
    capture = read_siq(path)
    assert capture.sample_rate_hz == 1.0e6
    assert capture.center_hz == 2.48e9
    assert np.max(np.abs(capture.samples - samples)) < 1e-4


def test_unknown_extension_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        guess_format(tmp_path / "x.wav")
    assert guess_format(tmp_path / "x.bin") == "cs8"
