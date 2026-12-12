"""B5: chain under a simulated LoRa interferer (spec §8 B5).

The `lora` scenario is `approach` at -60 dBc plus constant-envelope chirp bursts (-20 dBFS,
125 kHz wide at +75 kHz from the RX centre, 0.3 s every second). The detections must hold up,
and `empty` + bursts must give no detection.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from radar.config import RadarConfig
from radar.sim import scenario
from test_e2e import _detected, _range_errors, run_chain


def _run(name: str, seconds: float | None = None, profile: str = "wide", **changes):
    cfg = RadarConfig.from_profile(profile)
    params, targets, duration = scenario(name)
    params = replace(params, **changes)
    return run_chain(cfg, params, targets, duration if seconds is None else seconds)


def test_lora_scenario_has_bursts():
    p, tg, d = scenario("lora")
    assert p.lora_bursts and p.lora_dbfs == -20.0
    assert p.lora_burst_s / p.lora_period_s == pytest.approx(0.3)
    assert p.echo_dbc_override == -60.0 and len(tg) == 1 and d == 7.0


def test_approach_m60_with_lora_bursts():
    run = _run("lora")
    frames = run.after(1.0)
    det = _detected(frames)
    assert len(det) >= 0.85 * len(frames), f"{len(det)}/{len(frames)} trames détectées"
    rerr = _range_errors(run, frames)
    assert len(rerr) > 0
    assert np.median(np.abs(rerr)) <= 3.0, np.median(np.abs(rerr))


def test_empty_with_lora_bursts_no_detection():
    run = _run("empty", seconds=10.0, lora_bursts=True, lora_dbfs=-20.0)
    assert run.frames
    assert not _detected(run.frames)


def test_legal_profile_with_lora_bursts():
    # legal profile: RX centre 869.85 MHz, tones at -120/+120 kHz; the LoRa channel at +75 kHz
    # (12.5–137.5 kHz) then sweeps across the +120 kHz tone. The narrow channel filter only sees
    # each chirp for a few microseconds: same detection rate, same range error as without bursts.
    run = _run("lora", profile="legal")
    ref = _run("lora", profile="legal", lora_bursts=False)
    frames = run.after(1.0)
    assert len(_detected(frames)) >= 0.85 * len(frames)
    err = np.median(np.abs(_range_errors(run, frames)))
    err_ref = np.median(np.abs(_range_errors(ref, ref.after(1.0))))
    assert err <= err_ref + 1.0, (err, err_ref)


def test_empty_legal_with_lora_bursts_no_detection():
    run = _run("empty", seconds=10.0, profile="legal", lora_bursts=True, lora_dbfs=-20.0)
    assert not _detected(run.frames)
