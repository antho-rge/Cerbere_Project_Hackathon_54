from dataclasses import replace

import numpy as np

from radar_hackrf.iq_io import read_iq, write_iq
from radar_hackrf.processing import drone_score, process_cw
from radar_hackrf.scenario import Target, body_doppler_hz, simulate
from radar_hackrf.study import blade_threshold_hz, run_cw
from radar_hackrf.waveforms import cw

DURATION_S = 1.0


def score_of(scenario, background):
    _, result = run_cw(scenario, DURATION_S, background=background)
    return drone_score(result.spectrogram, result.detections, blade_threshold_hz(scenario)), result


def test_approaching_drone_is_detected(base_scenario, background):
    scenario = replace(base_scenario, target=Target(echo_db=-65.0, radial_speed_mps=-4.0), seed=11)
    score, _ = score_of(scenario, background)
    assert score.score > 0.5
    assert score.frames_with_echo > 0.8


def test_hovering_drone_shows_blade_flashes(base_scenario, background):
    scenario = replace(base_scenario, target=Target(echo_db=-65.0, radial_speed_mps=0.0), seed=12)
    score, _ = score_of(scenario, background)
    assert score.frames_with_blades > 0.15
    assert score.max_doppler_hz > 300.0


def test_doppler_line_matches_target_speed(base_scenario, background):
    speed = 3.0
    scenario = replace(base_scenario, target=Target(echo_db=-55.0, radial_speed_mps=speed, rotors=None), seed=13)
    _, result = score_of(scenario, background)
    spec = result.spectrogram
    band = np.abs(spec.freqs_hz) > 20.0
    mean_power = spec.power.mean(axis=1)
    peak_hz = abs(spec.freqs_hz[band][np.argmax(mean_power[band])])
    expected = abs(body_doppler_hz(speed, scenario.wavelength_m))
    assert abs(peak_hz - expected) < 2 * (spec.freqs_hz[1] - spec.freqs_hz[0])


def test_empty_scene_raises_no_alarm(empty_scenario, background):
    _, result = run_cw(empty_scenario, DURATION_S, background=background)
    score = drone_score(result.spectrogram, result.detections, 300.0)
    assert score.score < 0.25
    assert result.detections.mean() < 1e-3


def test_echo_too_far_below_direct_path_is_lost_on_8_bits(base_scenario, background):
    scenario = replace(base_scenario, target=Target(echo_db=-110.0, radial_speed_mps=-4.0), seed=14)
    score, _ = score_of(scenario, background)
    assert score.score < 0.25


def test_detection_survives_cs8_file_round_trip(tmp_path, base_scenario, background):
    scenario = replace(base_scenario, target=Target(echo_db=-65.0, radial_speed_mps=-4.0), seed=15)
    rate = scenario.link.sample_rate_hz
    received = simulate(scenario, cw(rate, DURATION_S))
    path = tmp_path / "capture.cs8"
    write_iq(path, received / np.max(np.abs(received)) * 0.9, "cs8")
    samples = read_iq(path).samples
    result = process_cw(samples, rate, background=background)
    score = drone_score(result.spectrogram, result.detections, blade_threshold_hz(scenario))
    assert score.score > 0.5


def test_static_cancellation_removes_direct_path(empty_scenario):
    _, result = run_cw(empty_scenario, DURATION_S)
    assert result.cancellation_db > 20.0
    assert abs(result.tone_offset_hz - empty_scenario.link.frequency_offset_hz) < 5.0
