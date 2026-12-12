"""RSA306B spectrum backend (SPEC §7.8, §7.8.1).

Split in two so that everything but the thin hardware layer is testable without the
device or the proprietary library:

- `RsaDevice`: the minimal device protocol (connect / configure / acquire / close);
- `FakeRsaDevice`: deterministic mock (noise + band-limited emitters);
- `TekRsaDevice`: the real device through `rsa_api` (tekrsa-api-wrap), imported lazily;
- `RsaSource`: the `SpectrumSource` that sweeps a fixed segment plan and builds frames.

Optional device attributes read by `RsaSource` after `configure()` (not part of the
§7.8 signatures, they default to the requested values when absent):
`actual_rbw_hz` (frame `rbw_hz`), `actual_step_hz` (spacing of trace points) and
`actual_trace_points` (number of points per trace).

Band lock (bonus B3): `RsaSource.set_focus(band)` restricts `frames()` to the segments that
overlap `band`, with one full sweep every `FULL_SWEEP_EVERY` sweeps. Bins of the segments
not swept in a partial frame are NaN (missing samples for the detector, SPEC §7.5 unchanged).
"""

from __future__ import annotations

import contextlib
import logging
import math
import os
import time
from collections.abc import Callable, Collection, Iterator, Sequence
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from pf.config import BANDS_HZ
from pf.spectrum.base import SpectrumFrame

DEFAULT_LIB_DIR = Path("/home/nathan/hackdrone/vendor/tekrsa")
REQUIRED_LIBS = ("libRSA_API.so", "libcyusb_shared.so")
RUNBOOK_HINT = "voir INSTALL-passive-fusion.md (étape 1) et docs/RUNBOOK.md §10.2"
WAIT_POLL_MS = 50
WAIT_TOTAL_S = 2.0
log = logging.getLogger(__name__)
# acqDataStatus bits (§7.8.1): 1 = ADC overrange, 2 = reference unlocked, 32 = data lost.
STATUS_OVERRANGE, STATUS_REF_UNLOCKED, STATUS_DATA_LOST = 1, 2, 32
LIN_FLOOR_MW = 1e-30  # floor for empty/invalid bins before log10 (-300 dBm)
FULL_SWEEP_EVERY = 5  # with a focus: one full sweep every 5 sweeps (B3)
RSA_MIN_HZ, RSA_MAX_HZ = 9e3, 6.2e9  # RSA306B tuning range (also its maximum centre frequency)


class RsaError(RuntimeError):
    """Any failure of the RSA backend, with a message meant for the operator."""


class RsaFatalError(RsaError):
    """Permanent installation problem (missing .so, missing `rsa_api`, library that does not
    load): retrying cannot help, pf-detect stops at once (review-final #4)."""


class RsaDevice(Protocol):
    def connect(self) -> dict: ...

    def configure(self, *, span_hz: float, rbw_hz: float, trace_points: int, ref_level_dbm: float) -> None: ...

    def acquire(self, center_hz: float) -> tuple[np.ndarray, bool]: ...

    def close(self) -> None: ...


def default_lib_dir() -> Path:
    env = os.environ.get("PF_RSA_LIB_DIR")
    return Path(env) if env else DEFAULT_LIB_DIR


# --------------------------------------------------------------------------- fake


