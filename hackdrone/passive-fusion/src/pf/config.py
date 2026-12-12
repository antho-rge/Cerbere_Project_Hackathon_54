"""Shared constants: bands, ports, defaults."""

from __future__ import annotations

BANDS_HZ: tuple[tuple[float, float], ...] = ((2.400e9, 2.480e9), (5.725e9, 5.885e9))  # ISM (sim, tests)
# Default listening bands of pf-detect: 2.4 GHz ISM and its edges (some RC/video links go up to
# 2.5 GHz); 5.8 GHz from 5645 MHz (FPV band E) up to 6.2 GHz, the top of the RSA306B (a HackRF
# source is cut at 6 GHz).
SCAN_BANDS_HZ: tuple[tuple[float, float], ...] = ((2.400e9, 2.500e9), (5.645e9, 6.200e9))
PORT_CONTRACT = 5005
PORT_TELEMETRY = 5006
PORT_HTTP = 8000
MSG_PERIOD_S = 0.5  # rsa message period
RADAR_FREQ_HZ = 869.85e6  # simulator only (doppler = -2*v/lambda)
C_MPS = 299_792_458.0


def band_key(f_center_hz: float) -> str:
    """Return "2g4" below 4 GHz, "5g8" otherwise."""
    return "2g4" if f_center_hz < 4e9 else "5g8"
