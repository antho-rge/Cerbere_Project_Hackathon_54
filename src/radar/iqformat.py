"""IQ sample format conversions (cu8 from RTL-SDR, cs8 for HackRF)."""

from __future__ import annotations

import numpy as np


def cu8_to_complex(buf) -> np.ndarray:
    """Interleaved unsigned 8-bit I/Q -> complex64, (u - 127.5) / 127.5."""
    u = np.frombuffer(buf, dtype=np.uint8) if not isinstance(buf, np.ndarray) else buf.astype(np.uint8, copy=False)
    u = u[: (u.size // 2) * 2]
    f = (u.astype(np.float32) - np.float32(127.5)) / np.float32(127.5)
    out = np.empty(f.size // 2, dtype=np.complex64)
    out.real = f[0::2]
    out.imag = f[1::2]
    return out


def complex_to_cu8(x) -> np.ndarray:
    """complex -> interleaved uint8 I/Q, clip(round(x*127.5 + 127.5), 0, 255)."""
    x = np.asarray(x)
    out = np.empty(2 * x.size, dtype=np.float64)
    out[0::2] = x.real.ravel()
    out[1::2] = x.imag.ravel()
    out[np.isnan(out)] = 0.0  # NaN -> mid-scale (casting NaN warns and gives 0, i.e. "clipped")
    return np.clip(np.round(out * 127.5 + 127.5), 0, 255).astype(np.uint8)


def complex_to_cs8(x, scale: float) -> np.ndarray:
    """complex -> interleaved int8 I/Q, clip(round(x*scale), -127, 127)."""
    x = np.asarray(x)
    out = np.empty(2 * x.size, dtype=np.float64)
    out[0::2] = x.real.ravel()
    out[1::2] = x.imag.ravel()
    out[np.isnan(out)] = 0.0
    return np.clip(np.round(out * scale), -127, 127).astype(np.int8)


def clip_fraction(buf_u8) -> float:
    """Fraction of bytes equal to 0 or 255."""
    u = np.frombuffer(buf_u8, dtype=np.uint8) if not isinstance(buf_u8, np.ndarray) else buf_u8
    if u.size == 0:
        return 0.0
    return float(np.count_nonzero((u == 0) | (u == 255))) / u.size