class FakeRsaDevice:
    """Deterministic mock: noise floor plus flat emitters `(f_center_hz, bw_hz, p_dbm total)`.

    Each trace point is the power seen in one RBW around its frequency (like the real
    trace): an emitter of total power P and width B contributes `P * rbw / B` times the
    fraction of the point's `[f - step/2, f + step/2)` cell it covers. Summing points
    `x step / rbw` therefore gives back P exactly.

    `fail_after=n`: acquisitions after the n-th successful one all fail.
    `fail_at`: 0-based indices of acquire calls that fail (isolated errors).
    `overrange_centers`: segment centres (Hz) for which `overrange=True` is reported.
    `step_hz`: spacing of trace points (default `span / (trace_points - 1)`), to mimic an
    `actualFreqStepSize` that does not divide the span.
    """

    def __init__(
        self,
        emitters: Sequence[tuple[float, float, float]] = (),
        *,
        noise_dbm: float = -105.0,
        seed: int = 0,
        fail_after: int | None = None,
        fail_at: Collection[int] = (),
        overrange_centers: Collection[float] = (),
        noise_jitter_db: float = 0.5,
        step_hz: float | None = None,
    ) -> None:
        self.emitters = tuple(emitters)
        self.noise_dbm = noise_dbm
        self.fail_after = fail_after
        self.fail_at = frozenset(fail_at)
        self.overrange_centers = tuple(overrange_centers)
        self.noise_jitter_db = noise_jitter_db
        self.step_hz = step_hz
        for fc, bw, _p in self.emitters:
            if not bw > 0:
                raise ValueError(f"FakeRsaDevice : largeur d'émetteur invalide ({bw} Hz à {fc / 1e6:.1f} MHz)")
        self._rng = np.random.default_rng(seed)
        self._connected = False
        self._settings: dict[str, float] | None = None
        self.calls = 0  # acquire() calls, failed ones included
        self.successes = 0
        self.actual_rbw_hz: float | None = None
        self.actual_step_hz: float | None = None
        self.actual_trace_points: int | None = None

    def connect(self) -> dict:
        self._connected = True
        return {"model": "RSA306B (simulé)", "serial": "FAKE0001", "api_version": "fake"}

    def configure(self, *, span_hz: float, rbw_hz: float, trace_points: int, ref_level_dbm: float) -> None:
        if not self._connected:
            raise RsaError("FakeRsaDevice : configure() avant connect()")
        if trace_points < 2:
            raise RsaError("trace_points doit être >= 2")
        self._settings = {"span": span_hz, "rbw": rbw_hz, "n": trace_points, "ref": ref_level_dbm}
        self.actual_rbw_hz = rbw_hz
        self.actual_step_hz = self.step_hz or span_hz / (trace_points - 1)
        self.actual_trace_points = trace_points

    def acquire(self, center_hz: float) -> tuple[np.ndarray, bool]:
        if self._settings is None:
            raise RsaError("FakeRsaDevice : acquire() avant configure()")
        idx = self.calls
        self.calls += 1
        if idx in self.fail_at or (self.fail_after is not None and self.successes >= self.fail_after):
            raise RsaError(f"FakeRsaDevice : échec simulé de l'acquisition n°{idx}")
        span, rbw, n = self._settings["span"], self._settings["rbw"], int(self._settings["n"])
        step = float(self.actual_step_hz or span / (n - 1))
        f = center_hz - span / 2 + np.arange(n) * step
        jitter = self._rng.normal(0.0, self.noise_jitter_db, n) if self.noise_jitter_db > 0 else 0.0
        lin = 10.0 ** ((self.noise_dbm + jitter) / 10.0) * np.ones(n)  # array even without jitter
        lo_cell, hi_cell = f - step / 2, f + step / 2
        for fc, bw, p_dbm in self.emitters:
            lo, hi = fc - bw / 2, fc + bw / 2
            overlap = np.clip(np.minimum(hi_cell, hi) - np.maximum(lo_cell, lo), 0.0, None) / step
            lin = lin + 10.0 ** (p_dbm / 10.0) * rbw / bw * overlap
        overrange = any(abs(center_hz - c) < 1.0 for c in self.overrange_centers)
        self.successes += 1
        return (10.0 * np.log10(lin)).astype(np.float64), overrange

    def close(self) -> None:
        self._connected = False


# --------------------------------------------------------------------------- real


