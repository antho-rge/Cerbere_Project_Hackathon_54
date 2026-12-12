"""Shared constants: bands, ports, defaults."""

from __future__ import annotations

BANDS_HZ: tuple[tuple[float, float], ...] = ((2.400e9, 2.480e9), (5.725e9, 5.885e9))
PORT_CONTRACT = 5005
PORT_TELEMETRY = 5006
PORT_HTTP = 8000
MSG_PERIOD_S = 0.5  # rsa message period
RADAR_FREQ_HZ = 869.85e6  # simulator only (doppler = -2*v/lambda)
C_MPS = 299_792_458.0


def band_key(f_center_hz: float) -> str:
    """Return "2g4" below 4 GHz, "5g8" otherwise."""
    return "2g4" if f_center_hz < 4e9 else "5g8"
