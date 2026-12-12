"""Log-distance power <-> range model (SPEC §7.3)."""

from __future__ import annotations

import math
from dataclasses import dataclass

RANGE_MIN_M = 1.0
RANGE_MAX_M = 5000.0


@dataclass(frozen=True, slots=True)
class LogDistanceModel:
    p0_dbm: float  # received power at d0
    n: float = 2.0  # path-loss exponent
    d0_m: float = 1.0
    sigma_db: float = 6.0  # power spread around the model

    def power_at(self, range_m: float) -> float:
        return self.p0_dbm - 10.0 * self.n * math.log10(range_m / self.d0_m)

    def range_from_power(self, p_dbm: float, sigma_db: float | None = None) -> tuple[float, float]:
        """Return (range_m, range_sigma_m); range clamped to [1, 5000] m, sigma first-order."""
        s_db = self.sigma_db if sigma_db is None else sigma_db
        r = self.d0_m * 10.0 ** ((self.p0_dbm - p_dbm) / (10.0 * self.n))
        r = min(max(r, RANGE_MIN_M), RANGE_MAX_M)
        sigma = r * math.log(10.0) / (10.0 * self.n) * s_db
        return r, sigma


DEFAULT_MODELS: dict[str, LogDistanceModel] = {
    "2g4": LogDistanceModel(p0_dbm=-18.0),  # 20 dBm EIRP + 2 dBi - 40.2 dB (free space at 1 m, 2.44 GHz)
    "5g8": LogDistanceModel(p0_dbm=-32.0),  # 14 dBm EIRP + 2 dBi - 47.7 dB (5.8 GHz)
}
