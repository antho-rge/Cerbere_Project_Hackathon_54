"""Spectrum recording to .npz and replay (SPEC §7.7).

File format: `freqs_hz (N,) float64`, `power_dbm (T, N) float32`, `t (T,) float64`,
`meta` (JSON string with at least `bin_hz`, `rbw_hz`, `calibrated`, `backend`),
plus optional `overrange (T,) bool`.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Self

import numpy as np

from pf.spectrum.base import SpectrumFrame

FLUSH_PERIOD_S = 60.0


class FrameRecorder:
    """Buffers frames in memory; rewrites the whole file atomically every 60 s and at close()."""

    def __init__(
        self, path: Path, meta: dict | None = None, *, flush_period_s: float = FLUSH_PERIOD_S
    ) -> None:
        self.path = Path(path)
        self.meta = dict(meta or {})
        self.flush_period_s = flush_period_s
        self._freqs: np.ndarray | None = None
        self._power: list[np.ndarray] = []
        self._t: list[float] = []
        self._overrange: list[bool] = []
        self._frame_meta: dict = {}
        self._last_flush = time.monotonic()
        self._closed = False

    def write(self, frame: SpectrumFrame) -> None:
        if self._closed:
            raise ValueError("FrameRecorder is closed")
        if self._freqs is None:
            self._freqs = np.array(frame.freqs_hz, dtype=np.float64, copy=True)
            self._frame_meta = {
                "bin_hz": float(frame.bin_hz),
                "rbw_hz": float(frame.rbw_hz),
                "calibrated": bool(frame.calibrated),
            }
        elif frame.freqs_hz.shape != self._freqs.shape or not np.array_equal(frame.freqs_hz, self._freqs):
            raise ValueError("frame grid differs from the recording grid")
        self._power.append(np.array(frame.power_dbm, dtype=np.float32, copy=True))
        self._t.append(float(frame.t))
        self._overrange.append(bool(frame.overrange))
        if time.monotonic() - self._last_flush >= self.flush_period_s:
            self.flush()

    def flush(self) -> None:
        self._last_flush = time.monotonic()
        if self._freqs is None:
            return
        meta = {"backend": "unknown", **self.meta, **self._frame_meta}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                np.savez(
                    fh,
                    freqs_hz=self._freqs,
                    power_dbm=np.stack(self._power).astype(np.float32),
                    t=np.asarray(self._t, dtype=np.float64),
                    overrange=np.asarray(self._overrange, dtype=bool),
                    meta=np.array(json.dumps(meta)),
                )
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def close(self) -> None:
        if self._closed:
            return
        self.flush()
        self._closed = True

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class ReplaySource:
    """Replays a FrameRecorder file (implements SpectrumSource)."""

    name = "replay"

    def __init__(self, path: Path, *, realtime: bool = False, loop: bool = False) -> None:
        self.path = Path(path)
        self.realtime = realtime
        self.loop = loop
        with np.load(self.path, allow_pickle=False) as z:
            self.freqs_hz = np.asarray(z["freqs_hz"], dtype=np.float64)
            self.power_dbm = np.asarray(z["power_dbm"], dtype=np.float32)
            self.t = np.asarray(z["t"], dtype=np.float64)
            self.meta: dict = json.loads(str(z["meta"]))
            if "overrange" in z.files:
                self.overrange = np.asarray(z["overrange"], dtype=bool)
            else:
                self.overrange = np.zeros(self.t.shape, dtype=bool)
        if self.power_dbm.ndim != 2 or self.power_dbm.shape != (self.t.size, self.freqs_hz.size):
            raise ValueError(f"{self.path}: inconsistent array shapes")
        self.bin_hz = float(self.meta["bin_hz"])
        self.rbw_hz = float(self.meta.get("rbw_hz", self.bin_hz))
        self.calibrated = bool(self.meta.get("calibrated", True))
        self._closed = False

    def frames(self) -> Iterator[SpectrumFrame]:
        n = self.t.size
        if n == 0:
            return
        # On loop, times are shifted so they keep increasing (one median gap between passes).
        gap = float(np.median(np.diff(self.t))) if n > 1 else 0.0
        span = float(self.t[-1] - self.t[0]) + gap
        offset = 0.0
        wall0 = time.monotonic()
        t_first = float(self.t[0])
        while not self._closed:
            for i in range(n):
                if self._closed:
                    return
                t = float(self.t[i]) + offset
                if self.realtime:
                    delay = wall0 + (t - t_first) - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
                yield SpectrumFrame(
                    t=t,
                    freqs_hz=self.freqs_hz,
                    power_dbm=self.power_dbm[i],
                    bin_hz=self.bin_hz,
                    rbw_hz=self.rbw_hz,
                    calibrated=self.calibrated,
                    overrange=bool(self.overrange[i]),
                )
            if not self.loop or span <= 0:
                return
            offset += span

    def close(self) -> None:
        self._closed = True
