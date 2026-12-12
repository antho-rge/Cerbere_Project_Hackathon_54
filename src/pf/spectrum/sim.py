"""Synthetic spectrum source driven by a ground-truth scenario (SPEC §7.7)."""

from __future__ import annotations

import math
import time
from collections.abc import Iterator

import numpy as np

from pf.config import BANDS_HZ, band_key
from pf.model import DEFAULT_MODELS, LogDistanceModel
from pf.scenario import Scenario
from pf.spectrum.base import SpectrumFrame

WIFI_CENTERS_HZ: tuple[float, ...] = (2.412e9, 2.437e9, 2.462e9, 5.745e9)
WIFI_BW_HZ = 20e6
WIFI_DBM_PER_BIN = -80.0
WIFI_BURST_PROB = 0.3
SHADOW_TAU_S = 3.0
TRUE_P0_OFFSET_DB = -4.0


def make_grid(bin_hz: float, bands_hz: tuple[tuple[float, float], ...] = BANDS_HZ) -> np.ndarray:
    """Bin centres covering each band with spacing `bin_hz`, strictly increasing.

    Raises `ValueError` when the bands hold no whole bin (no band, or bands narrower than `bin_hz`).
    """
    parts = []
    for lo, hi in sorted(bands_hz):
        n = math.floor((hi - lo) / bin_hz + 1e-9)
        parts.append(lo + bin_hz / 2.0 + bin_hz * np.arange(max(n, 0), dtype=np.float64))
    grid = np.concatenate(parts) if parts else np.empty(0, dtype=np.float64)
    if grid.size == 0:
        raise ValueError(f"aucune case de {bin_hz / 1e3:.0f} kHz dans les bandes demandées : {tuple(bands_hz)}")
    return grid


def default_true_model(scenario: Scenario) -> LogDistanceModel:
    base = DEFAULT_MODELS[band_key(scenario.f_center_hz)]
    return LogDistanceModel(
        p0_dbm=base.p0_dbm + TRUE_P0_OFFSET_DB, n=base.n, d0_m=base.d0_m, sigma_db=base.sigma_db
    )


def _db_to_lin(db: float | np.ndarray) -> float | np.ndarray:
    return 10.0 ** (np.asarray(db) / 10.0)


class SimSource:
    """Noise + bursty Wi-Fi + a flat drone emitter following `scenario` (implements SpectrumSource)."""

    name = "sim"

    def __init__(
        self,
        scenario: Scenario,
        *,
        seed: int = 0,
        sweep_rate_hz: float = 8.0,
        bin_hz: float = 200e3,
        realtime: bool = False,
        t0: float | None = None,
        true_model: LogDistanceModel | None = None,
        noise_dbm: float = -105.0,
        wifi: bool = True,
        drone_duty: float = 1.0,
        shadow_sigma_db: float = 3.0,
        loop: bool = False,
    ) -> None:
        if sweep_rate_hz <= 0:
            raise ValueError("sweep_rate_hz must be > 0")
        self.scenario = scenario
        self.seed = seed
        self.sweep_rate_hz = float(sweep_rate_hz)
        self.bin_hz = float(bin_hz)
        self.realtime = realtime
        self.t0 = t0
        self.true_model = true_model if true_model is not None else default_true_model(scenario)
        self.noise_dbm = noise_dbm
        self.wifi = wifi
        self.drone_duty = drone_duty
        self.shadow_sigma_db = shadow_sigma_db
        self.loop = loop
        self._closed = False

        self.freqs_hz = make_grid(self.bin_hz)
        self.drone_mask = np.abs(self.freqs_hz - scenario.f_center_hz) < scenario.bw_hz / 2.0
        self.n_drone_bins = int(self.drone_mask.sum())
        self.wifi_masks = [np.abs(self.freqs_hz - fc) < WIFI_BW_HZ / 2.0 for fc in WIFI_CENTERS_HZ]

    def frames(self) -> Iterator[SpectrumFrame]:
        rng = np.random.default_rng(self.seed)
        n = self.freqs_hz.size
        dt = 1.0 / self.sweep_rate_hz
        duration = self.scenario.duration_s
        t0 = time.time() if self.t0 is None else self.t0
        wall0 = time.monotonic()
        noise_lin = float(_db_to_lin(self.noise_dbm))
        wifi_lin = float(_db_to_lin(WIFI_DBM_PER_BIN))
        a = math.exp(-dt / SHADOW_TAU_S)
        b = math.sqrt(1.0 - a * a)
        shadow = self.shadow_sigma_db * rng.standard_normal()

        k = 0
        while not self._closed:
            elapsed = k * dt
            if self.loop and duration > 0:
                ts = elapsed % duration
            else:
                ts = elapsed
                if ts > duration + 1e-9:
                    return
            if self.realtime:
                delay = wall0 + elapsed - time.monotonic()
                if delay > 0:
                    time.sleep(delay)

            lin = noise_lin * rng.standard_exponential(n)
            if self.wifi:
                bursts = rng.random(len(self.wifi_masks)) < WIFI_BURST_PROB
                for on, mask in zip(bursts, self.wifi_masks, strict=True):
                    if on:
                        lin[mask] += wifi_lin * rng.standard_exponential(int(mask.sum()))
            if k > 0:
                shadow = a * shadow + b * self.shadow_sigma_db * rng.standard_normal()
            active = rng.random() < self.drone_duty
            r = self.scenario.range_at(ts)
            if r is not None and active and self.n_drone_bins > 0:
                total_dbm = self.true_model.power_at(max(r, 0.1)) + shadow  # log-distance undefined at 0
                per_bin = float(_db_to_lin(total_dbm)) / self.n_drone_bins
                lin[self.drone_mask] += per_bin * rng.standard_exponential(self.n_drone_bins)

            yield SpectrumFrame(
                t=t0 + elapsed,
                freqs_hz=self.freqs_hz,
                power_dbm=(10.0 * np.log10(lin)).astype(np.float32),
                bin_hz=self.bin_hz,
                rbw_hz=self.bin_hz,
                calibrated=True,
            )
            k += 1

    def close(self) -> None:
        self._closed = True
