from dataclasses import dataclass
from fractions import Fraction

import numpy as np
from scipy import signal as sps


@dataclass
class Spectrogram:
    power: np.ndarray
    freqs_hz: np.ndarray
    times_s: np.ndarray


@dataclass
class CwResult:
    baseband: np.ndarray
    residual: np.ndarray
    sample_rate_hz: float
    tone_offset_hz: float
    cancellation_db: float
    spectrogram: Spectrogram
    detections: np.ndarray


@dataclass
class RangeDoppler:
    power: np.ndarray
    delays_m: np.ndarray
    dopplers_hz: np.ndarray
    frequency_offset_hz: float
    detections: np.ndarray


def power_db(x: np.ndarray) -> np.ndarray:
    return 10 * np.log10(np.abs(x) ** 2 + 1e-30)


def find_tone(x: np.ndarray, sample_rate_hz: float, nfft: int = 1 << 16) -> float:
    n = min(nfft, x.size)
    segments = x[: (x.size // n) * n].reshape(-1, n)
    spectrum = np.mean(np.abs(np.fft.fft(segments * np.hanning(n), axis=1)) ** 2, axis=0)
    peak = int(np.argmax(spectrum))
    left, centre, right = np.log(spectrum[[(peak - 1) % n, peak, (peak + 1) % n]] + 1e-30)
    shift = 0.5 * (left - right) / (left - 2 * centre + right) if (left - 2 * centre + right) != 0 else 0.0
    return float(np.fft.fftfreq(n, 1 / sample_rate_hz)[peak] + shift * sample_rate_hz / n)


def to_baseband(x: np.ndarray, sample_rate_hz: float, output_rate_hz: float, tone_hz: float) -> tuple[np.ndarray, float]:
    t = np.arange(x.size) / sample_rate_hz
    mixed = x.astype(np.complex128) * np.exp(-2j * np.pi * tone_hz * t)
    factor = max(1, int(round(sample_rate_hz / output_rate_hz)))
    stages = []
    while factor > 1:
        step = next(s for s in (10, 8, 5, 4, 3, 2, factor) if factor % s == 0)
        stages.append(step)
        factor //= step
    for step in stages:
        mixed = sps.decimate(mixed, step, ftype="fir", zero_phase=True)
    rate = sample_rate_hz / int(np.prod(stages)) if stages else sample_rate_hz
    return mixed, rate


def moving_average(x: np.ndarray, length: int) -> np.ndarray:
    length = max(1, min(length, x.size))
    kernel = np.ones(length) / length
    return np.convolve(x, kernel, mode="same") / np.convolve(np.ones(x.size), kernel, mode="same")


def lock_on_direct_path(x: np.ndarray, sample_rate_hz: float, tracking_s: float = 0.05) -> np.ndarray:
    slow = moving_average(x, int(tracking_s * sample_rate_hz))
    return x * np.conj(slow) / (np.abs(slow) + 1e-30)


def envelope(x: np.ndarray) -> np.ndarray:
    return np.abs(x).astype(np.complex128)


def remove_static(x: np.ndarray, sample_rate_hz: float, window_s: float = 0.05) -> np.ndarray:
    return x - moving_average(x, int(window_s * sample_rate_hz))


def spectrogram(x: np.ndarray, sample_rate_hz: float, nfft: int = 256, overlap: float = 0.75) -> Spectrogram:
    hop = max(1, int(nfft * (1 - overlap)))
    window = np.hanning(nfft)
    starts = np.arange(0, x.size - nfft + 1, hop)
    frames = np.stack([x[s : s + nfft] * window for s in starts])
    spectra = np.fft.fftshift(np.fft.fft(frames, axis=1), axes=1)
    power = (np.abs(spectra) ** 2).T / np.sum(window**2)
    freqs = np.fft.fftshift(np.fft.fftfreq(nfft, 1 / sample_rate_hz))
    times = (starts + nfft / 2) / sample_rate_hz
    return Spectrogram(power, freqs, times)


def ca_cfar(power: np.ndarray, guard: int = 2, train: int = 12, pfa: float = 1e-4, axis: int = 0) -> np.ndarray:
    moved = np.moveaxis(power, axis, 0)
    kernel = np.ones(2 * (guard + train) + 1)
    kernel[train : train + 2 * guard + 1] = 0
    n_train = kernel.sum()
    alpha = n_train * (pfa ** (-1 / n_train) - 1)
    padded = np.pad(moved, [(guard + train, guard + train)] + [(0, 0)] * (moved.ndim - 1), mode="wrap")
    noise = np.apply_along_axis(lambda column: np.convolve(column, kernel, mode="valid"), 0, padded) / n_train
    return np.moveaxis(moved > alpha * noise, 0, axis)


def ca_cfar_2d(power: np.ndarray, guard: tuple[int, int] = (2, 2), train: tuple[int, int] = (6, 6), pfa: float = 1e-5) -> np.ndarray:
    outer = np.ones((2 * (guard[0] + train[0]) + 1, 2 * (guard[1] + train[1]) + 1))
    inner_rows = slice(train[0], train[0] + 2 * guard[0] + 1)
    inner_cols = slice(train[1], train[1] + 2 * guard[1] + 1)
    outer[inner_rows, inner_cols] = 0
    n_train = outer.sum()
    alpha = n_train * (pfa ** (-1 / n_train) - 1)
    noise = sps.convolve2d(power, outer, mode="same", boundary="wrap") / n_train
    return power > alpha * noise


def process_cw(
    x: np.ndarray,
    sample_rate_hz: float,
    output_rate_hz: float = 8000.0,
    nfft: int = 256,
    static_window_s: float = 0.05,
    zero_band_hz: float = 15.0,
    pfa: float = 1e-4,
    mode: str = "envelope",
    background: np.ndarray | None = None,
) -> CwResult:
    tone = find_tone(x, sample_rate_hz)
    baseband, rate = to_baseband(x, sample_rate_hz, output_rate_hz, tone)
    locked = envelope(baseband) if mode == "envelope" else lock_on_direct_path(baseband, rate, static_window_s)
    residual = remove_static(locked, rate, static_window_s)
    edge = int(static_window_s * rate)
    trimmed = residual[edge:-edge] if residual.size > 4 * edge else residual
    cancellation = float(10 * np.log10(np.mean(np.abs(locked) ** 2) / (np.mean(np.abs(trimmed) ** 2) + 1e-30)))
    spec = spectrogram(trimmed, rate, nfft)
    if background is None:
        detections = ca_cfar(spec.power, pfa=pfa)
    else:
        detections = above_background(spec.power, background, pfa)
    detections[np.abs(spec.freqs_hz) < zero_band_hz, :] = False
    return CwResult(baseband, trimmed, rate, tone, cancellation, spec, detections)


def background_profile(spec: Spectrogram) -> np.ndarray:
    return np.median(spec.power, axis=1) / np.log(2)


def above_background(power: np.ndarray, profile: np.ndarray, pfa: float = 1e-4) -> np.ndarray:
    return power > -np.log(pfa) * profile[:, None]


@dataclass
class DroneScore:
    score: float
    frames_with_echo: float
    frames_with_blades: float
    max_doppler_hz: float


def drone_score(spec: Spectrogram, detections: np.ndarray, blade_threshold_hz: float, min_hits: int = 2) -> DroneScore:
    freqs = np.abs(spec.freqs_hz)[:, None]
    echo_frames = detections.sum(axis=0) >= min_hits
    blade_frames = (detections & (freqs >= blade_threshold_hz)).sum(axis=0) >= min_hits
    frames_with_echo = float(np.mean(echo_frames))
    frames_with_blades = float(np.mean(blade_frames))
    hit_freqs = np.where(detections, freqs, 0).max(axis=0)
    max_doppler = float(np.percentile(hit_freqs, 90)) if hit_freqs.size else 0.0
    score = float(np.clip(0.5 * min(1.0, frames_with_echo / 0.5) + 0.5 * min(1.0, frames_with_blades / 0.3), 0, 1))
    return DroneScore(score, frames_with_echo, frames_with_blades, max_doppler)


def eca(surveillance: np.ndarray, reference: np.ndarray, taps: int = 16, batch: int = 1 << 14) -> np.ndarray:
    out = np.empty_like(surveillance, dtype=np.complex128)
    for start in range(0, surveillance.size, batch):
        stop = min(surveillance.size, start + batch)
        lo = max(0, start - taps + 1)
        ref = reference[lo:stop].astype(np.complex128)
        pad = taps - 1 - (start - lo)
        ref = np.concatenate([np.zeros(pad, dtype=np.complex128), ref])
        basis = np.lib.stride_tricks.sliding_window_view(ref, taps)[:, ::-1]
        target = surveillance[start:stop].astype(np.complex128)
        weights, *_ = np.linalg.lstsq(basis, target, rcond=None)
        out[start:stop] = target - basis @ weights
    return out


def nlms(surveillance: np.ndarray, reference: np.ndarray, taps: int = 8, step: float = 0.05) -> np.ndarray:
    weights = np.zeros(taps, dtype=np.complex128)
    history = np.zeros(taps, dtype=np.complex128)
    out = np.empty(surveillance.size, dtype=np.complex128)
    for i, (s, r) in enumerate(zip(surveillance, reference)):
        history = np.roll(history, 1)
        history[0] = r
        error = s - np.vdot(weights, history)
        weights += step * np.conj(error) * history / (np.vdot(history, history).real + 1e-12)
        out[i] = error
    return out


def compress_periods(x: np.ndarray, waveform: np.ndarray) -> np.ndarray:
    n = waveform.size
    periods = x[: (x.size // n) * n].reshape(-1, n)
    reference = np.conj(np.fft.fft(waveform))
    return np.fft.ifft(np.fft.fft(periods, axis=1) * reference, axis=1) / np.sum(np.abs(waveform) ** 2)


def estimate_offset_periodic(x: np.ndarray, waveform: np.ndarray, sample_rate_hz: float, max_offset_hz: float, periods: int = 8) -> float:
    n = waveform.size
    chunk = x[: n * periods]
    period_hz = sample_rate_hz / n
    t = np.arange(chunk.size) / sample_rate_hz
    best = (0.0, -1.0)
    for candidate in np.arange(-max_offset_hz, max_offset_hz + period_hz / 2, period_hz / 2):
        compressed = compress_periods(chunk * np.exp(-2j * np.pi * candidate * t), waveform)
        peak = float(np.max(np.abs(compressed.mean(axis=0))))
        if peak > best[1]:
            best = (float(candidate), peak)
    coarse = best[0]
    compressed = compress_periods(chunk * np.exp(-2j * np.pi * coarse * t), waveform)
    lag = int(np.argmax(np.mean(np.abs(compressed), axis=0)))
    phases = np.unwrap(np.angle(compressed[:, lag]))
    slope = np.polyfit(np.arange(phases.size), phases, 1)[0]
    return coarse + slope * period_hz / (2 * np.pi)


def fractional_peak(row: np.ndarray) -> float:
    n = row.size
    peak = int(np.argmax(row))
    left, centre, right = row[(peak - 1) % n], row[peak], row[(peak + 1) % n]
    curvature = left - 2 * centre + right
    shift = 0.5 * (left - right) / curvature if curvature != 0 else 0.0
    return peak + shift


def align_on_direct_path(compressed: np.ndarray) -> np.ndarray:
    n_periods, n = compressed.shape
    magnitudes = np.abs(compressed)
    raw = np.array([fractional_peak(row) for row in magnitudes])
    unwrapped = np.unwrap(raw * 2 * np.pi / n) * n / (2 * np.pi)
    index = np.arange(n_periods)
    trend = np.polyval(np.polyfit(index, unwrapped, 1), index)
    freqs = np.fft.fftfreq(n)
    shifts = np.exp(2j * np.pi * freqs[None, :] * trend[:, None])
    return np.fft.ifft(np.fft.fft(compressed, axis=1) * shifts, axis=1)


def process_periodic(
    x: np.ndarray,
    waveform: np.ndarray,
    sample_rate_hz: float,
    max_offset_hz: float = 20000.0,
    max_delay_m: float = 600.0,
    pfa: float = 1e-5,
    blind_cells: int = 3,
) -> RangeDoppler:
    n = waveform.size
    offset = estimate_offset_periodic(x, waveform, sample_rate_hz, max_offset_hz)
    t = np.arange(x.size) / sample_rate_hz
    corrected = x * np.exp(-2j * np.pi * offset * t)
    aligned = align_on_direct_path(compress_periods(corrected, waveform))
    direct = aligned[:, 0]
    aligned = aligned * (np.conj(direct) / (np.abs(direct) + 1e-30))[:, None]
    aligned = aligned - aligned.mean(axis=0, keepdims=True)
    metres_per_bin = 299_792_458.0 / sample_rate_hz
    keep = min(n, int(max_delay_m / metres_per_bin) + 1)
    window = np.hanning(aligned.shape[0])[:, None]
    doppler = np.fft.fftshift(np.fft.fft(aligned[:, :keep] * window, axis=0), axes=0)
    power = np.abs(doppler) ** 2
    dopplers = np.fft.fftshift(np.fft.fftfreq(aligned.shape[0], n / sample_rate_hz))
    detections = ca_cfar_2d(power, pfa=pfa)
    detections[:, : max(1, blind_cells)] = False
    detections[np.abs(dopplers) < 10.0, :] = False
    return RangeDoppler(power, np.arange(keep) * metres_per_bin, dopplers, offset, detections)


@dataclass
class Barrier:
    times_s: np.ndarray
    amplitude_db: np.ndarray
    fluctuation: np.ndarray
    alarms: np.ndarray


def barrier(x: np.ndarray, sample_rate_hz: float, output_rate_hz: float = 200.0, window_s: float = 0.25, factor: float = 6.0) -> Barrier:
    tone = find_tone(x, sample_rate_hz)
    baseband, rate = to_baseband(x, sample_rate_hz, output_rate_hz, tone)
    amplitude = np.abs(baseband)
    level_db = 20 * np.log10(amplitude + 1e-30)
    trend = moving_average(level_db, int(5 * window_s * rate))
    window = max(3, int(window_s * rate))
    deviation = np.sqrt(moving_average((level_db - trend) ** 2, window))
    settle = min(amplitude.size // 4, int(5 * window_s * rate))
    steady = deviation[settle : deviation.size - settle] if settle else deviation
    reference = np.median(steady) + 1e-3
    alarms = deviation > factor * reference
    if settle:
        alarms[:settle] = False
        alarms[-settle:] = False
    times = np.arange(amplitude.size) / rate
    return Barrier(times, level_db, deviation / reference, alarms)


@dataclass
class SelfAmbiguity:
    power: np.ndarray
    delays_m: np.ndarray
    dopplers_hz: np.ndarray
    detections: np.ndarray


def self_ambiguity(x: np.ndarray, sample_rate_hz: float, max_delay_samples: int = 16, doppler_rate_hz: float = 2000.0, pfa: float = 1e-5) -> SelfAmbiguity:
    block = max(1, int(sample_rate_hz / doppler_rate_hz))
    usable = (x.size - max_delay_samples) // block * block
    rows = []
    for lag in range(max_delay_samples + 1):
        product = x[lag : lag + usable] * np.conj(x[:usable])
        slow = product.reshape(-1, block).sum(axis=1)
        rows.append(slow - slow.mean())
    slow_time = np.stack(rows, axis=1)
    window = np.hanning(slow_time.shape[0])[:, None]
    power = np.abs(np.fft.fftshift(np.fft.fft(slow_time * window, axis=0), axes=0)) ** 2
    dopplers = np.fft.fftshift(np.fft.fftfreq(slow_time.shape[0], block / sample_rate_hz))
    detections = ca_cfar_2d(power, guard=(2, 1), train=(8, 2), pfa=pfa)
    detections[:, 0] = False
    detections[np.abs(dopplers) < 5.0, :] = False
    return SelfAmbiguity(power, np.arange(max_delay_samples + 1) * 299_792_458.0 / sample_rate_hz, dopplers, detections)


def resample_to(x: np.ndarray, from_hz: float, to_hz: float) -> np.ndarray:
    if abs(from_hz - to_hz) < 1e-6 * to_hz:
        return x
    ratio = Fraction(to_hz / from_hz).limit_denominator(1000)
    return sps.resample_poly(x, ratio.numerator, ratio.denominator)


def tone_report(x: np.ndarray, sample_rate_hz: float, nfft: int = 1 << 16) -> dict:
    n = min(nfft, x.size)
    segments = x[: (x.size // n) * n].reshape(-1, n)
    window = np.hanning(n)
    spectrum = np.mean(np.abs(np.fft.fft(segments * window, axis=1)) ** 2, axis=0) / np.sum(window) ** 2
    peak = int(np.argmax(spectrum))
    bin_hz = sample_rate_hz / n
    enbw = sample_rate_hz * np.sum(window**2) / np.sum(window) ** 2
    floor_per_hz = np.median(spectrum) * np.sum(window) ** 2 / np.sum(window**2) / sample_rate_hz
    tone_dbfs = 10 * np.log10(spectrum[max(0, peak - 2) : peak + 3].sum())
    return {
        "frequence_porteuse_hz": float(np.fft.fftfreq(n, 1 / sample_rate_hz)[peak]),
        "porteuse_dbfs": float(tone_dbfs),
        "plancher_dbfs_par_hz": float(10 * np.log10(floor_per_hz)),
        "porteuse_sur_plancher_db_hz": float(tone_dbfs - 10 * np.log10(floor_per_hz)),
        "ecretage_pourcent": float(100 * np.mean((np.abs(x.real) >= 0.99) | (np.abs(x.imag) >= 0.99))),
        "resolution_hz": float(bin_hz),
        "enbw_hz": float(enbw),
    }