class TekRsaDevice:
    """Real RSA306B through `rsa_api` (tekrsa-api-wrap 2.0.1, Tektronix API 1.0.0014).

    Never touched by the tests beyond the constructor. If a wrapper call turns out
    wrong on the real device, fix it here only (runbook §10.2).
    """

    def __init__(self, lib_dir: Path | None = None) -> None:
        self.lib_dir = Path(lib_dir) if lib_dir is not None else default_lib_dir()
        check_libs(self.lib_dir)
        self._rsa: Any = None
        self._trace_points = 0
        self.actual_rbw_hz: float | None = None
        self.actual_step_hz: float | None = None
        self.actual_trace_points: int | None = None
        # Traces acquired with the frequency reference unlocked / with data lost (reported
        # once each in the log; the trace is still used).
        self.ref_unlocked_count = 0
        self.data_lost_count = 0

    def connect(self) -> dict:
        check_libs(self.lib_dir)
        try:
            import rsa_api  # lazy: optional extra + proprietary library
        except ImportError as e:
            raise RsaFatalError(
                "module Python rsa_api absent : lancer `uv sync --extra rsa` (paquet tekrsa-api-wrap) ; "
                + RUNBOOK_HINT
            ) from e
        try:
            rsa = rsa_api.RSA(so_dir=str(self.lib_dir) + "/")
        except Exception as e:  # OSError, symbol errors, wrapper bugs: all permanent
            raise RsaFatalError(
                f"chargement de la bibliothèque Tektronix impossible ({e!r}) ; vérifier "
                f"`ldd {self.lib_dir / 'libRSA_API.so'} | grep 'not found'` ; {RUNBOOK_HINT}"
            ) from e
        try:
            rsa.DEVICE_SearchAndConnect()
        except Exception as e:
            raise RsaError(
                f"aucun RSA306B connecté ou connexion refusée ({e}) ; vérifier `lsusb -d 0699:`, "
                f"port USB 3, règle udev Tektronix.rules, /etc/cyusb.conf ; {RUNBOOK_HINT}"
            ) from e
        self._rsa = rsa
        info: dict[str, Any] = {}
        try:
            with _wrap("CONFIG_Preset"):
                rsa.CONFIG_Preset()
        except BaseException:
            self.close()  # release the USB session, or the next connect attempt fails
            raise
        try:
            raw = rsa.DEVICE_GetInfo()
            info = {
                "model": raw.get("nomenclature", "?"),
                "serial": raw.get("serialNum", "?"),
                "api_version": raw.get("apiVersion", "?"),
                "fw_version": raw.get("fwVersion", "?"),
            }
        except Exception as e:  # noqa: BLE001 - informational only
            info = {"model": "RSA (infos indisponibles)", "error": str(e)}
        return info

    def configure(self, *, span_hz: float, rbw_hz: float, trace_points: int, ref_level_dbm: float) -> None:
        rsa = self._require()
        with _wrap("configure"):
            rsa.CONFIG_SetReferenceLevel(ref_level_dbm)
            rsa.SPECTRUM_SetEnable(True)
            rsa.SPECTRUM_SetSettings(span_hz, rbw_hz, False, rbw_hz, trace_points, "Kaiser", "dBm")
            rsa.SPECTRUM_SetTraceType("Trace1", True, "AverageVRMS")
            settings = rsa.SPECTRUM_GetSettings()
        # The device may adjust the trace length: use the effective one (§7.8.1).
        self._trace_points = int(settings.get("traceLength") or trace_points)
        if self._trace_points < 2:
            raise RsaError(f"traceLength effectif invalide : {self._trace_points}")
        self.actual_trace_points = self._trace_points
        self.actual_step_hz = float(settings.get("actualFreqStepSize") or span_hz / (self._trace_points - 1))
        self.actual_rbw_hz = float(settings.get("actualRBW") or rbw_hz)

    def acquire(self, center_hz: float) -> tuple[np.ndarray, bool]:
        rsa = self._require()
        with _wrap("acquire"):
            rsa.DEVICE_Stop()
            rsa.CONFIG_SetCenterFreq(center_hz)
            rsa.DEVICE_Run()
            rsa.SPECTRUM_AcquireTrace()
            deadline = time.monotonic() + WAIT_TOTAL_S
            while not rsa.SPECTRUM_WaitForTraceReady(WAIT_POLL_MS):
                if time.monotonic() >= deadline:
                    raise RsaError(f"trace non prête après {WAIT_TOTAL_S:.0f} s à {center_hz / 1e6:.1f} MHz")
            trace, n_valid = rsa.SPECTRUM_GetTrace("Trace1", self._trace_points)
            status = int(rsa.SPECTRUM_GetTraceInfo()["acqDataStatus"])
        if int(n_valid) != self._trace_points:
            raise RsaError(f"trace incomplète : {n_valid} points sur {self._trace_points}")
        self._note_status(status, center_hz)
        return np.asarray(trace, dtype=np.float64)[: self._trace_points], bool(status & STATUS_OVERRANGE)

    def _note_status(self, status: int, center_hz: float) -> None:
        if status & STATUS_REF_UNLOCKED:
            self.ref_unlocked_count += 1
            if self.ref_unlocked_count == 1:
                log.warning(
                    "RSA : référence de fréquence déverrouillée (acqDataStatus=%d à %.1f MHz) ; "
                    "trace conservée, avertissement non répété", status, center_hz / 1e6,
                )
        if status & STATUS_DATA_LOST:
            self.data_lost_count += 1
            if self.data_lost_count == 1:
                log.warning(
                    "RSA : données d'acquisition perdues (acqDataStatus=%d à %.1f MHz, débit USB ?) ; "
                    "trace conservée, avertissement non répété", status, center_hz / 1e6,
                )

    def close(self) -> None:
        rsa, self._rsa = self._rsa, None
        if rsa is None:
            return
        # Best effort on shutdown; a failing Stop must not skip Disconnect (USB session lock).
        with contextlib.suppress(Exception):
            rsa.DEVICE_Stop()
        with contextlib.suppress(Exception):
            rsa.DEVICE_Disconnect()

    def _require(self) -> Any:
        if self._rsa is None:
            raise RsaError("RSA non connecté : appeler connect() d'abord")
        return self._rsa


