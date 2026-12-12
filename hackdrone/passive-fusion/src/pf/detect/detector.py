"""Receiver-independent detector core (SPEC §7.6).

Pure: the only clock is ``frame.t``. Frames go in through :meth:`Detector.push`; a
:class:`Detection` comes out every ``period_s`` (also while learning the reference).
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import os
import tempfile
import warnings
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np

from pf.detect.signature import (
    DJI_VIDEO,
    SKYDROID_BAND_HZ,
    SKYDROID_MODES_HZ,
    SKYDROID_VIDEO,
    VIDEO_SIGNATURES,
    SignatureConfig,
    find_plateaus,
)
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
_MAX_TRACKS = 32  # bound on the emitter tracks kept by the multi-emitter list (bonus B6)
_MAX_STRETCH = 3.0  # slow sweeps: the window may stretch to 3 frames, up to this many windows
_PROGRESS_MAX = 0.99  # baseline_progress cap before the first learning evaluation
_SIG_CFG = SignatureConfig()
# Regrowth shoulders owned by a DJI video plateau (see _video_groups). 2026-12-12 recording: a
# -55 dBm 54 MHz plateau has shoulders 30-40 dB down that reach the noise ~25 MHz from its walls.
_SHOULDER_NEAR_HZ = 3e6  # always owned, whatever their level
_SHOULDER_MAX_HZ = 60e6  # farthest reach (also bounded by the plateau width)
_SHOULDER_DROP_DB = 20.0  # farther bins are owned only this far below the plateau level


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
    # Band lock (bonus B3, see NOTES.md): once a detection has been measured `lock_after`
    # evaluations in a row, p_dbm is integrated over a frozen band (emitter extent widened by
    # `lock_margin_hz` on each side), exposed as `Detector.locked_band_hz`.
    band_lock: bool = True
    lock_after: int = 4
    lock_margin_hz: float = 2e6
    lock_max_bw_hz: float = 40e6  # the locked emitter (core) never widens beyond this (review-final #7)
    min_samples: int = 3  # a bin with fewer samples in the window has no statistic (NaN)
    # Bins with fewer than min_samples samples in the window (outside the focus of a band-locked
    # RSA, swept once in five) take their statistics over this longer window (review-final #6).
    slow_window_s: float = 5.0
    slow_extra_margin_db: float = 3.0  # extra excess required from those bins
    # DJI video-link signature (pf.detect.signature): the flat plateaus of a "continuous" group
    # are reported as their own emitters at their true width, ahead of every other group, and
    # take over a band lock held by another emitter. Their regrowth shoulders (weak bins up to
    # one plateau width from the walls) belong to them and are not other emitters.
    dji_video: bool = True
    # Skydroid H16/R16 video (Hexadrone Tundra 2), same treatment, on the "bursty" statistic
    # (TDD link, ~60 % duty) and only in 2400-2483.5 MHz. A plateau centred within
    # skydroid_wifi_guard_hz of a Wi-Fi channel (2412 + 5k MHz) is left out: Wi-Fi HT20 has the
    # same 17.5 MHz flat shape (limit: a Tundra sitting on a Wi-Fi channel centre is missed).
    skydroid_video: bool = True
    skydroid_wifi_guard_hz: float = 1.0e6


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
    signature: str | None = None  # "dji_video": DJI video-link plateau (pf.detect.signature)


@dataclass(frozen=True, slots=True)
class Emitter:
    """One confirmed emitter of the multi-emitter list (bonus B6, side channel only).

    The contract still carries a single emitter (the :class:`Detection`); this list adds every
    emitter seen, each with its own confirm/release hysteresis.
    """

    f_center_hz: float
    bw_hz: float
    p_dbm: float
    kind: Kind
    excess_db: float
    age_s: float  # time since the emitter was first seen
    n_seen: int  # evaluations in which it was measured
    stale: bool  # inside its release delay: last measurement kept, not seen this evaluation
    primary: bool  # the emitter reported in the contract (Detection)
    signature: str | None = None  # "dji_video": DJI video-link plateau


@dataclass(slots=True)
class _Track:
    group: _Group  # last measurement
    t_first: float
    n_seen: int = 1
    pos: int = 1
    neg: int = 0
    confirmed: bool = False


@dataclass(frozen=True, slots=True)
class _Group:
    kind: Kind
    lo: int  # first bin index (inclusive)
    hi: int  # last bin index (inclusive)
    f_center_hz: float
    bw_hz: float
    p_dbm: float
    excess_db: float
    signature: str | None = None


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
        self._ignore: np.ndarray | None = None  # bool mask of ignored bins (ignore_hz + not listened)
        self._base_ignore: np.ndarray | None = None  # bool mask of ignore_hz only (reference learning)
        self._listen_hz: tuple[tuple[float, float], ...] | None = None  # None: every band is listened
        if reference is not None:
            self._set_grid(np.asarray(reference.freqs_hz, dtype=np.float64), float(reference.bin_hz))
        self._levels: np.ndarray | None = None  # (2, N) running max while learning
        self._thr: np.ndarray | None = None  # (2, N) effective references once armed
        if reference is not None:
            self._arm(np.asarray(reference.levels_db, dtype=np.float64))
        self._warned_grid = False
        self._outside_cache: tuple[tuple, np.ndarray] | None = None

        self._window: deque[tuple[float, np.ndarray]] = deque()
        self._slow: deque[tuple[float, np.ndarray]] = deque()  # last slow_window_s of frames
        self._t_start: float | None = None  # first frame time (start of learning)
        self._next_eval: float | None = None
        self._last_t: float | None = None  # time of the previous frame (clock steps back)
        self._n_baseline_evals = 0
        self.window_span_s = 0.0  # time span of the window at the last evaluation
        self._last_frame: SpectrumFrame | None = None

        self._detected = False
        self._pos = 0
        self._neg = 0
        self._stats: np.ndarray | None = None  # (2, N) last statistics in dB

        # Band lock (B3): emitter extent (bin indices, inclusive) and the frozen band around it.
        self._core: tuple[int, int] | None = None
        self._lock: tuple[int, int] | None = None
        self._lock_kind: Kind | None = None
        self._lock_sig: str | None = None
        self._n_measured = 0  # consecutive evaluations with detected=True and a measured group
        self._lock_miss = 0  # consecutive evaluations without excess inside the frozen band

        # Multi-emitter list (B6).
        self._tracks: list[_Track] = []
        self._primary_track: _Track | None = None
        self.last_emitters: tuple[Emitter, ...] = ()

    def relearn(self) -> None:
        """Drop the reference and learn a new one from the next frame (``baseline_s`` again).

        Everything but the config and the listening selection starts over, the working grid
        included: the new reference is learned on the grid of the frames actually received
        (a loaded reference may have been on another grid).
        """
        listen = self._listen_hz
        self.__init__(self.cfg)  # type: ignore[misc]  # one place for the whole state
        self._listen_hz = listen  # applied by _set_grid on the first frame

    @property
    def locked_band_hz(self) -> tuple[float, float] | None:
        """Frozen band (Hz, bin edges) while the band lock holds, else None."""
        if self._lock is None or self._freqs is None:
            return None
        lo, hi = self._lock
        half = self._bin_hz / 2
        return (float(self._freqs[lo] - half), float(self._freqs[hi] + half))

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
        self._base_ignore = ignore
        self._ignore = ignore | self._unlistened(freqs)

    def _unlistened(self, freqs: np.ndarray) -> np.ndarray:
        """Bins outside the listening bands (`set_listen`); all False when every band is listened."""
        if self._listen_hz is None:
            return np.zeros(freqs.shape, dtype=bool)
        inside = np.zeros(freqs.shape, dtype=bool)
        for lo, hi in self._listen_hz:
            inside |= (freqs >= lo) & (freqs <= hi)
        return ~inside

    @property
    def listen_hz(self) -> tuple[tuple[float, float], ...] | None:
        """Listening bands (Hz), None when every band of the grid is listened."""
        return self._listen_hz

    def set_listen(self, bands_hz: tuple[tuple[float, float], ...] | None) -> None:
        """Detect only inside `bands_hz` (None: everywhere); bins outside behave like `ignore_hz`.

        The reference keeps being learned (and kept) on every band, so a band can be listened
        to again later without a new reference. The detection state starts over (hysteresis,
        band lock, emitter list): an emitter in a band no longer listened to is dropped at once.
        """
        bands: tuple[tuple[float, float], ...] | None = None
        if bands_hz is not None:
            cleaned: list[tuple[float, float]] = []
            for lo, hi in bands_hz:
                lo_f, hi_f = float(lo), float(hi)
                if not (math.isfinite(lo_f) and math.isfinite(hi_f)) or hi_f <= lo_f:
                    raise ValueError(f"bande d'écoute invalide : {(lo, hi)!r}")
                cleaned.append((lo_f, hi_f))
            bands = tuple(sorted(cleaned)) if cleaned else None
        if bands == self._listen_hz:
            return
        self._listen_hz = bands
        if self._freqs is not None:
            self._ignore = self._base_ignore | self._unlistened(self._freqs)
        self._detected = False
        self._pos = self._neg = 0
        self._unlock()
        self._n_measured = 0
        self._tracks = []
        self._primary_track = None
        self.last_emitters = ()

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
        out = np.interp(self._freqs, freqs, power, left=np.nan, right=np.nan)
        out[self._outside_mask(freqs, float(frame.bin_hz))] = np.nan
        return out

    def _outside_mask(self, freqs: np.ndarray, bin_hz: float) -> np.ndarray:
        """Working-grid bins that the frame grid does not cover (review-final #2).

        A bin farther than 1.5 frame bins from every frame bin is outside the frame's bands, or
        in a hole between two of them: interpolating there would copy (or smear across the hole)
        the power of the nearest band edge, e.g. a reference on 2 bands with ``--bands`` on one
        made a permanent 80 MHz phantom at 2.4 GHz. Such bins are missing samples (NaN).
        Cached on the frame grid (a source keeps its grid, SPEC §7.3).
        """
        key = (freqs.size, float(freqs[0]), float(freqs[-1]), bin_hz)
        cached = self._outside_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        ref = self._freqs
        j = np.clip(np.searchsorted(freqs, ref), 1, max(1, freqs.size - 1))
        lo = freqs[np.maximum(j - 1, 0)]
        hi = freqs[np.minimum(j, freqs.size - 1)]
        dist = np.minimum(np.abs(ref - lo), np.abs(ref - hi))
        mask = dist > _JUMP_FACTOR * max(bin_hz, self._bin_hz)
        self._outside_cache = (key, mask)
        return mask

    # ------------------------------------------------------------------ push

    def push(self, frame: SpectrumFrame) -> Detection | None:
        t = float(frame.t)
        power = self._on_grid(frame)
        self._last_frame = frame
        if self._t_start is None:
            self._t_start = t
        elif self._last_t is not None and t < self._last_t - _EPS_T:
            # Frame clock stepped back (NTP on time.time(), review-final #14): the window holds
            # "future" frames that would never age out and the next evaluation is far ahead.
            # Start the window again, evaluate as soon as possible, keep the learning progress.
            self._window.clear()
            self._slow.clear()
            self._next_eval = None
            self._t_start += t - self._last_t
        self._last_t = t

        win = self._window
        # Slow sweeps (review-final #5): the window keeps at least 3 frames (the minimum of an
        # evaluation) as long as they span less than _MAX_STRETCH windows; otherwise a source
        # under 3 sweeps per window would never be evaluated (stuck learning, or silent "RAS").
        w = self.cfg.window_s
        while (
            win
            and t - win[0][0] >= w - _EPS_T
            and (len(win) >= 3 or t - win[0][0] >= _MAX_STRETCH * w - _EPS_T)
        ):
            win.popleft()
        win.append((t, power))
        slow = self._slow
        while slow and t - slow[0][0] >= self.cfg.slow_window_s - _EPS_T:
            slow.popleft()
        slow.append((t, power))

        if self.state == "baseline":
            elapsed = t - self._t_start
            progress = elapsed / self.cfg.baseline_s if self.cfg.baseline_s > 0 else 1.0
            # Never 100 % before the first learning evaluation (#5: sweeps too slow to evaluate).
            top = 1.0 if self._n_baseline_evals > 0 else _PROGRESS_MAX
            self.baseline_progress = min(top, max(0.0, progress))

        if self._next_eval is not None and t < self._next_eval - _EPS_T:
            return None
        if len(win) < 3:
            return None
        self._next_eval = t + self.cfg.period_s
        self.window_span_s = t - win[0][0]  # > window_s: stretched to 3 frames (slow sweeps)
        return self._evaluate(t)

    # ------------------------------------------------------------ evaluation

    def _evaluate(self, t: float) -> Detection:
        frames_db = np.stack([p for _, p in self._window])  # (W, N), NaN = missing sample
        finite = not np.isnan(frames_db).any()
        stats = _window_stats(frames_db, finite, self.cfg.min_samples)
        slow = None
        if not finite and len(self._slow) > len(self._window):
            # Under-sampled bins (review-final #6): at 2-5 full sweeps/s, a band-locked RSA
            # sweeps the bins outside its focus only 1-2 times per window; the longer window
            # still gives them a statistic (min_samples applies there too) instead of NaN.
            n_short = np.sum(~np.isnan(frames_db), axis=0)
            cols = np.flatnonzero(n_short < max(1, self.cfg.min_samples))
            if cols.size:
                # Only the last min_samples samples of each bin: the p95 of more samples than a
                # learning window holds would sit above the reference (Wi-Fi false alarms).
                k = max(1, self.cfg.min_samples)
                rev = np.stack([p[cols] for _, p in reversed(self._slow)])
                fin = ~np.isnan(rev)
                slow_db = np.where(fin & (np.cumsum(fin, axis=0) <= k), rev, np.nan)
                stats[:, cols] = _window_stats(slow_db, False, k)
                slow = (cols, slow_db)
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
        if slow is not None:  # same samples as their statistic
            cols, slow_db = slow
            slin = 10.0 ** (slow_db / 10.0)
            mean_lin[cols] = np.nansum(slin, axis=0) / np.maximum(np.sum(~np.isnan(slin), axis=0), 1)
        excess = stats - self._thr
        if slow is not None:
            # 3 samples spread over several windows are noisier than the learning windows: these
            # bins need slow_extra_margin_db more (no Wi-Fi false alarm at 12-24 segments/s).
            excess[:, slow[0]] -= self.cfg.slow_extra_margin_db
        groups = self._all_groups(excess, mean_lin)
        group = _best(groups)
        self._hysteresis(group is not None)
        if self.cfg.band_lock:
            group = self._band_lock(groups, group, excess, mean_lin)
        self._update_tracks(t, groups, group if self._detected else None)
        if self._detected and group is not None:
            return Detection(
                t,
                True,
                group.f_center_hz,
                group.bw_hz,
                group.p_dbm,
                group.kind,
                group.excess_db,
                group.signature,
            )
        return Detection(t, self._detected, None, None, None, None, None)

    # ------------------------------------------------------- multi-emitter (B6)

    def _update_tracks(self, t: float, groups: list[_Group], reported: _Group | None) -> None:
        """Associate this evaluation's emitters with the tracks, then refresh `last_emitters`.

        Candidates: every group, "continuous" first; a "bursty" group overlapping an already
        kept candidate is the same emitter seen by the other statistic and is dropped. Each
        candidate (strongest first) takes the overlapping track (else the nearest one whose
        centre is within half a width plus `max_gap_hz`). A track is listed after `confirm`
        evaluations in a row, kept `release` evaluations without being seen (stale), then dropped.
        The reported group (contract) marks its track as primary and gives it its measurement,
        so that the list and the contract agree (band lock included).
        """
        cands: list[_Group] = []
        for kind in _KINDS:
            for g in sorted((g for g in groups if g.kind == kind), key=lambda g: -g.p_dbm):
                if not any(_overlap(g, c) for c in cands):
                    cands.append(g)
        cands.sort(key=lambda g: -g.p_dbm)

        free = list(self._tracks)
        seen: list[_Track] = []
        for g in cands:
            tr = self._match(g, free)
            if tr is None:
                if len(self._tracks) >= _MAX_TRACKS:
                    continue
                tr = _Track(group=g, t_first=t)
                self._tracks.append(tr)
            else:
                free.remove(tr)
                tr.group = g
                tr.n_seen += 1
                tr.pos += 1
                tr.neg = 0
            tr.confirmed |= tr.pos >= self.cfg.confirm
            seen.append(tr)
        for tr in free:
            tr.pos = 0
            tr.neg += 1
        self._tracks = [
            tr for tr in self._tracks if tr in seen or (tr.confirmed and tr.neg < max(1, self.cfg.release))
        ]

        primary: _Track | None = None
        if reported is not None:
            over = [tr for tr in self._tracks if tr.neg == 0 and _overlap(tr.group, reported)]
            if over:
                primary = max(over, key=lambda tr: tr.group.p_dbm)
                primary.group = reported
        else:
            # Nothing reported (release delay of the contract): the last primary emitter stays
            # the primary one while it is stale, instead of showing up among the "other
            # emitters" of a lone drone that just switched off (review-final #13).
            last = self._primary_track
            if last is not None and last.neg > 0 and any(tr is last for tr in self._tracks):
                primary = last
        self._primary_track = primary
        out = []
        for tr in self._tracks:
            if not tr.confirmed and tr is not primary:
                continue
            g = tr.group
            out.append(
                Emitter(
                    f_center_hz=g.f_center_hz,
                    bw_hz=g.bw_hz,
                    p_dbm=g.p_dbm,
                    kind=g.kind,
                    excess_db=g.excess_db,
                    age_s=t - tr.t_first,
                    n_seen=tr.n_seen,
                    stale=tr.neg > 0,
                    primary=tr is primary,
                    signature=g.signature,
                )
            )
        out.sort(key=lambda e: (not e.primary, -e.p_dbm))
        self.last_emitters = tuple(out)

    def _match(self, g: _Group, tracks: list[_Track]) -> _Track | None:
        best, best_d = None, float("inf")
        for tr in tracks:
            d = abs(tr.group.f_center_hz - g.f_center_hz)
            near = d <= max(tr.group.bw_hz, g.bw_hz) / 2 + self.cfg.max_gap_hz
            if (_overlap(tr.group, g) or near) and d < best_d:
                best, best_d = tr, d
        return best

    # ------------------------------------------------------------- band lock

    def _band_lock(
        self, groups: list[_Group], best: _Group | None, excess: np.ndarray, mean_lin: np.ndarray
    ) -> _Group | None:
        """Update the band lock after the hysteresis; returns the group to report.

        Detection itself (hysteresis on "any group") is unchanged: the lock only changes what is
        measured. Locked, the reported group is measured over the frozen band, as long as a group
        overlaps it; the lock is dropped when the detection is released, or after `release`
        evaluations in a row without any group overlapping the frozen band.
        """
        if not self._detected:
            self._unlock()
            self._n_measured = 0
            return best
        if (
            self._lock is not None
            and best is not None
            and best.signature in VIDEO_SIGNATURES
            and self._lock_sig not in VIDEO_SIGNATURES
            and not (best.lo <= self._core[1] and best.hi >= self._core[0])
        ):
            # A DJI video plateau outranks the emitter the band was locked on (often a bursty
            # 2.4 GHz link locked first): drop that lock and count towards one on the video.
            self._unlock()
            self._n_measured = 0
        if self._lock is None:
            self._n_measured = self._n_measured + 1 if best is not None else 0
            if best is not None and self._n_measured >= max(1, self.cfg.lock_after):
                self._set_lock(best.lo, best.hi, best.kind, best.signature)
            return best
        lo, hi = self._lock
        over = [g for g in groups if g.lo <= hi and g.hi >= lo]
        if not over:
            self._lock_miss += 1
            if self._lock_miss >= max(1, self.cfg.release):
                self._unlock()
                self._n_measured = 0
            return best  # measured elsewhere (or nothing) while the frozen band is empty
        self._lock_miss = 0
        c_lo, c_hi = self._core
        on_core = [g for g in over if g.lo <= c_hi and g.hi >= c_lo]
        ref = _best(on_core) or _best(over)
        assert ref is not None
        n_lo, n_hi = min(c_lo, ref.lo), max(c_hi, ref.hi)
        if (
            ref in on_core
            and (ref.kind == self._lock_kind or ref.kind == "continuous")
            and (ref.signature in VIDEO_SIGNATURES or self._lock_sig not in VIDEO_SIGNATURES)
            and self._freqs[n_hi] - self._freqs[n_lo] + self._bin_hz <= self.cfg.lock_max_bw_hz + 1e-3
        ):
            # The band only widens: a group partly hidden in the noise at lock time (far
            # emitter) must not keep the band narrower than the emitter once it gets closer.
            # A "continuous" group outranks a "bursty" lock (often a partial view of the same
            # emitter while its statistics settle), never the reverse (Wi-Fi next door).
            # Only a group overlapping the emitter itself (the core, not just the margin)
            # widens it, and never beyond lock_max_bw_hz (review-final #7).
            self._set_lock(n_lo, n_hi, ref.kind, ref.signature or self._lock_sig)
            lo, hi = self._lock
        # Bins of other emitters that only touch the margin are not the locked emitter's power.
        others = np.zeros(self._freqs.shape, dtype=bool)
        for g in over:
            if g not in on_core:
                others[g.lo : g.hi + 1] = True
        row = _KINDS.index(ref.kind)
        m = self._measure(ref.kind, lo, hi, excess[row], mean_lin, exclude=others)
        c_lo, c_hi = self._core
        bw = float(self._freqs[c_hi] - self._freqs[c_lo] + self._bin_hz)
        # A video lock keeps its signature while a group overlaps its core: the plateau test can
        # miss one evaluation (sweep caught mid-change) without the label flickering.
        sig = ref.signature or (self._lock_sig if ref in on_core else None)
        return _Group(ref.kind, lo, hi, m.f_center_hz, bw, m.p_dbm, ref.excess_db, sig)

    def _set_lock(self, lo: int, hi: int, kind: Kind, signature: str | None = None) -> None:
        """Lock on bins [lo, hi] widened by `lock_margin_hz`, never across a jump between bands
        nor into an ignored band (``ignore_hz``, review-final #7)."""
        f, seg = self._freqs, self._segment
        margin = max(0.0, self.cfg.lock_margin_hz)
        ok = (seg == seg[lo]) & ~self._ignore
        a, b = lo, hi
        while a > 0 and ok[a - 1] and f[a - 1] >= f[lo] - margin - 1e-3:
            a -= 1
        while b < f.size - 1 and ok[b + 1] and f[b + 1] <= f[hi] + margin + 1e-3:
            b += 1
        self._core = (lo, hi)
        self._lock = (int(a), int(b))
        self._lock_kind = kind
        self._lock_sig = signature
        self._lock_miss = 0

    def _unlock(self) -> None:
        self._core = self._lock = None
        self._lock_kind = None
        self._lock_sig = None
        self._lock_miss = 0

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
        # Saved finite (review-final #10): the bins never seen while learning get the value
        # they are armed with (median of their row), not NaN in the file and on the display.
        self._levels = _fill_non_finite(np.asarray(self._levels, dtype=np.float64), ~self._base_ignore)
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
        levels = _fill_non_finite(np.asarray(levels, dtype=np.float64), ~self._base_ignore)
        use = ~self._base_ignore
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

    def _all_groups(self, excess: np.ndarray, mean_lin: np.ndarray) -> list[_Group]:
        """Every group of both kinds ("continuous" first), measured over its own extent.

        With ``dji_video``, the DJI video plateaus of the "continuous" groups come first, each a
        group of its own (plateau extent, signature set); the plateau and its regrowth shoulders
        are then removed from the hot bins of both statistics before the ordinary grouping, so
        that neither the shoulders nor the bursty view of the video show up as other emitters.
        """
        hots = [(excess[row] > self.cfg.margin_db) & ~self._ignore for row in range(len(_KINDS))]
        out: list[_Group] = []
        video: list[tuple[_Group, np.ndarray]] = []
        if self.cfg.dji_video:
            video = self._video_groups(hots[0], excess[0], mean_lin)
        if self.cfg.skydroid_video:
            taken0 = np.zeros(hots[1].shape, dtype=bool)
            for _, zone in video:
                taken0 |= zone
            video += self._skydroid_groups(hots[1] & ~taken0, excess[1], mean_lin)
        if True:
            if video:
                out.extend(g for g, _ in video)
                taken = np.zeros(hots[0].shape, dtype=bool)
                for _, zone in video:
                    taken |= zone
                hots = [h & ~taken for h in hots]
        for row, kind in enumerate(_KINDS):
            out.extend(
                self._measure(kind, lo, hi, excess[row], mean_lin) for lo, hi in self._groups(hots[row])
            )
        return out

    def _video_groups(
        self, hot: np.ndarray, excess: np.ndarray, mean_lin: np.ndarray
    ) -> list[tuple[_Group, np.ndarray]]:
        """DJI video plateaus of the "continuous" groups (pf.detect.signature), each with the
        mask of the bins it owns, inside its band: the plateau, its first _SHOULDER_NEAR_HZ on each
        side, and up to one plateau width (_SHOULDER_MAX_HZ at most) farther the bins at least
        _SHOULDER_DROP_DB below the plateau (regrowth). A strong neighbour stays an emitter."""
        out: list[tuple[_Group, np.ndarray]] = []
        f, seg = self._freqs, self._segment
        for lo, hi in self._groups(hot):
            for p in find_plateaus(self._stats[0], self._thr[0], seg, lo, hi, self._bin_hz, _SIG_CFG):
                if p.signature != DJI_VIDEO:
                    continue
                g = self._measure("continuous", p.lo, p.hi, excess, mean_lin)
                band = seg == seg[p.lo]
                near = (
                    band
                    & (f >= f[p.lo] - _SHOULDER_NEAR_HZ - 1e-3)
                    & (f <= f[p.hi] + _SHOULDER_NEAR_HZ + 1e-3)
                )
                pad = min(max(p.width_hz, _SHOULDER_NEAR_HZ), _SHOULDER_MAX_HZ)
                far = band & (f >= f[p.lo] - pad - 1e-3) & (f <= f[p.hi] + pad + 1e-3)
                with np.errstate(invalid="ignore"):
                    weak = ~(self._stats[0] >= p.level_db - _SHOULDER_DROP_DB)  # NaN: no sample, owned
                zone = near | (far & weak)
                out.append(
                    (
                        _Group(g.kind, g.lo, g.hi, g.f_center_hz, g.bw_hz, g.p_dbm, g.excess_db, DJI_VIDEO),
                        zone,
                    )
                )
        return out

    def _skydroid_groups(
        self, hot: np.ndarray, excess: np.ndarray, mean_lin: np.ndarray
    ) -> list[tuple[_Group, np.ndarray]]:
        """Skydroid H16/R16 video plateaus (Tundra 2) of the "bursty" groups in 2400-2483.5 MHz,
        each with the bins it owns (plateau + _SHOULDER_NEAR_HZ each side)."""
        out: list[tuple[_Group, np.ndarray]] = []
        f, seg = self._freqs, self._segment
        b_lo, b_hi = SKYDROID_BAND_HZ
        guard = self.cfg.skydroid_wifi_guard_hz
        for lo, hi in self._groups(hot & (f >= b_lo) & (f < b_hi)):
            for p in find_plateaus(
                self._stats[1], self._thr[1], seg, lo, hi, self._bin_hz, _SIG_CFG,
                modes=SKYDROID_MODES_HZ, label=SKYDROID_VIDEO,
            ):
                if p.signature != SKYDROID_VIDEO:
                    continue
                fc = (f[p.lo] + f[p.hi]) / 2
                k = round((fc - 2.412e9) / 5e6)
                if guard > 0 and 0 <= k <= 12 and abs(fc - (2.412e9 + 5e6 * k)) <= guard:
                    continue  # Wi-Fi channel centre: same shape as HT20 Wi-Fi
                g = self._measure("bursty", p.lo, p.hi, excess, mean_lin)
                zone = (
                    (seg == seg[p.lo])
                    & (f >= f[p.lo] - _SHOULDER_NEAR_HZ - 1e-3)
                    & (f <= f[p.hi] + _SHOULDER_NEAR_HZ + 1e-3)
                )
                out.append(
                    (_Group(g.kind, g.lo, g.hi, g.f_center_hz, g.bw_hz, g.p_dbm, g.excess_db, SKYDROID_VIDEO), zone)
                )
        return out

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

    def _measure(
        self,
        kind: Kind,
        lo: int,
        hi: int,
        excess: np.ndarray,
        mean_lin: np.ndarray,
        exclude: np.ndarray | None = None,
    ) -> _Group:
        """Barycentre and integrated power of bins [lo, hi]; ignored bins (``ignore_hz``) and
        ``exclude`` bins count for nothing (review-final #7)."""
        f = self._freqs[lo : hi + 1]
        drop = self._ignore[lo : hi + 1]
        if exclude is not None:
            drop = drop | exclude[lo : hi + 1]
        w = np.where(drop, 0.0, mean_lin[lo : hi + 1])
        ex = excess[lo : hi + 1][~drop]
        ex = ex[np.isfinite(ex)]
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
            excess_db=float(np.max(ex)) if ex.size else float("nan"),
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


def _overlap(a: _Group, b: _Group) -> bool:
    return a.lo <= b.hi and b.lo <= a.hi


def _best(groups: list[_Group]) -> _Group | None:
    """§7.6 step 6: the strongest "continuous" group, else the strongest "bursty" one.

    A DJI video plateau (signature) comes first: it is the drone's own downlink.
    """
    video = [g for g in groups if g.signature in VIDEO_SIGNATURES]
    if video:
        return max(video, key=lambda g: g.p_dbm)
    for kind in _KINDS:
        cands = [g for g in groups if g.kind == kind]
        if cands:
            return max(cands, key=lambda g: g.p_dbm)
    return None


def _window_stats(frames_db: np.ndarray, finite: bool, min_samples: int = 3) -> np.ndarray:
    """(2, N) statistics of a (W, N) window: row 0 "continuous" (median), row 1 "bursty" (p95).

    The median is the *lower* median: on an even window (8 frames at 8 Hz), the plain median
    averages the dB values of the two middle frames, so an emitter present half of the time
    (4 frames out of 8) would sit halfway between noise and signal and pass as "continuous".
    With the lower median, a source present <= 50 % of the time stays at the noise level.

    ``finite=False``: the window holds NaN (missing samples), which are skipped; a bin with fewer
    than ``min_samples`` samples (none at all, or bins outside the focus of a band-locked RSA
    that are only swept once in five sweeps, see NOTES.md B3) gets NaN, which never exceeds a
    threshold, instead of a median/p95 of one or two samples.
    """
    stats = np.empty((2, frames_db.shape[1]), dtype=np.float64)
    if finite:  # fast path: nan-aware reductions are much slower
        stats[0] = np.percentile(frames_db, 50.0, axis=0, method="lower")
        stats[1] = np.percentile(frames_db, 95.0, axis=0)
        return stats
    # Vectorised nanpercentile (np.nanpercentile loops over the columns in Python: ~50 ms per
    # call on 1200 bins, the normal path while an RSA is band-locked). NaN sort last.
    srt = np.sort(frames_db, axis=0)
    n = np.sum(~np.isnan(frames_db), axis=0)
    last = np.maximum(n - 1, 0)
    lower = np.floor(0.5 * last).astype(np.intp)  # method="lower"
    stats[0] = np.take_along_axis(srt, lower[None, :], axis=0)[0]
    pos = 0.95 * last  # method="linear"
    i0 = np.floor(pos).astype(np.intp)
    i1 = np.minimum(i0 + 1, last)
    a = np.take_along_axis(srt, i0[None, :], axis=0)[0]
    b = np.take_along_axis(srt, i1[None, :], axis=0)[0]
    stats[1] = a + (b - a) * (pos - i0)
    stats[:, n < max(1, min_samples)] = np.nan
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
