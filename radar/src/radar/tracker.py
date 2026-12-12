"""M-of-N confirmation (spec §8 bonus B1).

A detection is published only if at least M of the last N frames (current one included) have a
detected peak within ±tol_hz of the current Doppler. Otherwise the frame goes out as
`detected=False`, `reason="unconfirmed"`, Doppler/speed 0.0, range None, `sign_source="none"`
(as every other non-detection), SNR unchanged.

Doppler matching: signed `doppler_hz` values are compared; if either of the two frames has a
weak sign (`sign_source` in {"prev", "default"}), equality in absolute value is accepted too
(the magnitude is measured, the sign may only be a guess).
"""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import replace

from radar.types import Detection

WEAK_SIGNS = ("prev", "default")


def parse_confirm(s: str) -> tuple[int, int]:
    """'M/N' -> (M, N) with 1 <= M <= N; argparse-friendly error messages (French)."""
    m_s, sep, n_s = str(s).strip().partition("/")
    try:
        if not sep:
            raise ValueError
        m, n = int(m_s), int(n_s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"format M/N attendu (ex. 3/5), reçu {s!r}") from None
    if m < 1 or n < 1:
        raise argparse.ArgumentTypeError(f"M et N doivent être des entiers ≥ 1, reçu {s!r}")
    if m > n:
        raise argparse.ArgumentTypeError(f"M doit être ≤ N, reçu {s!r}")
    return m, n


class MOfNConfirmer:
    """Stateful filter: call it on each raw Detection in frame order, it returns the published one."""

    def __init__(self, m: int, n: int, tol_hz: float = 15.0):
        if not (isinstance(m, int) and isinstance(n, int) and 1 <= m <= n):
            raise ValueError(f"confirmation M/N invalide : {m}/{n} (entiers, 1 ≤ M ≤ N)")
        self.m = m
        self.n = n
        self.tol_hz = float(tol_hz)
        # (doppler_hz, sign_source) of the previous N-1 raw frames; None = no detected peak
        self._hist: deque[tuple[float, str] | None] = deque(maxlen=n - 1)
        self.suppressed = 0

    def reset(self) -> None:
        self._hist.clear()

    def _match(self, a: tuple[float, str], b: tuple[float, str]) -> bool:
        if abs(a[0] - b[0]) <= self.tol_hz:
            return True
        if a[1] in WEAK_SIGNS or b[1] in WEAK_SIGNS:
            return abs(abs(a[0]) - abs(b[0])) <= self.tol_hz
        return False

    def __call__(self, det: Detection) -> Detection:
        cur = (float(det.doppler_hz), det.sign_source) if det.detected else None
        out = det
        if cur is not None:
            hits = 1 + sum(1 for h in self._hist if h is not None and self._match(h, cur))
            if hits < self.m:
                self.suppressed += 1
                out = replace(det, detected=False, doppler_hz=0.0, v_radial_mps=0.0,
                              range_m=None, range_sigma_m=None, sign_source="none", reason="unconfirmed")
        if self.n > 1:
            self._hist.append(cur)
        return out
