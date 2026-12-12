"""Contract-level message simulator (SPEC §7.11): rsa + radar messages and ground truth, in virtual time."""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

import numpy as np

from pf.config import C_MPS, RADAR_FREQ_HZ, band_key
from pf.contract import Msg, RadarMsg, RsaMsg
from pf.model import DEFAULT_MODELS
from pf.scenario import Scenario

RADAR_RANGE_SIGMA_M = 2.5  # range_sigma_m announced by the radar chain
RADAR_FADE_M = 5.0  # detection probability falls linearly from 1 to 0 over this distance
RADAR_OUTLIER_MAX_M = 150.0
F_JITTER_HZ = 100e3  # "slight noise" on the measured centre frequency
BW_JITTER_REL = 0.05  # and on the measured bandwidth (relative)
TIME_BUMP_S = 1e-6  # separates simultaneous events so times stay strictly increasing


@dataclass(frozen=True, slots=True)
class Truth:
    t: float
    present: bool
    range_m: float | None
    v_radial_mps: float | None


@dataclass(frozen=True, slots=True)
class SimConfig:
    rsa_rate_hz: float = 2.0
    radar_rate_hz: float = 5.0
    truth_rate_hz: float = 5.0
    p0_error_db: float = -4.0  # true P0 - assumed P0
    shadow_sigma_db: float = 3.0  # slow AR(1) shadowing
    shadow_tau_s: float = 3.0
    fast_sigma_db: float = 1.0
    rsa_floor_dbm: float = -100.0  # below: no passive detection
    rsa_latency_s: float = 1.0  # detection / release delay
    radar_max_range_m: float = 25.0  # detection probability 1 below, linear to 0 at +5 m
    radar_min_speed_mps: float = 2.0  # below, the Doppler radar sees nothing
    radar_sigma_m: float = 2.0
    radar_v_sigma_mps: float = 0.3
    radar_outlier_prob: float = 0.02  # range drawn uniformly in [0, 150] m
    drop_prob: float = 0.01  # lost message


def _ticks(rate_hz: float, duration_s: float) -> list[float]:
    if rate_hz <= 0:
        return []
    n = math.floor(duration_s * rate_hz + 1e-9)
    return [k / rate_hz for k in range(n + 1)]


def radar_detection_prob(range_m: float, cfg: SimConfig) -> float:
    """1 up to radar_max_range_m, then linear down to 0 at radar_max_range_m + 5 m."""
    if range_m <= cfg.radar_max_range_m:
        return 1.0
    return max(0.0, 1.0 - (range_m - cfg.radar_max_range_m) / RADAR_FADE_M)


def _rsa_stream(scenario: Scenario, cfg: SimConfig, rng: np.random.Generator, t0: float) -> list:
    model = DEFAULT_MODELS[band_key(scenario.f_center_hz)]
    period = 1.0 / cfg.rsa_rate_hz if cfg.rsa_rate_hz > 0 else 0.0
    a = math.exp(-period / cfg.shadow_tau_s) if cfg.shadow_tau_s > 0 else 0.0
    innov = cfg.shadow_sigma_db * math.sqrt(1.0 - a * a)
    shadow = float(rng.normal(0.0, cfg.shadow_sigma_db))
    out = []
    for i, tv in enumerate(_ticks(cfg.rsa_rate_hz, scenario.duration_s)):
        if i > 0:
            shadow = a * shadow + innov * float(rng.normal())
        # Draw every random number unconditionally so the noise sequence does not depend on presence.
        fast = float(rng.normal(0.0, cfg.fast_sigma_db))
        df = float(rng.normal(0.0, F_JITTER_HZ))
        dbw = float(rng.normal(0.0, BW_JITTER_REL))
        dropped = rng.random() < cfg.drop_prob
        if dropped:
            continue
        # Detection follows presence delayed by rsa_latency_s (both at switch-on and switch-off).
        lagged_range = scenario.range_at(tv - cfg.rsa_latency_s)
        msg = RsaMsg(t=t0 + tv, detected=False)
        if lagged_range is not None:
            p_dbm = model.power_at(max(lagged_range, 0.1)) + cfg.p0_error_db + shadow + fast
            if p_dbm >= cfg.rsa_floor_dbm:
                r, sigma = model.range_from_power(p_dbm)
                msg = RsaMsg(
                    t=t0 + tv,
                    detected=True,
                    f_center_hz=scenario.f_center_hz + df,
                    bw_hz=scenario.bw_hz * max(0.5, 1.0 + dbw),
                    p_dbm=p_dbm,
                    range_m=r,
                    range_sigma_m=sigma,
                )
        out.append((tv, msg))
    return out


