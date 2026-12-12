"""Run recorder (spec §6.9): runs/<YYYYMMDD-HHMMSS>/ with config, detections, slow time, raw IQ."""

from __future__ import annotations

import dataclasses
import json
import math
import os
import time
from pathlib import Path
from typing import Any

import numpy as np

from radar import __version__
from radar.config import RadarConfig
from radar.iqformat import complex_to_cu8
from radar.types import Detection

SLOW_FILE_SECONDS = 60.0
IQ_MAX_SECONDS = 120.0
FLUSH_INTERVAL_S = 1.0


def _clean(x: Any) -> Any:
    """JSON-safe copy: tuples -> lists, non-finite floats -> None."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, np.generic):
        return _clean(x.item())
    return x


def detection_record(det: Detection) -> dict:
    return _clean(dataclasses.asdict(det))


def _unique_run_dir(base: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = base / stamp
    i = 1
    while path.exists():
        path = base / f"{stamp}-{i}"
        i += 1
    path.mkdir(parents=True)
    return path


class Recorder:
    """Writes one run directory. All writes are flushed regularly; `close()` writes the last slow file."""

    def __init__(self, cfg: RadarConfig, base_dir: str | os.PathLike = "runs", record_iq_s: float = 0.0):
        self.cfg = cfg
        self.path = _unique_run_dir(Path(base_dir))
        self.slow_rate = int(cfg.slow_rate)
        self.K = cfg.n_tones
        self.samples_per_file = int(round(SLOW_FILE_SECONDS * self.slow_rate))
        self.t0: float | None = None
        self.closed = False
        self.files_written: list[Path] = []

        with open(self.path / "config.json", "w", encoding="utf-8") as f:
            json.dump({**cfg.to_dict(), "version": __version__}, f, ensure_ascii=False, indent=2, allow_nan=False)

        self._det_f = open(self.path / "detections.jsonl", "w", encoding="utf-8")
        self._last_flush = time.monotonic()
        self.n_detections = 0

        # slow-time buffers
        self._z: list[np.ndarray] = []
        self._locked: list[np.ndarray] = []
        self._clip: list[np.ndarray] = []
        self._buffered = 0
        self._file_index = 0
        self._next_index0 = 0  # global slow index of the first buffered sample

        # raw IQ
        self.record_iq_s = max(0.0, min(float(record_iq_s), IQ_MAX_SECONDS))
        self._iq_left = int(round(self.record_iq_s * cfg.rx_sample_rate))
        self._iq_written = 0
        self._iq_f = open(self.path / "iq.cu8", "wb") if self._iq_left > 0 else None

    # ---- inputs ---------------------------------------------------------------------

    def start(self, t0: float) -> None:
        """Unix time of global slow sample 0 (and of the first raw IQ sample)."""
        if self.t0 is None:
            self.t0 = float(t0)

    def write_iq(self, x: np.ndarray) -> None:
        if self._iq_f is None or self._iq_left <= 0:
            return
        x = x[: self._iq_left]
        self._iq_f.write(complex_to_cu8(x).tobytes())
        self._iq_left -= len(x)
        self._iq_written += len(x)
        if self._iq_left <= 0:
            self._close_iq()

    def write_slow(self, z: np.ndarray, locked: np.ndarray, clip_fraction: float = 0.0) -> None:
        n = z.shape[1]
        if n == 0:
            return
        self._z.append(np.asarray(z, dtype=np.complex64))
        self._locked.append(np.asarray(locked, dtype=bool))
        self._clip.append(np.full(n, clip_fraction, dtype=np.float32))
        self._buffered += n
        while self._buffered >= self.samples_per_file:
            self._write_slow_file(self.samples_per_file)

    def write_detection(self, det: Detection) -> None:
        self._det_f.write(json.dumps(detection_record(det), ensure_ascii=False, allow_nan=False) + "\n")
        self.n_detections += 1
        now = time.monotonic()
        if now - self._last_flush >= FLUSH_INTERVAL_S:
            self.flush()

    __call__ = write_detection  # usable as a pipeline sink too

    # ---- output ---------------------------------------------------------------------

    def _write_slow_file(self, n: int) -> None:
        z = np.concatenate(self._z, axis=1)
        locked = np.concatenate(self._locked, axis=1)
        clip = np.concatenate(self._clip)
        index0 = self._next_index0
        t0_run = self.t0 if self.t0 is not None else time.time() - index0 / self.slow_rate
        name = self.path / f"slow_{self._file_index:03d}.npz"
        tmp = name.with_suffix(".npz.tmp")
        with open(tmp, "wb") as f:
            np.savez(
                f,
                z=z[:, :n],
                t0=np.float64(t0_run + index0 / self.slow_rate),
                slow_rate=np.int64(self.slow_rate),
                locked=locked[:, :n],
                clip=clip[:n],
                index0=np.int64(index0),
            )
        os.replace(tmp, name)
        self.files_written.append(name)
        self._file_index += 1
        self._next_index0 += n
        self._buffered -= n
        self._z = [z[:, n:]] if self._buffered else []
        self._locked = [locked[:, n:]] if self._buffered else []
        self._clip = [clip[n:]] if self._buffered else []

    def _close_iq(self) -> None:
        if self._iq_f is None:
            return
        self._iq_f.close()
        self._iq_f = None
        cfg = self.cfg
        meta = {
            "format": "cu8",
            "profile": cfg.profile,
            "tones_hz": list(cfg.tones_hz),
            "rx_center_hz": cfg.rx_center_hz,
            "tx_center_hz": cfg.tx_center_hz,
            "rx_offsets_hz": list(cfg.rx_offsets_hz),
            "sample_rate": cfg.rx_sample_rate,
            "rx_gain_db": cfg.rx_gain_db,
            "n_samples": self._iq_written,
            "seconds": self._iq_written / cfg.rx_sample_rate,
            "t0": self.t0,
            "config": cfg.to_dict(),
        }
        with open(self.path / "iq.cu8.json", "w", encoding="utf-8") as f:
            json.dump(_clean(meta), f, ensure_ascii=False, indent=2, allow_nan=False)

    def flush(self) -> None:
        if not self._det_f.closed:
            self._det_f.flush()
        if self._iq_f is not None:
            self._iq_f.flush()
        self._last_flush = time.monotonic()

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            if self._buffered > 0:
                self._write_slow_file(self._buffered)
        finally:
            self._close_iq()
            self._det_f.close()

    def __enter__(self) -> Recorder:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def load_slow(paths: list[Path]) -> list[dict]:
    """Load slow_*.npz files (sorted by index0) as dicts of arrays/scalars."""
    out = []
    for p in paths:
        with np.load(p) as d:
            rec = {
                "z": d["z"],
                "locked": d["locked"] if "locked" in d else np.ones(d["z"].shape, dtype=bool),
                "t0": float(d["t0"]) if "t0" in d else None,
                "slow_rate": int(d["slow_rate"]) if "slow_rate" in d else None,
                "clip": d["clip"] if "clip" in d else np.zeros(d["z"].shape[1], dtype=np.float32),
                "index0": int(d["index0"]) if "index0" in d else 0,
                "path": p,
            }
        out.append(rec)
    out.sort(key=lambda r: r["index0"])
    return out
