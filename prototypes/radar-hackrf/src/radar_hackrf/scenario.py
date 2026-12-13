from dataclasses import dataclass, field

import numpy as np
from scipy import signal as sps

SPEED_OF_LIGHT = 299_792_458.0


def db_to_amplitude(db: float) -> float:
    return 10 ** (db / 20)


@dataclass
class Rotors:
    count: int = 4
    blades: int = 2
    rpm: float = 7000.0
    blade_length_m: float = 0.06
    relative_db: float = -12.0
    tilt_rad: float = 0.3


@dataclass
class Target:
    echo_db: float = -70.0
    radial_speed_mps: float = 3.0
    extra_path_m: float = 40.0
    rotors: Rotors | None = field(default_factory=Rotors)


@dataclass
class Clutter:
    extra_path_m: float
    level_db: float
    sway_spread_hz: float = 0.0


@dataclass
class Receiver:
    adc_bits: int | None = 8
    noise_db: float = -65.0
    headroom_db: float = 3.0


@dataclass
class Link:
    carrier_hz: float = 2.44e9
    sample_rate_hz: float = 2e6
    frequency_offset_hz: float = 1500.0
    sample_rate_error_ppm: float = 0.0
    phase_noise_rad_per_sqrt_s: float = 0.5
    direct_db: float = 0.0


@dataclass
class Scenario:
    link: Link = field(default_factory=Link)
    receiver: Receiver = field(default_factory=Receiver)
    target: Target | None = field(default_factory=Target)
    clutter: list[Clutter] = field(default_factory=lambda: [Clutter(30.0, -25.0), Clutter(90.0, -35.0, 2.0), Clutter(150.0, -45.0, 4.0)])
    seed: int = 1

    @property
    def wavelength_m(self) -> float:
        return SPEED_OF_LIGHT / self.link.carrier_hz


def body_doppler_hz(speed_mps: float, wavelength_m: float) -> float:
    return 2 * speed_mps / wavelength_m


def blade_tip_doppler_hz(rotors: Rotors, wavelength_m: float) -> float:
    omega = 2 * np.pi * rotors.rpm / 60
    return 2 * omega * rotors.blade_length_m / wavelength_m


def rotor_modulation(t: np.ndarray, rotors: Rotors, wavelength_m: float, rng: np.random.Generator) -> np.ndarray:
    omega = 2 * np.pi * rotors.rpm / 60
    half = rotors.blade_length_m / 2
    k = 4 * np.pi / wavelength_m * half * np.cos(rotors.tilt_rad)
    total = np.zeros(t.size, dtype=np.complex128)
    for rotor in range(rotors.count):
        rotor_phase = rng.uniform(0, 2 * np.pi)
        rotor_omega = omega * rng.uniform(0.95, 1.05)
        for blade in range(rotors.blades):
            angle = rotor_omega * t + rotor_phase + 2 * np.pi * blade / rotors.blades
            argument = k * np.sin(angle)
            total += np.sinc(argument / np.pi) * np.exp(-1j * argument)
    return total / (rotors.count * rotors.blades)


def delay(signal: np.ndarray, delay_s: float, sample_rate_hz: float) -> np.ndarray:
    n = signal.size
    freqs = np.fft.fftfreq(n, 1 / sample_rate_hz)
    return np.fft.ifft(np.fft.fft(signal) * np.exp(-2j * np.pi * freqs * delay_s))


def swaying_gain(n: int, sample_rate_hz: float, spread_hz: float, rng: np.random.Generator) -> np.ndarray:
    if spread_hz <= 0:
        return np.ones(n)
    white = rng.normal(size=n) + 1j * rng.normal(size=n)
    freqs = np.fft.fftfreq(n, 1 / sample_rate_hz)
    shaped = np.fft.ifft(np.fft.fft(white) * np.exp(-0.5 * (freqs / spread_hz) ** 2))
    shaped /= np.sqrt(np.mean(np.abs(shaped) ** 2))
    return 1 + 0.3 * shaped


def quantize(signal: np.ndarray, bits: int | None, full_scale: float) -> np.ndarray:
    if bits is None:
        return signal
    levels = 2 ** (bits - 1) - 1
    scaled = signal / full_scale * levels
    real = np.clip(np.round(scaled.real), -levels, levels)
    imag = np.clip(np.round(scaled.imag), -levels, levels)
    return (real + 1j * imag) / levels * full_scale


def simulate(scenario: Scenario, transmitted: np.ndarray) -> np.ndarray:
    rng = np.random.default_rng(scenario.seed)
    link = scenario.link
    fs = link.sample_rate_hz
    n = transmitted.size
    t = np.arange(n) / fs
    tx_phase = np.cumsum(rng.normal(scale=link.phase_noise_rad_per_sqrt_s / np.sqrt(fs), size=n))
    tx = transmitted.astype(np.complex128) * np.exp(1j * tx_phase)
    direct_amplitude = db_to_amplitude(link.direct_db)
    received = direct_amplitude * tx
    for patch in scenario.clutter:
        gain = swaying_gain(n, fs, patch.sway_spread_hz, rng)
        received += direct_amplitude * db_to_amplitude(patch.level_db) * gain * delay(tx, patch.extra_path_m / SPEED_OF_LIGHT, fs)
    if scenario.target is not None:
        received += target_echo(scenario, tx, t, rng) * direct_amplitude
    received *= np.exp(2j * np.pi * link.frequency_offset_hz * t)
    received = resample_clock(received, link.sample_rate_error_ppm)
    noise_amplitude = db_to_amplitude(scenario.receiver.noise_db) * direct_amplitude
    received += noise_amplitude / np.sqrt(2) * (rng.normal(size=n) + 1j * rng.normal(size=n))
    full_scale = np.max(np.abs(received)) * db_to_amplitude(scenario.receiver.headroom_db)
    return quantize(received, scenario.receiver.adc_bits, full_scale).astype(np.complex64)


def target_echo(scenario: Scenario, tx: np.ndarray, t: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    target = scenario.target
    fs = scenario.link.sample_rate_hz
    wavelength = scenario.wavelength_m
    delayed = delay(tx, target.extra_path_m / SPEED_OF_LIGHT, fs)
    doppler = np.exp(2j * np.pi * body_doppler_hz(target.radial_speed_mps, wavelength) * t)
    modulation = np.ones(t.size, dtype=np.complex128)
    if target.rotors is not None:
        modulation = modulation + db_to_amplitude(target.rotors.relative_db) * rotor_modulation(t, target.rotors, wavelength, rng) * np.sqrt(target.rotors.count * target.rotors.blades)
    return db_to_amplitude(target.echo_db) * delayed * doppler * modulation


def resample_clock(signal: np.ndarray, error_ppm: float) -> np.ndarray:
    if error_ppm == 0:
        return signal
    n = signal.size
    stretched = sps.resample(signal, int(round(n / (1 + error_ppm * 1e-6))))
    if stretched.size >= n:
        return stretched[:n]
    return np.concatenate([stretched, np.zeros(n - stretched.size, dtype=stretched.dtype)])