class _wrap:
    """Turn wrapper exceptions into `RsaError` naming the step."""

    def __init__(self, step: str) -> None:
        self.step = step

    def __enter__(self) -> None:
        return None

    def __exit__(self, _exc_type: object, exc: BaseException | None, _tb: object) -> None:
        if exc is None or isinstance(exc, RsaError) or not isinstance(exc, Exception):
            return  # propagate unchanged (or no exception)
        raise RsaError(f"erreur du wrapper rsa_api pendant {self.step} : {exc!r}") from exc


def check_libs(lib_dir: Path) -> None:
    """Raise `RsaError` naming the first missing shared library and the searched folder."""
    for name in REQUIRED_LIBS:
        if not (lib_dir / name).is_file():
            raise RsaFatalError(f"{name} introuvable dans {lib_dir} ; {RUNBOOK_HINT}")


# --------------------------------------------------------------------------- source


def merge_bands(bands_hz: Sequence[tuple[float, float]]) -> tuple[tuple[float, float], ...]:
    """Sorted bands with overlapping or touching intervals merged."""
    merged: list[tuple[float, float]] = []
    for lo, hi in sorted((float(lo), float(hi)) for lo, hi in bands_hz):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return tuple(merged)


def clip_bands(bands_hz: Sequence[tuple[float, float]], lo_hz: float, hi_hz: float) -> tuple[tuple[float, float], ...]:
    """Bands cut to the receiver range [lo_hz, hi_hz]; bands entirely outside are dropped."""
    out = []
    for lo, hi in bands_hz:
        a, b = max(float(lo), lo_hz), min(float(hi), hi_hz)
        if b > a:
            out.append((a, b))
    return tuple(out)


