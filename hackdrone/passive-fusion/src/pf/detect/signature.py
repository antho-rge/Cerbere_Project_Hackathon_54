"""DJI video-link signature (OcuSync / O3 / O4) on the detector's "continuous" statistic.

A DJI video downlink is a wideband OFDM carrier sent almost all the time. On a 200 kHz-bin
spectrum it is a *plateau*: flat top (a few dB of ripple), walls that fall 20-30 dB within one
or two bins, and only low spectral-regrowth shoulders on each side. Its occupied width is about
90 % of the channel: ~9.4 MHz (10 MHz channel), ~18 MHz (20), ~36 MHz (40), ~54 MHz (60, seen on
the 2026-12-12 RSA recording at 5.8 GHz: 5739-5792.5 MHz, +-1.5 dB, walls 28 dB).

The plain detector merges a plateau with its shoulders and its neighbours (that 54 MHz video was
reported 85-135 MHz wide), and a band lock taken earlier on a bursty 2.4 GHz emitter kept the
video in the "other emitters" list. This module finds the plateaus inside a hot group so that the
detector can report the video itself, at its true width, and give it priority.

Pure numpy, no state. Limit (README): a Wi-Fi network with a near-100 % duty cycle at 20 or
40 MHz has the same shape; only "continuous" groups are examined, which removes ordinary Wi-Fi.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

DJI_VIDEO = "dji_video"
# Skydroid H16/R16 video link (Hexadrone Tundra 2): TDD OFDM block, 3 ms on every 5 ms, so it is
# seen on the "bursty" statistic. Public H16 IQ (RFUAV, 2440 MHz): 18.4 MHz at -10 dB, 17.8 MHz at
# -3 dB, ripple 1.4 dB, hard walls. The 10 MHz mode is not used: never recorded, and on the
# 2026-12-12 runs it fired on narrow Wi-Fi/RC bursts.
SKYDROID_VIDEO = "skydroid_video"
VIDEO_SIGNATURES = (DJI_VIDEO, SKYDROID_VIDEO)
SKYDROID_MODES_HZ: tuple[tuple[float, float, float], ...] = (
    (20e6, 16.8e6, 19.8e6),
)
SKYDROID_BAND_HZ = (2.400e9, 2.4835e9)

# Occupied (plateau) widths accepted for each nominal DJI channel width, Hz.
DJI_MODES_HZ: tuple[tuple[float, float, float], ...] = (
    (10e6, 7.6e6, 11.0e6),
    (20e6, 15.6e6, 21.0e6),
    (40e6, 33.0e6, 41.0e6),
    (60e6, 49.0e6, 60.0e6),
)


@dataclass(frozen=True, slots=True)
class SignatureConfig:
    top_drop_db: float = 6.0  # a plateau bin is within this of the plateau level
    min_snr_db: float = 12.0  # plateau level above the "continuous" reference
    min_wall_db: float = 10.0  # level drop just outside each wall
    max_ripple_db: float = 3.5  # std of the plateau bins (dB)
    min_inside_frac: float = 0.8  # fraction of plateau bins within top_drop_db of the level
    wall_hz: tuple[float, float] = (0.6e6, 1.8e6)  # where the drop outside a wall is measured
    max_hole_hz: float = 0.8e6  # tolerated dip inside a plateau (DC notch, missing bins)
    max_plateaus: int = 6  # per group
    # Touching plateaus closer than this in level are one emitter (halves swept at different
    # times); a regrowth shoulder, 20-30 dB below its plateau, is never merged into it.
    max_merge_db: float = 10.0


@dataclass(frozen=True, slots=True)
class Plateau:
    lo: int  # first bin index (inclusive, whole grid)
    hi: int  # last bin index (inclusive)
    width_hz: float
    level_db: float  # median level of the plateau
    snr_db: float  # level above the reference
    ripple_db: float
    wall_db: float  # smaller of the two drops outside the walls (-inf: not measurable)
    mode_hz: float | None  # nominal DJI channel width, None: not a DJI width
    signature: str | None  # DJI_VIDEO when every criterion holds


def dji_mode_hz(width_hz: float, modes: tuple[tuple[float, float, float], ...] = DJI_MODES_HZ) -> float | None:
    """Nominal channel width (DJI by default) matching an occupied width, None if none does."""
    for nominal, lo, hi in modes:
        if lo <= width_hz <= hi:
            return nominal
    return None


def find_plateaus(
    level_db: np.ndarray,
    ref_db: np.ndarray,
    segment: np.ndarray,
    lo: int,
    hi: int,
    bin_hz: float,
    cfg: SignatureConfig | None = None,
    modes: tuple[tuple[float, float, float], ...] = DJI_MODES_HZ,
    label: str = DJI_VIDEO,
) -> list[Plateau]:
    """Plateaus of ``level_db`` inside bins [lo, hi] (whole-grid arrays and indices), by frequency.

    ``level_db``: per-bin "continuous" statistic (median, dB; NaN = no sample).
    ``ref_db``: per-bin "continuous" reference (dB). ``segment``: band index of each bin; a wall
    is measured inside the plateau's band only (a plateau cut by a band edge gets no signature).

    Greedy: the highest remaining bin seeds a plateau, which extends while the smoothed level
    stays within ``top_drop_db`` of the plateau level (holes up to ``max_hole_hz``); its bins are
    then removed and the next seed is taken, while it stands ``min_snr_db`` above the reference.
    Touching plateaus of similar level are merged: one emitter whose halves were measured at different levels
    (the RSA sweeps a wide plateau in several 40 MHz segments, at different times).
    """
    cfg = cfg or SignatureConfig()
    raw = np.asarray(level_db[lo : hi + 1], dtype=np.float64)
    if raw.size < 2 or np.all(np.isnan(raw)):
        return []
    sm = _smooth3(raw)
    ref = np.asarray(ref_db[lo : hi + 1], dtype=np.float64)
    free = np.isfinite(sm)
    max_hole = max(0, round(cfg.max_hole_hz / bin_hz))
    w_a = max(1, round(cfg.wall_hz[0] / bin_hz))
    w_b = max(w_a, round(cfg.wall_hz[1] / bin_hz))
    r = max(1, round(1e6 / bin_hz))
    spans: list[tuple[int, int]] = []
    for _ in range(cfg.max_plateaus):
        cand = np.where(free, sm, -np.inf)
        k = int(np.argmax(cand))
        if not np.isfinite(cand[k]) or cand[k] - ref[k] < cfg.min_snr_db:
            break
        top = float(np.nanmedian(sm[max(0, k - r) : k + r + 1]))  # plateau level around the seed
        thr = top - cfg.top_drop_db
        a = _extend(sm, free, k, -1, thr, max_hole)
        b = _extend(sm, free, k, 1, thr, max_hole)
        free[a : b + 1] = False
        spans.append((a, b))
    spans.sort()
    merged: list[list[float]] = []  # [a, b, level]
    for a, b in spans:
        level = float(np.nanmedian(sm[a : b + 1]))
        if merged and a - merged[-1][1] - 1 <= max_hole and abs(level - merged[-1][2]) <= cfg.max_merge_db:
            merged[-1][1] = b
            merged[-1][2] = float(np.nanmedian(sm[int(merged[-1][0]) : b + 1]))
        else:
            merged.append([a, b, level])
    return [
        _classify(level_db, ref_db, segment, lo + int(a), lo + int(b), bin_hz, cfg, (w_a, w_b), modes, label)
        for a, b, _ in merged
    ]


def _smooth3(x: np.ndarray) -> np.ndarray:
    """3-bin running median (NaN-aware): removes single-bin dips and spikes."""
    if x.size < 3:
        return x.copy()
    pad = np.concatenate(([x[0]], x, [x[-1]]))
    stack = np.stack([pad[:-2], pad[1:-1], pad[2:]])
    if not np.isnan(stack).any():
        return np.median(stack, axis=0)
    out = np.full(x.shape, np.nan)
    ok = ~np.all(np.isnan(stack), axis=0)
    out[ok] = np.nanmedian(stack[:, ok], axis=0)
    return out


def _extend(sm: np.ndarray, free: np.ndarray, k: int, step: int, thr: float, max_hole: int) -> int:
    """Last index reached from ``k`` in direction ``step`` while the level stays >= ``thr``.

    Up to ``max_hole`` bins in a row may be below ``thr`` or missing (NaN); bins already taken by
    another plateau stop the extension.
    """
    end, hole, j = k, 0, k + step
    while 0 <= j < sm.size:
        val = sm[j]
        if np.isfinite(val) and not free[j]:
            break  # another plateau
        if np.isfinite(val) and val >= thr:
            end, hole = j, 0
        else:
            hole += 1
            if hole > max_hole:
                break
        j += step
    return end


def _classify(
    level_db: np.ndarray,
    ref_db: np.ndarray,
    segment: np.ndarray,
    ga: int,
    gb: int,
    bin_hz: float,
    cfg: SignatureConfig,
    wall_bins: tuple[int, int],
    modes: tuple[tuple[float, float, float], ...] = DJI_MODES_HZ,
    label: str = DJI_VIDEO,
) -> Plateau:
    """Measure the plateau [ga, gb] on the raw statistic (smoothing would hide the ripple)."""
    n = level_db.size
    body = np.asarray(level_db[ga : gb + 1], dtype=np.float64)
    body = body[np.isfinite(body)]
    if body.size:
        level = float(np.median(body))
        ripple = float(np.std(body))
        inside = float(np.mean(body >= level - cfg.top_drop_db))
    else:
        level, ripple, inside = float("nan"), float("inf"), 0.0
    refs = np.asarray(ref_db[ga : gb + 1], dtype=np.float64)
    snr = level - float(np.median(refs[np.isfinite(refs)])) if np.isfinite(refs).any() else float("nan")
    width = (gb - ga + 1) * bin_hz
    w_a, w_b = wall_bins
    walls = []
    for side in (-1, 1):
        edge = ga if side < 0 else gb
        idx = [edge + side * d for d in range(w_a, w_b + 1)]
        idx = [i for i in idx if 0 <= i < n and segment[i] == segment[edge]]
        vals = np.asarray(level_db[idx], dtype=np.float64) if idx else np.array([])
        vals = vals[np.isfinite(vals)]
        # Not enough of the outside measured (band edge, no samples): unknown wall, no signature.
        enough = vals.size >= max(1, (w_b - w_a + 1) // 2)
        walls.append(level - float(np.median(vals)) if enough else float("-inf"))
    wall = float(min(walls))
    mode = dji_mode_hz(width, modes)
    ok = (
        mode is not None
        and body.size >= 2
        and snr >= cfg.min_snr_db
        and wall >= cfg.min_wall_db
        and ripple <= cfg.max_ripple_db
        and inside >= cfg.min_inside_frac
    )
    return Plateau(ga, gb, width, level, snr, ripple, wall, mode, label if ok else None)
