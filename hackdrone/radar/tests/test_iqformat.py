import numpy as np

from radar.iqformat import clip_fraction, complex_to_cs8, complex_to_cu8, cu8_to_complex


def test_cu8_exact_roundtrip_all_bytes():
    u = np.arange(256, dtype=np.uint8)
    buf = np.concatenate([u, u[::-1]])
    x = cu8_to_complex(buf.tobytes())
    assert x.dtype == np.complex64
    assert x.size == 256
    np.testing.assert_array_equal(complex_to_cu8(x), buf)


def test_cu8_values():
    x = cu8_to_complex(bytes([0, 255, 127, 128]))
    np.testing.assert_allclose(x, [-1 + 1j, -0.5 / 127.5 + 0.5j / 127.5], atol=1e-7)


def test_complex_cu8_roundtrip_within_one_step():
    rng = np.random.default_rng(0)
    x = (rng.uniform(-1, 1, 10_000) + 1j * rng.uniform(-1, 1, 10_000)).astype(np.complex64)
    y = cu8_to_complex(complex_to_cu8(x))
    step = 1 / 127.5
    assert np.max(np.abs(y.real - x.real)) <= step
    assert np.max(np.abs(y.imag - x.imag)) <= step


def test_complex_to_cu8_clips():
    np.testing.assert_array_equal(complex_to_cu8(np.array([2 - 2j])), [255, 0])


def test_cs8():
    x = np.array([0.5 + 0.25j, 2 - 2j, -0.001 + 0j])
    out = complex_to_cs8(x, 100)
    assert out.dtype == np.int8
    np.testing.assert_array_equal(out, [50, 25, 127, -127, 0, 0])


def test_clip_fraction():
    assert clip_fraction(bytes([0, 255, 10, 20])) == 0.5
    assert clip_fraction(np.array([], dtype=np.uint8)) == 0.0


def test_nan_converted_without_warning():
    """#21: NaN used to emit a RuntimeWarning and become 0 (counted as clipped in cu8)."""
    import warnings

    x = np.array([complex(float("nan"), 0.0), complex(0.5, float("nan"))])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        u = complex_to_cu8(x)
        s = complex_to_cs8(x, 100.0)
        big = complex_to_cu8(np.array([complex(float("inf"), -float("inf"))]))
    assert u[0] in (127, 128) and u[3] in (127, 128)
    assert clip_fraction(u) == 0.0
    assert s.tolist() == [0, 0, 50, 0]
    assert big.tolist() == [255, 0]
