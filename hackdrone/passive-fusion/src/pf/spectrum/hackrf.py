"""Fallback spectrum backend parsing `hackrf_sweep` text output (SPEC §7.9).

Output format, one line per frequency slice, unsorted within a sweep:
`date, time, hz_low, hz_high, hz_bin_width, num_samples, dB, dB, ...`

A sweep ends when a `hz_low` already seen in the current sweep shows up again.
Powers are relative to full scale (`calibrated=False`) and depend on the gains.
"""

from __future__ import annotations

import collections
import logging
import math
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Iterator

import numpy as np

from pf.config import BANDS_HZ
from pf.spectrum.base import SpectrumFrame

log = logging.getLogger(__name__)

FLOOR_DB = -150.0  # replacement for -inf / NaN / absurd values
_MIN_SANE_DB = -200.0
_MAX_SANE_DB = 50.0
_RANGE_STEP_MHZ = 20  # hackrf_sweep rounds ranges to 20 MHz steps
HACKRF_MAX_HZ = 6.0e9  # hackrf_sweep refuses frequencies above 6000 MHz
STDERR_TAIL = 20

Bands = tuple[tuple[float, float], ...]


class HackrfError(RuntimeError):
    """hackrf_sweep could not be started or died unexpectedly."""


def parse_sweep_line(line: str) -> tuple[float, float, np.ndarray] | None:
    """Parse one output line into (hz_low, bin_hz, dB[]); None if the line is invalid or truncated."""
    parts = [p.strip() for p in line.strip().split(",")]
    if len(parts) < 7:
        return None
    try:
        hz_low = float(parts[2])
        hz_high = float(parts[3])
        bin_hz = float(parts[4])
        values = [float(p) for p in parts[6:]]
    except ValueError:
        return None
    if not (math.isfinite(hz_low) and math.isfinite(hz_high) and math.isfinite(bin_hz)):
        return None
    if bin_hz <= 0 or hz_high <= hz_low:
        return None
    expected = round((hz_high - hz_low) / bin_hz)
    if len(values) != expected:  # truncated (or garbled) line
        return None
    db = np.asarray(values, dtype=np.float64)
    bad = ~np.isfinite(db) | (db < _MIN_SANE_DB) | (db > _MAX_SANE_DB)
    db[bad] = FLOOR_DB
    return hz_low, bin_hz, db.astype(np.float32)


def _in_bands(freqs: np.ndarray, bands_hz: Bands) -> np.ndarray:
    mask = np.zeros(freqs.shape, dtype=bool)
    for lo, hi in bands_hz:
        mask |= (freqs >= lo) & (freqs <= hi)
    return mask


class _SweepGrid:
    """Constant frequency grid, fixed by the first completed sweep."""

    def __init__(self, slices: dict[float, tuple[float, np.ndarray]], bands_hz: Bands) -> None:
        self.slice_lows = tuple(sorted(slices))
        self.slice_len = {lo: len(slices[lo][1]) for lo in self.slice_lows}
        self.bin_hz = float(np.median([slices[lo][0] for lo in self.slice_lows]))
        freqs = np.concatenate(
            [lo + (np.arange(self.slice_len[lo]) + 0.5) * slices[lo][0] for lo in self.slice_lows]
        )
        keep = _in_bands(freqs, bands_hz)
        # Strictly increasing: drop duplicate bin centres from overlapping slices.
        _, first = np.unique(freqs, return_index=True)
        unique_mask = np.zeros(freqs.shape, dtype=bool)
        unique_mask[first] = True
        self.keep = keep & unique_mask
        order = np.argsort(freqs[self.keep], kind="stable")
        self.order = order
        self.freqs_hz = freqs[self.keep][order].astype(np.float64)
        self.last = np.full(freqs.shape, FLOOR_DB, dtype=np.float32)

    def frame(self, slices: dict[float, tuple[float, np.ndarray]], t: float) -> SpectrumFrame:
        missing = 0
        parts = []
        offset = 0
        for lo in self.slice_lows:
            n = self.slice_len[lo]
            got = slices.get(lo)
            if got is not None and len(got[1]) == n:
                parts.append(got[1])
            else:  # slice missing this sweep (e.g. truncated line): reuse last known values
                parts.append(self.last[offset : offset + n])
                missing += 1
            offset += n
        full = np.concatenate(parts).astype(np.float32)
        self.last = full
        if missing:
            log.debug("hackrf sweep: %d slice(s) missing, previous values reused", missing)
        power = full[self.keep][self.order]
        return SpectrumFrame(
            t=t,
            freqs_hz=self.freqs_hz,
            power_dbm=power,
            bin_hz=self.bin_hz,
            rbw_hz=self.bin_hz,
            calibrated=False,
        )

    def complete(self, slices: dict[float, tuple[float, np.ndarray]]) -> bool:
        return all(lo in slices for lo in self.slice_lows)