def segment_plan(
    bands_hz: Sequence[tuple[float, float]],
    span_hz: float,
    step_hz: float | None = None,
    max_center_hz: float = math.inf,
) -> tuple[float, ...]:
    """Centres of segments covering each band, strictly increasing and never overlapping.

    A segment starting at `s` has centre `s + span_hz / 2` and contributes `[s, s + step_hz)`
    (`step_hz` defaults to `span_hz`; smaller when the trace points grouped into bins do
    not fill the whole span). Overlapping bands are merged, and a band starting inside the
    area already covered by the previous band's last segment continues from there.
    A band whose last centre would exceed `max_center_hz` (receiver limit) has all its
    segments shifted down, without overlapping the previous band, so that it stays tunable.
    """
    step = span_hz if step_hz is None else float(step_hz)
    if step <= 0 or step > span_hz:
        raise ValueError("step_hz must be in (0, span_hz]")
    centers: list[float] = []
    covered = -math.inf
    for lo, hi in merge_bands(bands_hz):
        start = max(lo, covered)
        if hi <= start:
            continue
        n = max(1, math.ceil((hi - start) / step - 1e-9))
        if start + span_hz / 2 + (n - 1) * step > max_center_hz:
            start = max(covered, max_center_hz - span_hz / 2 - (n - 1) * step)
        centers.extend(start + span_hz / 2 + k * step for k in range(n))
        covered = start + n * step
    return tuple(centers)


