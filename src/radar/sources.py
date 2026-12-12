"""IQ sources (spec §6.9): simulator, cu8 file, rtl_sdr subprocess.

Every source follows the `radar.types.IQSource` protocol: `sample_rate`, `read(n)` returning
complex64 of length n (or `None` at end of stream) and `close()`.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import signal
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path

import numpy as np

from radar.config import RadarConfig
from radar.iqformat import clip_fraction, cu8_to_complex
from radar.sim import SCENARIOS, IQSimulator, SimParams, Target, scenario
from radar.types import IQSource

RTL_SAMPLE_RATE = 2_400_000
SOURCE_KINDS = ("rtl", "sim", "file")


class _Pacer:
    """Paces reads at real time: the block ending at sample N is released at start + N/fs."""

    def __init__(self, sample_rate: int):
        self.sample_rate = sample_rate
        self._start: float | None = None
        self._samples = 0

    def wait(self, n: int) -> None:
        now = time.monotonic()
        if self._start is None:
            self._start = now
        self._samples += n
        deadline = self._start + self._samples / self.sample_rate
        if deadline > now:
            time.sleep(deadline - now)


def _slow_step(sample_rate: int) -> int:
    """Granularity of a truncated last block (one slow sample: 2 400 samples at 2.4 MS/s)."""
    return max(1, sample_rate // 1000)


# ---- simulator ------------------------------------------------------------------------

class SimSource:
    """Wraps `IQSimulator`. `realtime=True` paces reads at real time; `stop_at_end=True` ends the
    stream (None) after the scenario duration, otherwise the stream is infinite."""

    def __init__(
        self,
        cfg: RadarConfig,
        scenario: str = "approach",
        seed: int = 0,
        realtime: bool = False,
        params: SimParams | None = None,
        targets: list[Target] | None = None,
        stop_at_end: bool = False,
    ):
        sc_params, sc_targets, duration = _scenario(scenario)
        params = params if params is not None else replace(sc_params, seed=seed)
        targets = targets if targets is not None else sc_targets
        self.cfg = cfg
        self.scenario = scenario
        self.duration_s = duration
        self.stop_at_end = stop_at_end
        self.sim = IQSimulator(cfg, params, targets)
        self.sample_rate = self.sim.sample_rate
        self.t0: float | None = None
        self.clip_fraction = 0.0
        self._pacer = _Pacer(self.sample_rate) if realtime else None
        self._total = int(round(duration * self.sample_rate))

    def truth(self, t: float) -> list[tuple[float, float]]:
        return self.sim.truth(t)

    def read(self, n: int) -> np.ndarray | None:
        n = int(n)
        if self.stop_at_end:
            left = self._total - self.sim.samples_read
            if left < n:
                step = _slow_step(self.sample_rate)
                n = (max(left, 0) // step) * step
                if n == 0:
                    return None
        x = self.sim.read(n)
        if self._pacer is not None:
            self._pacer.wait(n)
        return x

    def close(self) -> None:
        self.sim.close()


def _scenario(name: str):
    return scenario(name)


# ---- file ---------------------------------------------------------------------------

def _neighbour_json(path: Path) -> Path | None:
    for cand in (Path(str(path) + ".json"), path.with_suffix(".json")):
        if cand.is_file():
            return cand
    return None


class FileSource:
    """Reads a `.cu8` file (interleaved I/Q bytes). Metadata from `<file>.json` (or `<stem>.json`)
    when present. Returns None at end of file; a partial last block is truncated to a multiple of
    one slow sample (None if empty)."""

    def __init__(self, path: str | os.PathLike, realtime: bool = False):
        self.path = Path(path)
        self.meta: dict = {}
        meta_path = _neighbour_json(self.path)
        if meta_path is not None:
            try:
                with open(meta_path, encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    self.meta = d
            except (OSError, ValueError):
                self.meta = {}
        t0 = self.meta.get("t0")
        self.t0: float | None = float(t0) if isinstance(t0, (int, float)) else None
        self.sample_rate = int(self.meta.get("sample_rate") or RTL_SAMPLE_RATE)
        try:
            self._f = open(self.path, "rb")
        except OSError as e:
            raise RuntimeError(f"impossible d'ouvrir le fichier IQ {str(self.path)!r} : {e.strerror or e}") from None
        self.clip_fraction = 0.0
        self._pacer = _Pacer(self.sample_rate) if realtime else None

    def read(self, n: int) -> np.ndarray | None:
        n = int(n)
        if self._f.closed:
            return None
        buf = self._f.read(2 * n)
        if len(buf) < 2 * n:
            step = 2 * _slow_step(self.sample_rate)
            buf = buf[: (len(buf) // step) * step]
            if not buf:
                return None
        self.clip_fraction = clip_fraction(buf)
        x = cu8_to_complex(buf)
        if self._pacer is not None:
            self._pacer.wait(len(x))
        return x

    def close(self) -> None:
        self._f.close()


# ---- rtl_sdr subprocess -------------------------------------------------------------

class RtlSdrSource:
    """`rtl_sdr ... -` subprocess. Started lazily on the first `read` (or by `start()`)."""

    def __init__(self, cfg: RadarConfig, settle_s: float = 0.5):
        self.cfg = cfg
        self.settle_s = settle_s
        self.sample_rate = RTL_SAMPLE_RATE
        self.t0: float | None = None
        self.clip_fraction = 0.0
        self._proc: subprocess.Popen | None = None
        self._lines: collections.deque[str] = collections.deque(maxlen=200)
        self._reader: threading.Thread | None = None
        self._settled = False

    def build_command(self) -> list[str]:
        binary = os.environ.get("RADAR_RTL_SDR_BIN") or "rtl_sdr"
        return [
            binary,
            "-f", str(int(round(self.cfg.rx_center_hz))),
            "-s", str(RTL_SAMPLE_RATE),
            "-g", f"{self.cfg.rx_gain_db:g}",
            "-p", str(int(self.cfg.rx_ppm)),
            "-",
        ]

    def start(self) -> None:
        if self._proc is not None:
            return
        cmd = self.build_command()
        self._lines.clear()
        try:
            self._proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, bufsize=0)
        except FileNotFoundError:
            raise RuntimeError(
                f"binaire introuvable : {cmd[0]!r} (installer rtl-sdr — paquet rtl-sdr — ou définir RADAR_RTL_SDR_BIN)"
            ) from None
        except PermissionError:
            raise RuntimeError(f"binaire non exécutable : {cmd[0]!r}") from None
        self._reader = threading.Thread(target=self._read_stderr, name="rtl_sdr-stderr", daemon=True)
        self._reader.start()

    def _read_stderr(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stderr is not None
        for raw in iter(proc.stderr.readline, b""):
            self._lines.append(raw.decode("utf-8", "replace").rstrip())

    def stderr_tail(self, n: int = 10) -> str:
        return "\n".join(list(self._lines)[-n:])

    def _failure(self) -> RuntimeError:
        proc = self._proc
        code = None
        if proc is not None:
            try:
                code = proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                code = None
        if self._reader is not None:
            self._reader.join(timeout=1.0)
        tail = self.stderr_tail()
        msg = f"rtl_sdr s'est arrêté (code {code})" if code is not None else "rtl_sdr ne fournit plus d'échantillons"
        if tail:
            msg += " ; fin de sa sortie d'erreur :\n" + tail
        else:
            msg += " (aucune sortie d'erreur)"
        if "No supported devices" in tail:
            msg += "\n→ aucun RTL-SDR détecté : vérifier le câble USB, puis `rtl_test`"
        return RuntimeError(msg)

    def _read_exact(self, nbytes: int) -> bytes:
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        buf = bytearray(nbytes)
        view = memoryview(buf)
        got = 0
        while got < nbytes:
            k = proc.stdout.readinto(view[got:])  # type: ignore[attr-defined]
            if not k:
                raise self._failure()
            got += k
        return bytes(buf)

    def read(self, n: int) -> np.ndarray | None:
        n = int(n)
        if self._proc is None:
            self.start()
        if not self._settled:
            self._settled = True
            settle = int(round(self.settle_s * self.sample_rate))
            while settle > 0:
                k = min(settle, self.sample_rate // 10)
                self._read_exact(2 * k)
                settle -= k
        buf = self._read_exact(2 * n)
        self.clip_fraction = clip_fraction(buf)
        return cu8_to_complex(buf)

    def close(self) -> None:
        proc = self._proc
        if proc is None:
            return
        if proc.poll() is None:
            try:
                proc.send_signal(signal.SIGINT)
            except ProcessLookupError:
                pass
        if proc.stdout is not None:
            proc.stdout.close()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if self._reader is not None:
            self._reader.join(timeout=1.0)
        if proc.stderr is not None:
            proc.stderr.close()

    def __del__(self):  # best effort, never leave rtl_sdr running
        try:
            if self._proc is not None and self._proc.poll() is None:
                self._proc.kill()
        except Exception:
            pass


# ---- factory ------------------------------------------------------------------------

def add_source_args(parser: argparse.ArgumentParser) -> None:
    g = parser.add_argument_group("source IQ")
    g.add_argument("--source", choices=SOURCE_KINDS, default="rtl", help="source des échantillons (défaut : rtl)")
    g.add_argument("--scenario", choices=SCENARIOS, default="approach", help="scénario simulé (défaut : approach)")
    g.add_argument("--file", default=None, help="fichier .cu8 pour --source file")
    g.add_argument("--seed", type=int, default=0, help="graine du simulateur (défaut 0)")


def make_source(cfg: RadarConfig, args: argparse.Namespace) -> IQSource:
    """Builds the source chosen by `--source`. `args.realtime` (optional) overrides the default
    pacing: real time for `sim`, as fast as possible for `file`."""
    kind = getattr(args, "source", None) or "rtl"
    realtime = getattr(args, "realtime", None)
    if kind == "rtl":
        return RtlSdrSource(cfg)
    if kind == "sim":
        return SimSource(cfg, getattr(args, "scenario", None) or "approach", seed=getattr(args, "seed", 0) or 0,
                         realtime=True if realtime is None else bool(realtime))
    if kind == "file":
        path = getattr(args, "file", None)
        if not path:
            raise ValueError("--source file demande --file CHEMIN.cu8")
        return FileSource(path, realtime=bool(realtime))
    raise ValueError(f"source inconnue : {kind!r} (choix : {', '.join(SOURCE_KINDS)})")
