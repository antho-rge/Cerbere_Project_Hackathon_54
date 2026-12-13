import numpy as np

BACKOFF = 0.7


def cw(sample_rate_hz: float, duration_s: float, offset_hz: float = 0.0) -> np.ndarray:
    n = int(round(sample_rate_hz * duration_s))
    if offset_hz:
        cycles = round(offset_hz * n / sample_rate_hz)
        offset_hz = cycles * sample_rate_hz / n
    t = np.arange(n) / sample_rate_hz
    return (BACKOFF * np.exp(2j * np.pi * offset_hz * t)).astype(np.complex64)


def chirp(sample_rate_hz: float, bandwidth_hz: float, period_samples: int) -> np.ndarray:
    if bandwidth_hz > sample_rate_hz:
        raise ValueError("la bande du chirp dépasse la fréquence d'échantillonnage")
    t = np.arange(period_samples) / sample_rate_hz
    period_s = period_samples / sample_rate_hz
    slope = bandwidth_hz / period_s
    phase = 2 * np.pi * (-bandwidth_hz / 2 * t + slope * t**2 / 2)
    return (BACKOFF * np.exp(1j * phase)).astype(np.complex64)


def prn(period_samples: int, bandwidth_fraction: float = 0.8, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    spectrum = rng.normal(size=period_samples) + 1j * rng.normal(size=period_samples)
    freqs = np.fft.fftfreq(period_samples)
    spectrum[np.abs(freqs) > bandwidth_fraction / 2] = 0
    signal = np.fft.ifft(spectrum)
    peak = np.max(np.abs(signal))
    return (BACKOFF * signal / peak).astype(np.complex64)


def periodic(waveform: np.ndarray, repeats: int) -> np.ndarray:
    return np.tile(waveform, repeats)
