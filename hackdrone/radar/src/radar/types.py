"""Shared data types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np


@dataclass
class Detection:
    t: float
    detected: bool
    doppler_hz: float  # 0.0 if not detected
    v_radial_mps: float  # 0.0 if not detected
    snr_db: float
    range_m: float | None
    range_sigma_m: float | None
    # debug only, never sent on port 5005
    sign_source: str = "none"  # "mt" | "iq" | "prev" | "default" | "none"
    reason: str = ""  # "", "below_threshold", "slow_clutter", "unlocked", "clipping"
    tone_snr_db: tuple[float, ...] = ()
    direct_dbfs: tuple[float, ...] = ()
    freq_offset_hz: tuple[float, ...] = ()


class IQSource(Protocol):
    sample_rate: int

    def read(self, n: int) -> np.ndarray | None:  # complex64, length n; None at end of stream
        ...

    def close(self) -> None: ...
