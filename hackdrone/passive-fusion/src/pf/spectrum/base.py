"""Receiver-independent spectrum types (SPEC §7.5)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

import numpy as np


@dataclass(frozen=True, slots=True)
class SpectrumFrame:
    t: float  # Unix s, end of sweep
    freqs_hz: np.ndarray  # float64, (N,), bin centres, strictly increasing, gaps allowed between bands
    power_dbm: np.ndarray  # float32, (N,), power per bin
    bin_hz: float  # bin spacing within a band
    rbw_hz: float  # equivalent noise bandwidth of a bin
    calibrated: bool  # True: absolute dBm (RSA). False: relative dB (hackrf_sweep)
    overrange: bool = False  # input saturation reported by the receiver


class SpectrumSource(Protocol):
    name: str  # "rsa" | "hackrf" | "sim" | "replay"

    def frames(self) -> Iterator[SpectrumFrame]: ...  # frequency grid is constant across frames

    def close(self) -> None: ...
