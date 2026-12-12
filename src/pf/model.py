"""Log-distance power <-> range model (SPEC §7.3)."""

from __future__ import annotations

import math
from dataclasses import dataclass

RANGE_MIN_M = 1.0
RANGE_MAX_M = 5000.0
POWER_AT_MIN_RANGE_M = 0.1  # power_at clamps shorter (or non-positive) ranges, like the simulator (sim_msgs)
_MAX_EXPONENT = 10.0  # |log10(range / d0)| bound before 10 ** x: far beyond [1, 5000] m, never overflows


@dataclass(frozen=True, slots=True)
class LogDistanceModel:
    p0_dbm: float  # received power at d0
    n: float = 2.0  # path-loss exponent
    d0_m: float = 1.0
    sigma_db: float = 6.0  # power spread around the model

    def __post_init__(self) -> None:
        if not all(math.isfinite(v) for v in (self.p0_dbm, self.n, self.d0_m, self.sigma_db)):
            raise ValueError(f"non-finite model parameter in {self!r}")
        if self.n <= 0.0 or self.d0_m <= 0.0 or self.sigma_db < 0.0:
            raise ValueError(f"model needs n > 0, d0_m > 0, sigma_db >= 0: {self!r}")

    def power_at(self, range_m: float) -> float:
        """Received power at range_m; ranges below 0.1 m (including <= 0) are clamped to 0.1 m."""
        if math.isnan(range_m):
            raise ValueError("power_at: range is NaN")
        return self.p0_dbm - 10.0 * self.n * math.log10(max(range_m, POWER_AT_MIN_RANGE_M) / self.d0_m)

    def range_from_power(self, p_dbm: float, sigma_db: float | None = None) -> tuple[float, float]:
        """Return (range_m, range_sigma_m); range clamped to [1, 5000] m, sigma first-order."""
        s_db = self.sigma_db if sigma_db is None else sigma_db
        if not (math.isfinite(p_dbm) and math.isfinite(s_db)):
            raise ValueError(f"range_from_power: non-finite power or sigma ({p_dbm!r}, {s_db!r})")
        exponent = min(max((self.p0_dbm - p_dbm) / (10.0 * self.n), -_MAX_EXPONENT), _MAX_EXPONENT)
        r = self.d0_m * 10.0**exponent
        r = min(max(r, RANGE_MIN_M), RANGE_MAX_M)
        sigma = r * math.log(10.0) / (10.0 * self.n) * s_db
        return r, sigma


DEFAULT_MODELS: dict[str, LogDistanceModel] = {
    "2g4": LogDistanceModel(p0_dbm=-18.0),  # 20 dBm EIRP + 2 dBi - 40.2 dB (free space at 1 m, 2.44 GHz)
    "5g8": LogDistanceModel(p0_dbm=-32.0),  # 14 dBm EIRP + 2 dBi - 47.7 dB (5.8 GHz)
}
