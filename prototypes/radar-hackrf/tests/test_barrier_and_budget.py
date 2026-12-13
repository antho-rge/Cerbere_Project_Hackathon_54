import numpy as np
import pytest

from radar_hackrf import plan
from radar_hackrf.link_budget import BANDS, RECEIVERS, echo_to_direct_db, eirp_dbm, thermal_range_m
from radar_hackrf.processing import barrier, process_periodic
from radar_hackrf.scenario import Clutter, Link, Receiver, Scenario, Target, simulate
from radar_hackrf.waveforms import chirp, periodic


def barrier_signal(rate, seconds, crossing_s=None, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(int(rate * seconds)) / rate
    amplitude = np.ones(t.size)
    if crossing_s is not None:
        window = np.abs(t - crossing_s) < 0.6
        amplitude[window] *= 1 + 0.5 * np.sin(2 * np.pi * 6 * t[window])
    tone = amplitude * np.exp(2j * np.pi * 12_000 * t)
    return tone + 1e-3 * (rng.normal(size=t.size) + 1j * rng.normal(size=t.size))


def test_barrier_flags_a_crossing():
    rate = 250_000
    result = barrier(barrier_signal(rate, 20.0, crossing_s=10.0), rate)
    alarm_times = result.times_s[result.alarms]
    assert alarm_times.size > 0
    assert np.all(np.abs(alarm_times - 10.0) < 1.5)


def test_barrier_stays_quiet_without_crossing():
    rate = 250_000
    result = barrier(barrier_signal(rate, 20.0, seed=1), rate)
    assert result.alarms.mean() < 0.01


def test_chirp_puts_target_in_the_right_range_cell():
    fs = 10e6
    waveform = chirp(fs, 8e6, 1000)
    scenario = Scenario(
        link=Link(sample_rate_hz=fs, frequency_offset_hz=7300.0, sample_rate_error_ppm=2.0),
        receiver=Receiver(adc_bits=14, noise_db=-60.0),
        target=Target(echo_db=-70.0, extra_path_m=120.0, radial_speed_mps=4.0, rotors=None),
        clutter=[Clutter(30.0, -25.0), Clutter(90.0, -35.0, 2.0)],
    )
    result = process_periodic(simulate(scenario, periodic(waveform, 1000)), waveform, fs)
    repetition_hz = fs / waveform.size
    residue = (result.frequency_offset_hz - 7300.0) % repetition_hz
    assert min(residue, repetition_hz - residue) < 20.0
    rows, cols = np.nonzero(result.detections)
    assert cols.size > 0
    assert np.any(np.abs(result.delays_m[cols] - 120.0) <= 30.0)


def test_thermal_range_is_hundreds_of_metres_at_2_4_ghz():
    band = next(b for b in BANDS if b.name.startswith("2,4"))
    rsa = next(r for r in RECEIVERS if r.name.startswith("RSA"))
    assert 150 < thermal_range_m(band, rsa, 0.1) < 300


def test_echo_loses_12_db_per_range_doubling():
    assert echo_to_direct_db(50, 0.01, 2, 20) - echo_to_direct_db(100, 0.01, 2, 20) == pytest.approx(12.04, abs=0.01)


def test_eirp_is_capped_at_the_legal_limit():
    for band in BANDS:
        assert eirp_dbm(band) <= band.legal_eirp_dbm


def test_plan_transmits_without_amplifier():
    text = plan.render()
    tx_lines = [line for line in text.splitlines() if line.startswith("hackrf_transfer -t")]
    assert tx_lines
    assert all("-a 0" in line for line in tx_lines)
