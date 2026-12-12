"""Shared RF helpers: IQ / real-signal loading and spectrogram rendering.

The same `to_spectrogram()` is used for public datasets AND your own SDR captures,
so train-time and test-time images look alike (this matters more than the model).
"""
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import signal

IMG_SIZE = 224


def load_iq(path, fmt="auto"):
    """Load a capture into a 1-D numpy array (complex for IQ, float for real).

    fmt: 'hackrf' (int8 interleaved, hackrf_transfer -r),
         'rtlsdr' (uint8 interleaved, rtl_sdr),
         'cf32'   (complex64, GNU Radio / SoapySDR / bladeRF-cli float),
         'cs16'   (int16 interleaved, bladeRF / USRP sc16),
         'csv'    (DroneRF: one long comma-separated row of real samples),
         'npy'.
    """
    path = Path(path)
    if fmt == "auto":
        fmt = {".csv": "csv", ".npy": "npy", ".cf32": "cf32", ".cs16": "cs16",
               ".cs8": "hackrf", ".cu8": "rtlsdr"}.get(path.suffix.lower(), "hackrf")
    if fmt == "csv":
        return np.loadtxt(path, delimiter=",", dtype=np.float32).ravel()
    if fmt == "npy":
        return np.load(path)
    if fmt == "cf32":
        return np.fromfile(path, dtype=np.complex64)
    if fmt == "cs16":
        raw = np.fromfile(path, dtype=np.int16).astype(np.float32) / 32768
        return raw[0::2] + 1j * raw[1::2]
    if fmt == "hackrf":
        raw = np.fromfile(path, dtype=np.int8).astype(np.float32) / 128
        return raw[0::2] + 1j * raw[1::2]
    if fmt == "rtlsdr":
        raw = (np.fromfile(path, dtype=np.uint8).astype(np.float32) - 127.5) / 127.5
        return raw[0::2] + 1j * raw[1::2]
    raise ValueError(fmt)


def to_spectrogram(x, nfft=256, size=IMG_SIZE, db_range=60.0):
    """Signal chunk -> uint8 grayscale spectrogram image (freq on Y, time on X).

    Per-image normalisation (top `db_range` dB) makes it robust to gain differences
    between SDRs, which is the #1 reason RF models fail on new hardware.
    """
    two_sided = np.iscomplexobj(x)
    _, _, S = signal.stft(x, nperseg=nfft, noverlap=nfft // 2, return_onesided=not two_sided,
                          boundary=None, padded=False)
    if two_sided:
        S = np.fft.fftshift(S, axes=0)
    p = 10 * np.log10(np.abs(S) ** 2 + 1e-12)
    p = np.clip(p, p.max() - db_range, p.max())
    p = (p - p.min()) / (np.ptp(p) + 1e-9)
    img = Image.fromarray((p[::-1] * 255).astype(np.uint8))  # low freq at bottom
    return img.resize((size, size), Image.Resampling.BILINEAR)


def chunks(x, n, max_chunks=None, hop=None):
    hop = hop or n
    out = [x[i:i + n] for i in range(0, len(x) - n + 1, hop)]
    return out[:max_chunks] if max_chunks else out
