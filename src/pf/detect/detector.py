"""Receiver-independent detector core (SPEC §7.6).

Pure: the only clock is ``frame.t``. Frames go in through :meth:`Detector.push`; a
:class:`Detection` comes out every ``period_s`` (also while learning the reference).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile
import warnings
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np

from pf.spectrum.base import SpectrumFrame

Kind = Literal["continuous", "bursty"]
_KINDS: tuple[Kind, Kind] = ("continuous", "bursty")
_EPS_T = 1e-6  # time tolerance against float accumulation in frame timestamps
_JUMP_FACTOR = 1.5  # neighbour spacing above this many bin_hz = jump between bands
# Spread between the "bursty" and "continuous" references used to floor the latter (see _arm
# and _spread_db).
_SPREAD_PCT = 20.0  # low percentile of the per-bin spread, robust to a Wi-Fi majority of bins
_SPREAD_PCT_GAIN = 1.33  # noise-only median / p20 of the per-bin spread (exponential noise)
_SPREAD_MIN_DB = 3.0
_SPREAD_MAX_DB = 9.0


@dataclass(frozen=True, slots=True)
class DetectorConfig:
    window_s: float = 1.0  # sliding window of the statistics
    period_s: float = 0.5  # evaluation period
    baseline_s: float = 20.0  # reference learning duration
    margin_db: float = 5.0  # required excess above the reference
    min_bw_hz: float = 3e6  # minimal width of a detection
    max_gap_hz: float = 1.5e6  # tolerated hole inside a group
    confirm: int = 2  # consecutive positive evaluations to trigger
    release: int = 4  # consecutive negative evaluations to release
    ignore_hz: tuple[tuple[float, float], ...] = ()  # excluded bands (e.g. 2.4 GHz full of Wi-Fi)


@dataclass(frozen=True, slots=True)
class Reference:
    freqs_hz: np.ndarray  # (N,)
    levels_db: np.ndarray  # (2, N): row 0 = "continuous", row 1 = "bursty"
    bin_hz: float
    meta: dict = field(default_factory=dict)  # backend, gains, reference level, date, duration

    def save(self, path: Path) -> None:
        """Write a ``.npz`` (exactly at ``path``) with ``meta`` stored as a JSON string.

        The parent directory is created if needed. The file is written next to its destination
        then renamed: an interrupted save never leaves a truncated reference behind.
        """
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                np.savez(
                    fh,
                    freqs_hz=np.asarray(self.freqs_hz, dtype=np.float64),
                    levels_db=np.asarray(self.levels_db, dtype=np.float32),
                    bin_hz=np.float64(self.bin_hz),
                    meta=np.array(json.dumps(self.meta)),
                )
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    @staticmethod
    def load(path: Path) -> Reference:
        with np.load(Path(path), allow_pickle=False) as z:
            return Reference(
                freqs_hz=np.asarray(z["freqs_hz"], dtype=np.float64),
                levels_db=np.asarray(z["levels_db"], dtype=np.float32),
                bin_hz=float(z["bin_hz"]),
                meta=json.loads(str(z["meta"])),
            )


@dataclass(frozen=True, slots=True)
class Detection:
    t: float
    detected: bool  # state after hysteresis
    f_center_hz: float | None
    bw_hz: float | None
    p_dbm: float | None
    kind: Kind | None
    excess_db: float | None  # maximal excess inside the band


@dataclass(frozen=True, slots=True)
class _Group:
    kind: Kind
    lo: int  # first bin index (inclusive)
    hi: int  # last bin index (inclusive)
    f_center_hz: float
    bw_hz: float
    p_dbm: float
    excess_db: float


class Detector:
    state: Literal["baseline", "armed"]
    baseline_progress: float
    reference: Reference | None

    def __init__(self, cfg: DetectorConfig, reference: Reference | None = None) -> None:
        self.cfg = cfg
        self.reference = reference
        self.state = "armed" if reference is not None else "baseline"
        self.baseline_progress = 1.0 if reference is not None else 0.0

        # Working grid: the reference grid if given, else the first frame's grid.
        self._freqs: np.ndarray | None = None
        self._bin_hz: float = 0.0
        self._segment: np.ndarray | None = None  # band index of each bin
        self._ignore: np.ndarray | None = None  # bool mask of ignored bins
        if reference is not None:
            self._set_grid(np.asarray(reference.freqs_hz, dtype=np.float64), float(reference.bin_hz))
        self._levels: np.ndarray | None = None  # (2, N) running max while learning
        self._thr: np.ndarray | None = None  # (2, N) effective references once armed
        if reference is not None:
            self._arm(np.asarray(reference.levels_db, dtype=np.float64))
        self._warned_grid = False

        self._window: deque[tuple[float, np.ndarray]] = deque()
        self._t_start: float | None = None  # first frame time (start of learning)
        self._next_eval: float | None = None
        self._n_baseline_evals = 0
        self._last_frame: SpectrumFrame | None = None

        self._detected = False
        self._pos = 0
        self._neg = 0
        self._stats: np.ndarray | None = None  # (2, N) last statistics in dB

    # ------------------------------------------------------------------ grid

    def _set_grid(self, freqs: np.ndarray, bin_hz: float) -> None:
        if freqs.size == 0:
            raise ValueError("empty frequency grid: no spectrum bin inside the requested bands")
        self._freqs = freqs
        self._bin_hz = bin_hz
        jumps = np.diff(freqs) > _JUMP_FACTOR * bin_hz
        self._segment = np.concatenate(([0], np.cumsum(jumps)))
        ignore = np.zeros(freqs.shape, dtype=bool)
        for lo, hi in self.cfg.ignore_hz:
            ignore |= (freqs >= min(lo, hi)) & (freqs <= max(lo, hi))
        self._ignore = ignore

    def _on_grid(self, frame: SpectrumFrame) -> np.ndarray:
        """Frame power in dB on the working grid (interpolated if the grid differs).

        Non-finite values (corrupted trace, ``log10(0)``) become NaN: missing samples that the
        statistics skip, instead of poisoning them.
        """
        power = np.array(frame.power_dbm, dtype=np.float64)  # own copy: modified below
        power[~np.isfinite(power)] = np.nan
        freqs = np.asarray(frame.freqs_hz, dtype=np.float64)
        if freqs.size == 0:
            raise ValueError("empty spectrum frame: no spectrum bin inside the requested bands")
        if self._freqs is None:
            self._set_grid(freqs.copy(), float(frame.bin_hz))
            return power
        if freqs.shape == self._freqs.shape and np.array_equal(freqs, self._freqs):
            return power
        if not self._warned_grid:
            warnings.warn(
                f"spectrum grid ({freqs.size} bins) differs from the reference grid "
                f"({self._freqs.size} bins): frames are interpolated onto the reference grid",
                RuntimeWarning,
                stacklevel=3,
            )
            self._warned_grid = True
        return np.interp(self._freqs, freqs, power)

    # ------------------------------------------------------------------ push

    def push(self, frame: SpectrumFrame) -> Detection | None:
        t = float(frame.t)
        power = self._on_grid(frame)
        self._last_frame = frame
        if self._t_start is None:
            self._t_start = t

        win = self._window
        while win and t - win[0][0] >= self.cfg.window_s - _EPS_T:
            win.popleft()
        win.append((t, power))

        if self.state == "baseline":
            elapsed = t - self._t_start
            progress = elapsed / self.cfg.baseline_s if self.cfg.baseline_s > 0 else 1.0
            self.baseline_progress = min(1.0, max(0.0, progress))

        if self._next_eval is not None and t < self._next_eval - _EPS_T:
            return None
        if len(win) < 3:
            return None
        self._next_eval = t + self.cfg.period_s
        return self._evaluate(t)

    # ------------------------------------------------------------ evaluation

    def _evaluate(self, t: float) -> Detection:
        frames_db = np.stack([p for _, p in self._window])  # (W, N), NaN = missing sample
        finite = not np.isnan(frames_db).any()
        stats = _window_stats(frames_db, finite)
        self._stats = stats

        if self.state == "baseline":
            # fmax: a bin missing in this window keeps its previous level
            self._levels = stats.copy() if self._levels is None else np.fmax(self._levels, stats)
            self._n_baseline_evals += 1
            if t - self._t_start >= self.cfg.baseline_s - _EPS_T:
                self._finish_baseline(t)
            return Detection(t, False, None, None, None, None, None)

        lin = 10.0 ** (frames_db / 10.0)
        if finite:
            mean_lin = np.mean(lin, axis=0)
        else:
            n = np.sum(~np.isnan(lin), axis=0)
            mean_lin = np.nansum(lin, axis=0) / np.maximum(n, 1)  # 0 where no sample at all
        group = self._best_group(stats, mean_lin)
        self._hysteresis(group is not None)
        if self._detected and group is not None:
            return Detection(
                t, True, group.f_center_hz, group.bw_hz, group.p_dbm, group.kind, group.excess_db
            )
        return Detection(t, self._detected, None, None, None, None, None)

    def _finish_baseline(self, t: float) -> None:
        frame = self._last_frame
        meta = {
            "date": _dt.datetime.fromtimestamp(t, tz=_dt.UTC).isoformat(),
            "t_start": self._t_start,
            "t_end": t,
            "duration_s": t - self._t_start,
            "baseline_s": self.cfg.baseline_s,
            "n_evals": self._n_baseline_evals,
            "window_s": self.cfg.window_s,
            "rbw_hz": None if frame is None else float(frame.rbw_hz),
            "calibrated": None if frame is None else bool(frame.calibrated),
        }
        self.reference = Reference(
            freqs_hz=self._freqs.copy(),
            levels_db=self._levels.astype(np.float32),
            bin_hz=self._bin_hz,
            meta=meta,
        )
        self.state = "armed"
        self.baseline_progress = 1.0
        self._arm(self._levels)

    def _arm(self, levels: np.ndarray) -> None:
        """Effective references used for the excess (see NOTES.md, L4).

        Row 1 ("bursty") is the learned reference as is. Row 0 ("continuous") is floored at the
        bursty reference minus the typical spread between the two statistics: a bursty source seen
        during learning (Wi-Fi) must not trigger as "continuous" the moment its duty cycle exceeds
        50 % over one window, which a 20 s max-learning almost never sees.
        """
        levels = _fill_non_finite(np.asarray(levels, dtype=np.float64), ~self._ignore)
        use = ~self._ignore
        diff = levels[1] - levels[0]
        spread = _spread_db(diff[use] if np.any(use) else diff)
        thr = levels.copy()
        thr[0] = np.maximum(levels[0], levels[1] - spread)
        self._thr = thr

    def _hysteresis(self, positive: bool) -> None:
        if positive:
            self._pos += 1
            self._neg = 0
            if not self._detected and self._pos >= self.cfg.confirm:
                self._detected = True
        else:
            self._neg += 1
            self._pos = 0
            if self._detected and self._neg >= self.cfg.release:
                self._detected = False

    def _best_group(self, stats: np.ndarray, mean_lin: np.ndarray) -> _Group | None:
        excess = stats - self._thr
        best: _Group | None = None
        for row, kind in enumerate(_KINDS):
            hot = (excess[row] > self.cfg.margin_db) & ~self._ignore
            for lo, hi in self._groups(hot):
                g = self._measure(kind, lo, hi, excess[row], mean_lin)
                if best is None or g.p_dbm > best.p_dbm:
                    best = g
            if best is not None:  # any continuous group wins over every bursty group
                return best
        return best

    def _groups(self, hot: np.ndarray) -> list[tuple[int, int]]:
        idx = np.flatnonzero(hot)
        if idx.size == 0:
            return []
        f = self._freqs[idx]
        hole = np.diff(f) - self._bin_hz  # cold span between consecutive hot bins
        cut = (hole >= self.cfg.max_gap_hz - 1e-3) | (np.diff(self._segment[idx]) != 0)
        starts = np.concatenate(([0], np.flatnonzero(cut) + 1))
        ends = np.concatenate((np.flatnonzero(cut), [idx.size - 1]))
        out = []
        for s, e in zip(starts, ends, strict=True):
            lo, hi = int(idx[s]), int(idx[e])
            if self._freqs[hi] - self._freqs[lo] + self._bin_hz >= self.cfg.min_bw_hz - 1e-3:
                out.append((lo, hi))
        return out

    def _measure(self, kind: Kind, lo: int, hi: int, excess: np.ndarray, mean_lin: np.ndarray) -> _Group:
        f = self._freqs[lo : hi + 1]
        w = mean_lin[lo : hi + 1]
        rbw = self._rbw_hz()
        total = float(np.sum(w))
        if total > 0.0:
            f_center = float(np.sum(f * w) / total)
        else:  # linear power underflowed to 0 (absurdly low dB): unweighted centre, tiny power
            f_center = float(np.mean(f))
            total = np.finfo(np.float64).tiny
        return _Group(
            kind=kind,
            lo=lo,
            hi=hi,
            f_center_hz=f_center,
            bw_hz=float(f[-1] - f[0] + self._bin_hz),
            p_dbm=float(10.0 * np.log10(total * self._bin_hz / rbw)),
            excess_db=float(np.nanmax(excess[lo : hi + 1])),
        )

    def _rbw_hz(self) -> float:
        frame = self._last_frame
        if frame is not None and frame.rbw_hz > 0:
            return float(frame.rbw_hz)
        return self._bin_hz

    # --------------------------------------------------------------- display

    def last_stats(self) -> tuple[np.ndarray, np.ndarray] | None:
        """(freqs_hz, last "continuous" statistic in dB) for display, None before the first evaluation."""
        if self._stats is None or self._freqs is None:
            return None
        return self._freqs, self._stats[0].copy()


# ------------------------------------------------------------------ helpers


def _window_stats(frames_db: np.ndarray, finite: bool) -> np.ndarray:
    """(2, N) statistics of a (W, N) window: row 0 "continuous" (median), row 1 "bursty" (p95).

    The median is the *lower* median: on an even window (8 frames at 8 Hz), the plain median
    averages the dB values of the two middle frames, so an emitter present half of the time
    (4 frames out of 8) would sit halfway between noise and signal and pass as "continuous".
    With the lower median, a source present <= 50 % of the time stays at the noise level.

    ``finite=False``: the window holds NaN (missing samples), which are skipped; a bin without
    any sample gets NaN, which never exceeds a threshold.
    """
    stats = np.empty((2, frames_db.shape[1]), dtype=np.float64)
    if finite:  # fast path: nan-aware reductions are much slower
        stats[0] = np.percentile(frames_db, 50.0, axis=0, method="lower")
        stats[1] = np.percentile(frames_db, 95.0, axis=0)
        return stats
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # "All-NaN slice encountered"
        stats[0] = np.nanpercentile(frames_db, 50.0, axis=0, method="lower")
        stats[1] = np.nanpercentile(frames_db, 95.0, axis=0)
    return stats


def _fill_non_finite(levels: np.ndarray, use: np.ndarray) -> np.ndarray:
    """Replace non-finite reference levels by the median of the finite ones of the same row.

    A bin never seen during learning (or a corrupted reference file) then behaves like a typical
    bin instead of blinding the detector (NaN) or disabling the bin (+inf).
    """
    bad = ~np.isfinite(levels)
    if not bad.any():
        return levels
    out = levels.copy()
    for row in range(out.shape[0]):
        ok = ~bad[row] & use if np.any(~bad[row] & use) else ~bad[row]
        if not ok.any():
            raise ValueError("reference has no finite level: cannot arm the detector")
        out[row, bad[row]] = float(np.median(out[row, ok]))
    return out


def _spread_db(diff: np.ndarray) -> float:
    """Typical spread between the "bursty" and "continuous" references of a noise bin.

    The median of the per-bin spread is right as long as noise bins are the majority. On a
    single 2.4 GHz band, Wi-Fi channels are 75 % of the bins and the median measures the Wi-Fi
    excess (15-25 dB), which lowers the "continuous" floor under the Wi-Fi level. So the median
    is capped by a low percentile (still inside the noise bins) scaled to the noise median, and
    the result bounded to [3, 9] dB. The cap never raises the spread above the median, and a
    plain low percentile (p20) underestimates the noise spread enough to fragment weak emitters.
    """
    spread = min(float(np.median(diff)), _SPREAD_PCT_GAIN * float(np.percentile(diff, _SPREAD_PCT)))
    return min(max(spread, _SPREAD_MIN_DB), _SPREAD_MAX_DB)
