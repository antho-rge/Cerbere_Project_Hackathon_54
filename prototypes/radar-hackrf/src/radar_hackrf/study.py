from dataclasses import dataclass, replace

import numpy as np

from .processing import background_profile, drone_score, process_cw
from .scenario import Receiver, Scenario, Target, blade_tip_doppler_hz, body_doppler_hz, simulate
from .waveforms import cw


@dataclass
class SweepPoint:
    echo_db: float
    adc_bits: int | None
    body_snr_db: float
    score: float


def target_band(scenario: Scenario, freqs: np.ndarray) -> np.ndarray:
    body = abs(body_doppler_hz(scenario.target.radial_speed_mps, scenario.wavelength_m))
    tip = blade_tip_doppler_hz(scenario.target.rotors, scenario.wavelength_m) if scenario.target.rotors else body
    return (np.abs(freqs) >= 20.0) & (np.abs(freqs) <= body + tip)


def contrast_db(with_target, without_target, scenario: Scenario) -> float:
    band = target_band(scenario, with_target.spectrogram.freqs_hz)
    signal = np.mean(with_target.spectrogram.power[band], axis=1)
    floor = np.mean(without_target.spectrogram.power[band], axis=1)
    return float(10 * np.log10(np.max(signal / floor)))


def blade_threshold_hz(scenario: Scenario) -> float:
    body = abs(body_doppler_hz(scenario.target.radial_speed_mps, scenario.wavelength_m)) if scenario.target else 0.0
    tip = blade_tip_doppler_hz(scenario.target.rotors, scenario.wavelength_m) if scenario.target and scenario.target.rotors else 600.0
    return max(body + 60.0, 0.4 * tip)


def run_cw(scenario: Scenario, duration_s: float = 1.0, mode: str = "envelope", background: np.ndarray | None = None):
    transmitted = cw(scenario.link.sample_rate_hz, duration_s)
    received = simulate(scenario, transmitted)
    result = process_cw(received, scenario.link.sample_rate_hz, mode=mode, background=background)
    return received, result


def calibrate_background(scenario: Scenario, duration_s: float = 1.0, mode: str = "envelope") -> np.ndarray:
    empty = replace(scenario, target=None, seed=scenario.seed + 1000)
    _, result = run_cw(empty, duration_s, mode)
    return background_profile(result.spectrogram)


def sweep_echo_level(
    base: Scenario,
    echo_levels_db: list[float],
    bit_depths: list[int | None],
    duration_s: float = 0.6,
) -> list[SweepPoint]:
    points = []
    for bits in bit_depths:
        for level in echo_levels_db:
            scenario = replace(base, target=replace(base.target, echo_db=level), receiver=replace(base.receiver, adc_bits=bits))
            _, result = run_cw(scenario, duration_s)
            score = drone_score(result.spectrogram, result.detections, blade_threshold_hz(scenario)).score
            points.append(SweepPoint(level, bits, body_snr_db(scenario, result), score))
    return points


def collapse_level(points: list[SweepPoint], bits: int | None, snr_needed_db: float = 13.0) -> float | None:
    usable = sorted((p.echo_db for p in points if p.adc_bits == bits and p.body_snr_db >= snr_needed_db))
    return usable[0] if usable else None


def default_scenario(**changes) -> Scenario:
    scenario = Scenario(receiver=Receiver(adc_bits=8, noise_db=-65.0), target=Target())
    return replace(scenario, **changes)