class RsaSource:
    """`SpectrumSource` over an `RsaDevice`. Connects and configures on construction."""

    name = "rsa"

    def __init__(
        self,
        device: RsaDevice,
        *,
        bands_hz: Sequence[tuple[float, float]] = BANDS_HZ,
        span_hz: float = 40e6,
        rbw_hz: float = 100e3,
        trace_points: int = 801,
        ref_level_dbm: float = -30.0,
        bin_hz: float = 200e3,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.device = device
        self.clock = clock  # frame timestamps (end of sweep); tests pass a virtual clock
        self.bands_hz = clip_bands(bands_hz, RSA_MIN_HZ, RSA_MAX_HZ)
        if not self.bands_hz:
            raise RsaError(
                f"aucune bande dans la plage du RSA ({RSA_MIN_HZ / 1e3:.0f} kHz – {RSA_MAX_HZ / 1e9:.1f} GHz)"
            )
        self.span_hz = float(span_hz)
        self.trace_points = int(trace_points)
        self.ref_level_dbm = float(ref_level_dbm)
        self.plan: tuple[float, ...] = segment_plan(self.bands_hz, self.span_hz, max_center_hz=RSA_MAX_HZ)
        self._closed = True
        self.focus_hz: tuple[float, float] | None = None
        self._focus_segs: tuple[int, ...] | None = None  # None: full sweeps only
        self.listen_hz: tuple[tuple[float, float], ...] | None = None  # None: every band
        self._listen_segs: tuple[int, ...] | None = None  # segments of a "full" sweep (None: all)
        self._since_full = 0  # partial sweeps since the last full one
        self.n_segments = 0  # segments acquired so far (successful acquisitions)
        self.n_full = 0  # full sweeps emitted
        self.n_partial = 0  # partial (focused) sweeps emitted
        self.info = device.connect()
        try:
            self._setup(rbw_hz, bin_hz)
        except BaseException:
            with contextlib.suppress(Exception):
                device.close()  # never leave the device (USB session) open on a failed init
            raise
        self._closed = False

    def _setup(self, rbw_hz: float, bin_hz: float) -> None:
        device = self.device
        device.configure(
            span_hz=self.span_hz, rbw_hz=rbw_hz, trace_points=self.trace_points, ref_level_dbm=self.ref_level_dbm
        )
        self.trace_points = int(getattr(device, "actual_trace_points", None) or self.trace_points)
        self.rbw_hz = float(getattr(device, "actual_rbw_hz", None) or rbw_hz)
        self.step_hz = float(getattr(device, "actual_step_hz", None) or self.span_hz / (self.trace_points - 1))
        self.per_bin = max(1, round(bin_hz / self.step_hz))
        self.bin_hz = self.per_bin * self.step_hz
        # Points of a segment that fall in [centre - span/2, centre + span/2): the stop point
        # is the next segment's first one. Group them by `per_bin`, drop the ragged tail.
        n_used = min(self.trace_points, round(self.span_hz / self.step_hz))
        self.n_bins = n_used // self.per_bin
        if self.n_bins < 1:
            raise RsaError("bin_hz plus large que le segment : rien à émettre")
        # Step segments by the width their bins actually cover, so that dropping the ragged
        # tail never opens a gap between consecutive segments (review #11).
        self._build_grid()

    def _build_grid(self) -> None:
        self.plan = segment_plan(
            self.bands_hz, self.span_hz, min(self.span_hz, self.n_bins * self.bin_hz), max_center_hz=RSA_MAX_HZ
        )
        offsets = -self.span_hz / 2 + np.arange(self.n_bins * self.per_bin) * self.step_hz
        self._bin_offsets = offsets.reshape(self.n_bins, self.per_bin).mean(axis=1)
        freqs = np.concatenate([c + self._bin_offsets for c in self.plan])
        keep = np.zeros(freqs.shape, dtype=bool)
        for lo, hi in self.bands_hz:
            keep |= (freqs >= lo) & (freqs < hi)
        # Safety net: keep only the first occurrence of a bin centre (strictly increasing grid).
        _, first = np.unique(freqs, return_index=True)
        unique = np.zeros(freqs.shape, dtype=bool)
        unique[first] = True
        keep &= unique
        order = np.argsort(freqs[keep], kind="stable")
        self._keep = keep
        self._order = order
        # Segment index of each output bin (for partial sweeps).
        self._bin_seg = np.repeat(np.arange(len(self.plan)), self.n_bins)[keep][order]
        self.freqs_hz = freqs[keep][order].astype(np.float64)
        if self.freqs_hz.size == 0:
            raise RsaError("aucune case dans les bandes demandées")

    def set_bands(self, bands_hz: Sequence[tuple[float, float]]) -> None:
        """Reconfigure the swept bands on the fly without reconnecting the RSA."""
        clipped = clip_bands(bands_hz, RSA_MIN_HZ, RSA_MAX_HZ)
        if not clipped:
            raise RsaError(
                f"aucune bande dans la plage du RSA ({RSA_MIN_HZ / 1e3:.0f} kHz – {RSA_MAX_HZ / 1e9:.1f} GHz)"
            )
        if clipped == self.bands_hz:
            return
        self.bands_hz = clipped
        self.focus_hz = None
        self._focus_segs = None
        self.listen_hz = None
        self._listen_segs = None
        self._since_full = 0
        self._build_grid()

    def _segments_in(self, lo: float, hi: float) -> set[int]:
        half = self.bin_hz / 2
        hit = (self.freqs_hz + half > lo) & (self.freqs_hz - half < hi)
        return {int(k) for k in self._bin_seg[hit]}

    def set_listen(self, bands_hz: Sequence[tuple[float, float]] | None) -> None:
        """Sweep only the segments overlapping `bands_hz` (None: every band); the other bins are NaN.

        This shortens every sweep (faster updates). A selection overlapping no segment, or every
        segment, means every segment. The band-lock focus (`set_focus`) still applies inside it.
        """
        segs: tuple[int, ...] | None = None
        listen: tuple[tuple[float, float], ...] | None = None
        if bands_hz is not None:
            found: set[int] = set()
            for lo, hi in bands_hz:
                lo, hi = float(lo), float(hi)
                if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
                    raise ValueError(f"bande d'écoute invalide : {(lo, hi)!r}")
                found |= self._segments_in(lo, hi)
            if found and len(found) < len(self.plan):
                segs = tuple(sorted(found))
                listen = tuple(sorted((float(lo), float(hi)) for lo, hi in bands_hz))
        if segs != self._listen_segs:
            self._since_full = 0
        self._listen_segs = segs
        self.listen_hz = listen
        if self._focus_segs is not None and segs is not None and not set(self._focus_segs) <= set(segs):
            self._focus_segs = None  # the focus lies (partly) outside what is listened to
            self.focus_hz = None

    @property
    def listen_segments(self) -> tuple[int, ...] | None:
        """Plan indices of a "full" sweep under the listening selection (None: every segment)."""
        return self._listen_segs

    def set_focus(self, band_hz: tuple[float, float] | None) -> None:
        """Sweep only the segments overlapping `band_hz` (one full sweep in five); None: all.

        A band overlapping no segment, or every segment, means full sweeps. Setting the same
        segments again keeps the cycle going; a new focus starts with partial sweeps.
        """
        segs: tuple[int, ...] | None = None
        focus: tuple[float, float] | None = None
        if band_hz is not None:
            lo, hi = (float(band_hz[0]), float(band_hz[1]))
            if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
                raise ValueError(f"bande de focalisation invalide : {band_hz!r}")
            found_set = self._segments_in(lo, hi)
            if self._listen_segs is not None:
                found_set &= set(self._listen_segs)
            found = tuple(sorted(found_set))
            n_full = len(self.plan) if self._listen_segs is None else len(self._listen_segs)
            if found and len(found) < n_full:
                segs, focus = found, (lo, hi)
        if segs != self._focus_segs:
            self._since_full = 0
        self._focus_segs = segs
        self.focus_hz = focus

    @property
    def focus_segments(self) -> tuple[int, ...] | None:
        """Plan indices swept by a partial sweep (None: no focus, full sweeps only)."""
        return self._focus_segs

    def _next_segments(self) -> tuple[int, ...] | None:
        """Segments of the next sweep (None = full sweep), advancing the 1-in-5 cycle.

        Under a listening selection, a "full" sweep is every listened segment.
        """
        if self._focus_segs is None:
            return self._listen_segs
        if self._since_full >= FULL_SWEEP_EVERY - 1:
            self._since_full = 0
            return self._listen_segs
        self._since_full += 1
        return self._focus_segs

    def sweep(self, segments: Collection[int] | None = None) -> SpectrumFrame:
        """Acquire every segment once (or only `segments`, plan indices) and return one frame.

        In a partial frame, the bins of the segments not acquired are NaN.
        """
        todo = sorted(set(segments)) if segments else range(len(self.plan))  # empty: full
        parts: list[np.ndarray] = [np.full(self.n_bins, np.nan) for _ in self.plan]
        overrange = False
        for k in todo:
            trace, ovr = self._acquire_retry(self.plan[k])
            self.n_segments += 1
            overrange |= ovr
            parts[k] = self._reduce(trace)
        lin = np.concatenate(parts)[self._keep][self._order]
        lin = np.where(np.isfinite(lin), np.maximum(lin, LIN_FLOOR_MW), LIN_FLOOR_MW)
        power = (10.0 * np.log10(lin)).astype(np.float32)
        if len(todo) == len(self.plan):
            self.n_full += 1
        else:
            power[~np.isin(self._bin_seg, list(todo))] = np.nan
            self.n_partial += 1
        return SpectrumFrame(
            t=float(self.clock()),
            freqs_hz=self.freqs_hz,
            power_dbm=power,
            bin_hz=self.bin_hz,
            rbw_hz=self.rbw_hz,
            calibrated=True,
            overrange=overrange,
        )

    def frames(self) -> Iterator[SpectrumFrame]:
        while not self._closed:
            yield self.sweep(self._next_segments())

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self.device.close()

    def _acquire_retry(self, center: float) -> tuple[np.ndarray, bool]:
        last: Exception | None = None
        for _ in range(2):
            try:
                trace, ovr = self.device.acquire(center)
            except Exception as e:  # noqa: BLE001 - any device failure gets one retry
                last = e
                continue
            trace = np.asarray(trace, dtype=np.float64)
            if trace.size < self.n_bins * self.per_bin:
                last = RsaError(f"trace trop courte ({trace.size} points)")
                continue
            return trace, bool(ovr)
        raise RsaError(f"acquisition impossible à {center / 1e6:.1f} MHz après une nouvelle tentative : {last}")

    def _reduce(self, trace_dbm: np.ndarray) -> np.ndarray:
        """Linear mean of `per_bin` consecutive points -> one value per bin (linear mW).

        Non-finite trace points (corrupted trace) are left out of the mean; a bin without
        any valid point is NaN here and floored by `sweep()`.
        """
        used = trace_dbm[: self.n_bins * self.per_bin].reshape(self.n_bins, self.per_bin)
        valid = np.isfinite(used)
        lin = np.where(valid, 10.0 ** (np.where(valid, used, 0.0) / 10.0), 0.0)
        count = valid.sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            return lin.sum(axis=1) / count