def group_sweeps(
    lines: Iterable[str],
    clock: Callable[[], float] = time.time,
    *,
    bands_hz: Bands = BANDS_HZ,
) -> Iterator[SpectrumFrame]:
    """Group unsorted slice lines into sweeps and yield one SpectrumFrame per sweep.

    The grid is fixed by the first completed sweep; later slices outside it are ignored and
    missing slices reuse their last known values, so the grid stays constant across frames.
    At end of input, the pending sweep is emitted only if it covers the whole grid.
    """
    grid: _SweepGrid | None = None
    current: dict[float, tuple[float, np.ndarray]] = {}

    def emit() -> SpectrumFrame | None:
        nonlocal grid
        if not current:
            return None
        if grid is None:
            grid = _SweepGrid(current, bands_hz)
            if grid.freqs_hz.size == 0:
                raise HackrfError("hackrf_sweep output has no bin inside the requested bands")
        return grid.frame(current, clock())

    for line in lines:
        parsed = parse_sweep_line(line)
        if parsed is None:
            continue
        hz_low, bin_hz, db = parsed
        if hz_low in current:  # end of sweep
            frame = emit()
            if frame is not None:
                yield frame
            current = {}
        current[hz_low] = (bin_hz, db)
    if grid is not None and grid.complete(current):
        frame = emit()
        if frame is not None:
            yield frame


def sweep_command(
    bands_hz: Bands = BANDS_HZ,
    bin_hz: float = 200e3,
    lna_db: int = 24,
    vga_db: int = 20,
    amp: bool = False,
) -> list[str]:
    """Argument list for hackrf_sweep, prefixed by `stdbuf -oL` when available."""
    if lna_db not in range(0, 41, 8):
        raise ValueError(f"lna_db must be 0..40 in steps of 8, got {lna_db}")
    if vga_db not in range(0, 63, 2):
        raise ValueError(f"vga_db must be 0..62 in steps of 2, got {vga_db}")
    if bin_hz <= 0:
        raise ValueError("bin_hz must be > 0")
    cmd = ["stdbuf", "-oL"] if shutil.which("stdbuf") else []
    cmd.append("hackrf_sweep")
    for lo, hi in sorted(bands_hz):
        lo_mhz = math.floor(lo / 1e6 / _RANGE_STEP_MHZ + 1e-9) * _RANGE_STEP_MHZ
        hi_mhz = math.ceil(hi / 1e6 / _RANGE_STEP_MHZ - 1e-9) * _RANGE_STEP_MHZ
        cmd += ["-f", f"{lo_mhz}:{hi_mhz}"]
    cmd += ["-w", str(round(bin_hz)), "-l", str(lna_db), "-g", str(vga_db), "-a", "1" if amp else "0"]
    return cmd


class HackrfSweepSource:
    """SpectrumSource reading `hackrf_sweep` output (implements SpectrumSource, name = "hackrf").

    With `lines`, frames come from those lines and no subprocess is ever started (tests).
    Without, the subprocess is started lazily by `frames()`. `command` overrides the command
    line (tests only).
    """

    name = "hackrf"

    def __init__(
        self,
        *,
        bands_hz: Bands = BANDS_HZ,
        bin_hz: float = 200e3,
        lna_db: int = 24,
        vga_db: int = 20,
        amp: bool = False,
        lines: Iterable[str] | None = None,
        command: list[str] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        clipped = tuple((float(lo), min(float(hi), HACKRF_MAX_HZ)) for lo, hi in bands_hz if lo < HACKRF_MAX_HZ)
        if not clipped:
            raise HackrfError("aucune bande sous 6 GHz : le HackRF ne monte pas plus haut")
        if clipped != tuple(bands_hz):
            log.warning("bandes coupées à 6 GHz (limite du HackRF)")
        self.bands_hz = clipped
        self.bin_hz = float(bin_hz)
        self.lna_db = lna_db
        self.vga_db = vga_db
        self.amp = amp
        self._lines = lines
        self._clock = clock
        self.command = (
            list(command)
            if command is not None
            else sweep_command(self.bands_hz, self.bin_hz, lna_db, vga_db, amp)
        )
        # Gains go into Reference.meta: a gain change invalidates the reference.
        self.meta: dict = {
            "backend": "hackrf",
            "lna_db": lna_db,
            "vga_db": vga_db,
            "amp": amp,
            "bin_hz": self.bin_hz,
        }
        self._proc: subprocess.Popen[str] | None = None
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=STDERR_TAIL)
        self._stderr_thread: threading.Thread | None = None
        self._closing = False

    def frames(self) -> Iterator[SpectrumFrame]:
        if self._lines is not None:
            yield from group_sweeps(self._lines, self._clock, bands_hz=self.bands_hz)
            return
        proc = self._start()
        assert proc.stdout is not None
        yield from group_sweeps(proc.stdout, self._clock, bands_hz=self.bands_hz)
        if self._closing:
            return
        try:
            code = proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            code = None
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=1.0)
        tail = "\n".join(self._stderr_tail) or "(no stderr output)"
        raise HackrfError(f"hackrf_sweep stopped unexpectedly (exit code {code}). Last stderr lines:\n{tail}")

    def _start(self) -> subprocess.Popen[str]:
        if self._proc is not None:
            raise HackrfError("frames() can only be iterated once per HackrfSweepSource")
        try:
            proc = subprocess.Popen(
                self.command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except FileNotFoundError as exc:
            raise HackrfError(
                f"cannot start {self.command[0]!r}: {exc}. Is hackrf_sweep installed and in PATH?"
            ) from exc
        self._proc = proc
        self._stderr_thread = threading.Thread(
            target=self._drain_stderr, args=(proc,), name="hackrf-stderr", daemon=True
        )
        self._stderr_thread.start()
        return proc

    def _drain_stderr(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            line = line.rstrip()
            if line:
                self._stderr_tail.append(line)

    @property
    def stderr_tail(self) -> list[str]:
        return list(self._stderr_tail)

    def close(self) -> None:
        self._closing = True
        proc = self._proc
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3.0)
        # Even if hackrf_sweep had already exited: drain stderr to EOF, then release the pipes.
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=1.0)
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
