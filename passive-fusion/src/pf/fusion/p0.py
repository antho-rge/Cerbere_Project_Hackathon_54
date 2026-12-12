"""Scalar Kalman recalibrator of the passive model's P0 (SPEC §7.12)."""

from __future__ import annotations

import math

from pf.model import LogDistanceModel


class P0Recalibrator:
    """Estimates b (dB) such that P0_true = P0_model + b, from (power, reference range) pairs."""

    def __init__(
        self, sigma_prior_db: float, *, sigma_meas_db: float = 3.0, drift_db_per_sqrt_s: float = 0.02
    ) -> None:
        self.offset_db: float = 0.0
        self.sigma_db: float = float(sigma_prior_db)
        self.n_updates: int = 0
        self.sigma_meas_db = float(sigma_meas_db)
        self.drift_db_per_sqrt_s = float(drift_db_per_sqrt_s)
        self._t: float | None = None

    def update(
        self, t: float, p_dbm: float, model: LogDistanceModel, r_ref_m: float, sigma_r_ref_m: float
    ) -> None:
        """One update; `model` is the uncorrected band model, r_ref the trusted (radar-backed) range.

        Ignored (state untouched) when any input is non-finite, r_ref <= 0, or both variances are zero.
        """
        if not all(math.isfinite(x) for x in (t, p_dbm, r_ref_m, sigma_r_ref_m)) or not (r_ref_m > 0.0):
            return
        var = self.sigma_db**2
        if self._t is not None:
            dt = max(float(t) - self._t, 0.0)
            var += self.drift_db_per_sqrt_s**2 * dt
        innovation = p_dbm - model.power_at(r_ref_m) - self.offset_db
        ref_db = 10.0 * model.n / math.log(10.0) * max(sigma_r_ref_m, 0.0) / r_ref_m
        r_var = self.sigma_meas_db**2 + ref_db**2
        if not (math.isfinite(var + r_var) and var + r_var > 0.0 and math.isfinite(innovation)):
            return
        gain = var / (var + r_var)
        self._t = float(t) if self._t is None else max(self._t, float(t))
        self.offset_db += gain * innovation
        self.sigma_db = math.sqrt(max(0.0, (1.0 - gain) * var))
        self.n_updates += 1

    def corrected(self, model: LogDistanceModel, sigma_fast_db: float = 2.5) -> LogDistanceModel:
        """Band model with P0 shifted by the learned offset and the matching power spread."""
        return LogDistanceModel(
            p0_dbm=model.p0_dbm + self.offset_db,
            n=model.n,
            d0_m=model.d0_m,
            sigma_db=math.sqrt(sigma_fast_db**2 + self.sigma_db**2),
        )