def _radar_stream(scenario: Scenario, cfg: SimConfig, rng: np.random.Generator, t0: float) -> list:
    out = []
    for tv in _ticks(cfg.radar_rate_hz, scenario.duration_s):
        # Draw every random number unconditionally so the noise sequence does not depend on presence.
        u_det, u_out, u_outr, u_snr, u_drop = rng.random(5)
        n_r, n_v = rng.normal(size=2)
        if u_drop < cfg.drop_prob:
            continue
        r_true = scenario.range_at(tv)
        v_true = scenario.velocity_at(tv)
        seen = (
            r_true is not None
            and v_true is not None
            and abs(v_true) >= cfg.radar_min_speed_mps
            and u_det < radar_detection_prob(r_true, cfg)
        )
        if not seen:
            msg = RadarMsg(
                t=t0 + tv,
                detected=False,
                range_m=None,
                range_sigma_m=None,
                doppler_hz=0.0,
                v_radial_mps=0.0,
                snr_db=6.0 * float(u_snr),
            )
        else:
            assert r_true is not None and v_true is not None
            if u_out < cfg.radar_outlier_prob:
                r_meas = RADAR_OUTLIER_MAX_M * float(u_outr)
            else:
                r_meas = max(0.1, r_true + cfg.radar_sigma_m * float(n_r))
            v_meas = v_true + cfg.radar_v_sigma_mps * float(n_v)
            msg = RadarMsg(
                t=t0 + tv,
                detected=True,
                range_m=r_meas,
                range_sigma_m=RADAR_RANGE_SIGMA_M,
                doppler_hz=-2.0 * v_meas * RADAR_FREQ_HZ / C_MPS,
                v_radial_mps=v_meas,
                snr_db=min(30.0, 10.0 + 40.0 * math.log10(20.0 / max(r_true, 1.0))),
            )
        out.append((tv, msg))
    return out


def _truth_stream(scenario: Scenario, cfg: SimConfig, t0: float) -> list:
    return [
        (tv, Truth(t=t0 + tv, present=scenario.present(tv), range_m=scenario.range_at(tv),
                   v_radial_mps=scenario.velocity_at(tv)))
        for tv in _ticks(cfg.truth_rate_hz, scenario.duration_s)
    ]


def generate(
    scenario: Scenario,
    cfg: SimConfig = SimConfig(),
    *,
    seed: int = 0,
    t0: float = 0.0,
    only: Literal["rsa", "radar"] | None = None,
) -> Iterator[tuple[float, Msg | Truth]]:
    """Yield (t, item) in virtual time t0 + [0, duration], strictly increasing; pure and deterministic.

    Each stream has its own random generator (spawned from `seed`), so `only` filters messages
    without changing their values. Truth is always emitted. Simultaneous events are ordered
    truth, rsa, radar and separated by 1 µs (the item's own `t` is not shifted).
    """
    rsa_seq, radar_seq = np.random.SeedSequence(seed).spawn(2)
    streams: list[list] = [_truth_stream(scenario, cfg, t0)]
    if only in (None, "rsa"):
        streams.append(_rsa_stream(scenario, cfg, np.random.default_rng(rsa_seq), t0))
    if only in (None, "radar"):
        streams.append(_radar_stream(scenario, cfg, np.random.default_rng(radar_seq), t0))
    events = sorted(
        ((tv, order, i, item) for order, s in enumerate(streams) for i, (tv, item) in enumerate(s)),
        key=lambda e: (e[0], e[1], e[2]),
    )
    prev = -math.inf
    for tv, _, _, item in events:
        t = max(t0 + tv, prev + TIME_BUMP_S)
        prev = t
        yield t, item
