"""pf-detect: spectrum source -> Detector -> `rsa` contract messages (SPEC §7.14, §5.2, §5.3).

Every `rsa` message is paced on frame time (`frame.t`), never on the wall clock: with
`--no-realtime` everything runs as fast as possible. A message goes out every
`MSG_PERIOD_S` of frame time even without detection (heartbeat), together with one
`rsa_spectrum` telemetry packet (so at most 2 per second of frame time).

`run(args, sink=..., telemetry_sink=...)` is the testable entry point: with Python lists
as sinks, nothing is sent over UDP (`RsaMsg` objects and telemetry dicts are appended).
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import math
import os
import socket
import sys
import time
from collections import deque
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np

from pf import calibration
from pf.config import BANDS_HZ, MSG_PERIOD_S, PORT_CONTRACT, PORT_TELEMETRY, SCAN_BANDS_HZ, band_key
from pf.contract import RsaMsg, UdpSender
from pf.detect.detector import Detection, Detector, DetectorConfig, Emitter, Reference
from pf.model import LogDistanceModel
from pf.scenario import SCENARIOS
from pf.spectrum.base import SpectrumFrame

MAX_SPECTRUM_POINTS = 512
MAX_EMITTERS = 8  # entries of the `emitters` telemetry list (bonus B6)
RECONNECT_ATTEMPTS = 5
RECONNECT_WAIT_S = 2.0
LATE_TOLERANCE_S = 0.5  # sim realtime with a past --t0: frames older than this are not sent
SLOW_REPEAT_S = 30.0  # "sweeps too slow" warning repeated at most this often (frame time)
_EPS_T = 1e-6
_JUMP_FACTOR = 1.5

Bands = tuple[tuple[float, float], ...]


class SourceError(RuntimeError):
    """Unrecoverable source problem (bad file, hackrf_sweep died...): exit code 2."""


# --------------------------------------------------------------------------- parsing


def parse_bands(text: str) -> Bands:
    """`"2400:2480,5725:5885"` (MHz) -> ((2.4e9, 2.48e9), (5.725e9, 5.885e9))."""
    out: list[tuple[float, float]] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            lo_s, hi_s = part.split(":")
            lo, hi = float(lo_s) * 1e6, float(hi_s) * 1e6
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"bande invalide {part!r} (attendu : début:fin en MHz)") from exc
        if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
            raise argparse.ArgumentTypeError(f"bande invalide {part!r} : il faut début < fin")
        out.append((lo, hi))
    if not out:
        raise argparse.ArgumentTypeError("aucune bande")
    return tuple(sorted(out))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pf-detect", description="Écoute passive : récepteur → détecteur → messages rsa (UDP)."
    )
    p.add_argument("--source", choices=("sim", "rsa", "hackrf", "replay"), default="sim", help="récepteur")
    p.add_argument("--scenario", default="demo", choices=sorted(SCENARIOS), help="scénario (--source sim)")
    p.add_argument("--replay-file", type=Path, default=None, help="enregistrement .npz (--source replay)")
    p.add_argument("--record", type=Path, default=None, help="enregistrer les spectres dans ce .npz")
    p.add_argument("--ref", type=Path, default=None, help="charger la référence (saute l'apprentissage)")
    p.add_argument(
        "--save-ref", type=Path, default=None, help="écrire la référence à la fin de l'apprentissage"
    )
    p.add_argument("--baseline", type=float, default=20.0, help="durée d'apprentissage de la référence (s)")
    p.add_argument("--cal", type=Path, default=Path("runs/calibration.json"), help="fichier de calibration")
    p.add_argument("--host", default="127.0.0.1", help="hôte destinataire du contrat")
    p.add_argument(
        "--telemetry-host",
        default="127.0.0.1",
        help="hôte du canal annexe (spectre) ; pf-fusion ne l'écoute que sur 127.0.0.1",
    )
    p.add_argument("--port", type=int, default=PORT_CONTRACT, help="port UDP du contrat")
    p.add_argument("--telemetry-port", type=int, default=PORT_TELEMETRY, help="port UDP annexe (spectre)")
    p.add_argument(
        "--control-port",
        type=int,
        default=0,
        help="port UDP local de contrôle de bande (0 = automatique, −1 = désactivé)",
    )
    p.add_argument(
        "--bands", type=parse_bands, default=SCAN_BANDS_HZ, help="bandes écoutées en MHz (a:b,c:d ; défaut 2400:2500,5645:6200)"
    )
    p.add_argument("--margin", type=float, default=5.0, help="dépassement requis (dB)")
    p.add_argument("--min-bw", type=float, default=3e6, help="largeur minimale d'une détection (Hz)")
    p.add_argument("--window", type=float, default=1.0, help="fenêtre glissante (s)")
    p.add_argument("--ignore", type=parse_bands, default=(), help="bandes ignorées en MHz (a:b,c:d)")
    p.add_argument(
        "--no-band-lock",
        action="store_true",
        help="pas de verrouillage de bande (mesure sur bande figée, balayage RSA restreint à la cible)",
    )
    p.add_argument("--ref-level", type=float, default=-30.0, help="niveau de référence du RSA (dBm)")
    p.add_argument("--rsa-lib-dir", type=Path, default=None, help="dossier de libRSA_API.so")
    p.add_argument("--fake-rsa", action="store_true", help="RSA simulé (FakeRsaDevice), sans matériel")
    p.add_argument("--max-seconds", type=float, default=None, help="durée maximale en temps des trames (s)")
    p.add_argument("--seed", type=int, default=0, help="graine aléatoire (--source sim)")
    p.add_argument("--loop", action="store_true", help="rejouer le scénario en boucle (--source sim)")
    p.add_argument("--no-realtime", action="store_true", help="aussi vite que possible (sim, replay)")
    p.add_argument(
        "--t0",
        type=float,
        default=None,
        help="origine Unix du scénario (--source sim, défaut : maintenant), comme pf-sim --t0",
    )
    return p


# --------------------------------------------------------------------------- helpers


def _fr(x: float, decimals: int = 1) -> str:
    """French number: decimal comma, real minus sign."""
    s = f"{x:.{decimals}f}".replace(".", ",")
    return s.replace("-", "−")


def _finite_round(v: float | None, decimals: int | None) -> float | int | None:
    """Rounded value, or None if missing or not finite (telemetry JSON has allow_nan=False)."""
    if v is None:
        return None
    v = float(v)
    if not math.isfinite(v):
        return None
    return round(v) if decimals is None else round(v, decimals)


def _emitter_json(e: Emitter) -> dict:
    """One entry of the `emitters` telemetry list (bonus B6); non-finite numbers become null."""
    return {
        "f_center_hz": _finite_round(e.f_center_hz, None),
        "bw_hz": _finite_round(e.bw_hz, None),
        "p_dbm": _finite_round(e.p_dbm, 1),
        "kind": e.kind,
        "excess_db": _finite_round(e.excess_db, 1),
        "age_s": _finite_round(e.age_s, 1),
        "stale": bool(e.stale),
        "primary": bool(e.primary),
        "signature": e.signature,
    }


def _round_list(values: np.ndarray, decimals: int | None) -> list:
    return [_finite_round(v, decimals) for v in np.asarray(values, dtype=np.float64).tolist()]


def _segments(freqs: np.ndarray, bin_hz: float) -> list[tuple[int, int]]:
    """[start, stop) index ranges of contiguous bands (a jump > 1.5 bin separates two)."""
    if freqs.size == 0:
        return []
    cuts = np.flatnonzero(np.diff(freqs) > _JUMP_FACTOR * bin_hz) + 1
    starts = np.concatenate(([0], cuts))
    stops = np.concatenate((cuts, [freqs.size]))
    return [(int(a), int(b)) for a, b in zip(starts, stops, strict=True)]


def decimate_max(
    freqs: np.ndarray, rows: list[np.ndarray], bin_hz: float, max_points: int = MAX_SPECTRUM_POINTS
) -> tuple[np.ndarray, list[np.ndarray]]:
    """Downsample by maximum over packets of k bins, band by band, to at most `max_points`.

    Frequencies are the packet centres; packets never straddle a gap between bands.
    """
    freqs = np.asarray(freqs, dtype=np.float64)
    n = freqs.size
    if n <= max_points:
        return freqs, [np.asarray(r, dtype=np.float64) for r in rows]
    max_points = max(1, int(max_points))
    segs = _segments(freqs, bin_hz)
    if len(segs) > max_points:
        segs = [(0, n)]  # more bands than points: packets have to straddle the gaps
    k = max(1, math.ceil(n / max_points))
    # Terminates: with k = the longest band, every band is one packet and len(segs) <= max_points.
    k_max = max(b - a for a, b in segs)
    while k < k_max and sum(math.ceil((b - a) / k) for a, b in segs) > max_points:
        k += 1
    f_out: list[np.ndarray] = []
    r_out: list[list[np.ndarray]] = [[] for _ in rows]
    for a, b in segs:
        m = b - a
        n_pk = math.ceil(m / k)
        pad = n_pk * k - m
        fs = np.pad(freqs[a:b], (0, pad), mode="edge").reshape(n_pk, k)
        # Centre of the real bins of each packet (the padded tail repeats the last bin).
        counts = np.full(n_pk, k)
        counts[-1] = k - pad
        f_out.append(np.array([fs[i, : counts[i]].mean() for i in range(n_pk)]))
        for j, r in enumerate(rows):
            rs = np.pad(np.asarray(r, dtype=np.float64)[a:b], (0, pad), mode="edge").reshape(n_pk, k)
            # Max ignoring NaN (review-final #10): one missing bin must not hide a peak next to
            # it; a packet without any value stays NaN (no "All-NaN slice" warning).
            nan = np.isnan(rs)
            mx = np.where(nan, -np.inf, rs).max(axis=1)
            mx[nan.all(axis=1)] = np.nan
            r_out[j].append(mx)
    return np.concatenate(f_out), [np.concatenate(x) for x in r_out]


class CalWatcher:
    """Band models from `--cal`, reloaded whenever the file's mtime (or size) changes."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._key: tuple[int, int] | None = None
        self.models: dict[str, LogDistanceModel] = calibration.load(None)
        self.refresh()

    def _stat_key(self) -> tuple[int, int] | None:
        if self.path is None:
            return None
        try:
            st = os.stat(self.path)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def refresh(self) -> bool:
        key = self._stat_key()
        if key == self._key:
            return False
        self._key = key
        self.models = calibration.load(self.path if key is not None else None)
        return True

    def range_for(self, f_center_hz: float, p_dbm: float) -> tuple[float, float]:
        self.refresh()
        model = self.models[band_key(f_center_hz)]
        return model.range_from_power(p_dbm)


def _restrict(frame: SpectrumFrame, bands: Bands, cache: dict) -> SpectrumFrame:
    """Keep only the bins of `frame` inside `bands` (sim/replay grids cover the default bands).

    The mask is cached on the grid's shape and bounds (a source keeps its grid, SPEC §7.3), never
    on `id()`, which the allocator may reuse for a different array. An empty result is a
    SourceError: the source does not cover any of the requested bands.
    """
    f = frame.freqs_hz
    key = (f.shape, float(f[0]), float(f[-1])) if f.size else (f.shape, None, None)
    entry = cache.get("mask")
    if entry is None or entry[0] != key:
        mask = np.zeros(f.shape, dtype=bool)
        for lo, hi in bands:
            mask |= (f >= lo) & (f < hi)
        entry = (key, mask, f[mask].copy())
        cache["mask"] = entry
    _, mask, freqs = entry
    if not mask.any():
        lo_mhz, hi_mhz = (f[0] / 1e6, f[-1] / 1e6) if f.size else (math.nan, math.nan)
        raise SourceError(
            f"aucune case dans --bands pour cette source (grille {lo_mhz:.0f}–{hi_mhz:.0f} MHz, "
            f"bandes demandées {', '.join(f'{a / 1e6:.0f}:{b / 1e6:.0f}' for a, b in bands)})"
        )
    if mask.all():
        return frame
    return dataclasses.replace(frame, freqs_hz=freqs, power_dbm=frame.power_dbm[mask])


# --------------------------------------------------------------------------- the pipeline


def _receiver_full_bounds(backend: str) -> tuple[float, float] | None:
    """Full tunable span (Hz) of a live receiver, or None for sim/replay."""
    if backend == "rsa":
        return (9e3, 6.2e9)
    if backend == "hackrf":
        return (1e6, 6.0e9)
    return None


def _is_full_bands(bands: Bands, backend: str) -> bool:
    bounds = _receiver_full_bounds(backend)
    if bounds is None or len(bands) != 1:
        return False
    lo, hi = bands[0]
    return lo <= bounds[0] + 1e6 and hi >= bounds[1] - 1e6


def _grid_bands(freqs: np.ndarray, bin_hz: float) -> list[list[int]]:
    """Contiguous [lo_hz, hi_hz] spans of `freqs`, rounded to integer Hz."""
    half = bin_hz / 2.0
    out: list[list[int]] = []
    for a, b in _segments(freqs, bin_hz):
        lo = _finite_round(float(freqs[a]) - half, None)
        hi = _finite_round(float(freqs[b - 1]) + half, None)
        if lo is not None and hi is not None and hi > lo:
            out.append([int(lo), int(hi)])
    return out


class _ControlReceiver:
    """Non-blocking local UDP socket accepting live channel/band commands from pf-fusion."""

    def __init__(self, port: int = 0) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind(("127.0.0.1", port))
        self._sock.setblocking(False)
        self.port: int = int(self._sock.getsockname()[1])

    def poll(self) -> list[dict]:
        cmds: list[dict] = []
        while True:
            try:
                data = self._sock.recv(65535)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                break
            for raw in data.split(b"\n"):
                if not raw.strip():
                    continue
                try:
                    obj = json.loads(raw)
                except (ValueError, RecursionError):
                    continue
                if isinstance(obj, dict):
                    cmds.append(obj)
        return cmds

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._sock.close()


class Pipeline:
    """Frames in; rsa messages, telemetry and state lines out. Holds the detector across reconnects."""

    def __init__(
        self,
        args: argparse.Namespace,
        emit_msg: Callable[[RsaMsg], None],
        emit_tel: Callable[[dict], None] | None,
        log: Callable[[str], None],
        clock: Callable[[], float],
        *,
        control_port: int | None = None,
    ) -> None:
        self.args = args
        self.emit_msg = emit_msg
        self.emit_tel = emit_tel
        self.log = log
        self.clock = clock
        self.cal = CalWatcher(args.cal)
        cfg = DetectorConfig(
            window_s=args.window,
            baseline_s=args.baseline,
            margin_db=args.margin,
            min_bw_hz=args.min_bw,
            ignore_hz=tuple(args.ignore),
            band_lock=not args.no_band_lock,
        )
        reference = None
        if args.ref is not None:
            try:
                reference = Reference.load(args.ref)
            except (OSError, ValueError, KeyError) as exc:
                raise SourceError(f"référence illisible {args.ref} : {exc}") from exc
            self.log(f"Référence chargée : {args.ref} (apprentissage sauté)")
            self._check_ref_bands(reference, tuple(args.bands))
        self.detector = Detector(cfg, reference)
        self._base_cfg = cfg
        self.loaded_ref = reference is not None
        self.backend = args.source
        self.source_meta: dict = {}
        self.last_det: Detection | None = None
        self.next_msg_t: float | None = None
        self.t_first: float | None = None
        self.overrange = False
        self.status: Any = None
        self.ref_saved = False
        self.relearned = False  # a relearn was asked: the new reference replaces the --ref file
        self.recorder: Any = None
        self._record_part = 1
        self.n_frames = 0
        self.n_msgs = 0
        self._display: np.ndarray | None = None  # last known value per bin (spectrum display)
        self._recent: deque[float] = deque(maxlen=10)  # last frame times (measured sweep rate)
        self._eval_t: float | None = None  # frame time of the last detector evaluation
        self._slow_warn_t: float | None = None
        self._stretch_logged = False
        self._last_t: float | None = None  # time of the previous frame (clock steps back)
        self.control_port = control_port
        self._active_bands: Bands = tuple(args.bands)
        self._full_spectrum: bool = _is_full_bands(self._active_bands, args.source)
        self._base_bands: Bands = SCAN_BANDS_HZ if self._full_spectrum else tuple(args.bands)
        self._saved_refs: dict[Bands, Reference] = {}
        self._grid_bounds: Bands = tuple(args.bands)

    # -------------------------------------------------------------- source info

    def set_source(self, backend: str, meta: dict) -> None:
        self.backend = backend
        self.source_meta = dict(meta)
        if _is_full_bands(self._active_bands, backend):
            self._full_spectrum = True
        if self.loaded_ref and self.detector.reference is not None:
            self._check_ref_meta(self.detector.reference.meta)
        if self.args.record is not None and self.recorder is None:
            from pf.spectrum.replay import FrameRecorder

            self.recorder = FrameRecorder(self.args.record, meta={"backend": backend, **self.source_meta})
            self.log(f"Enregistrement des spectres : {self.args.record}")

    def _check_ref_bands(self, ref: Reference, bands: Bands) -> None:
        """Warn when the loaded reference and --bands do not cover the same bands (review-final #2).

        Reference bins outside --bands get no data (never hot); parts of --bands outside the
        reference grid are not watched at all (the detector works on the reference grid).
        """
        f = np.asarray(ref.freqs_hz, dtype=np.float64)
        bin_hz = float(ref.bin_hz)
        if f.size == 0 or bin_hz <= 0:
            return
        inside = np.zeros(f.shape, dtype=bool)
        for lo, hi in bands:
            inside |= (f >= lo) & (f < hi)
        extra = [
            f"{_fr((f[a] - bin_hz / 2) / 1e6, 0)}–{_fr((f[b - 1] + bin_hz / 2) / 1e6, 0)} MHz"
            for a, b in _segments(f, bin_hz)
            if not inside[a:b].any()
        ]
        if extra:
            self.log(
                f"Attention : la référence couvre aussi {', '.join(extra)}, hors de --bands : "
                "bandes ignorées (pas de données)"
            )
        missing = [
            f"{_fr(lo / 1e6, 0)}–{_fr(hi / 1e6, 0)} MHz"
            for lo, hi in bands
            if np.count_nonzero((f >= lo) & (f < hi)) * bin_hz < 0.9 * (hi - lo)
        ]
        if missing:
            self.log(
                f"Attention : --bands {', '.join(missing)} absent(es) de la référence : NON SURVEILLÉ ; "
                "reprendre la référence sur ces bandes (sans --ref, ou run_live.sh --new-ref)"
            )

    def _check_ref_meta(self, ref_meta: dict) -> None:
        rb = ref_meta.get("backend")
        if rb is not None and rb != self.backend:
            self.log(f"Attention : référence prise avec « {rb} », récepteur actuel « {self.backend} »")
        for key in ("lna_db", "vga_db", "amp", "ref_level_dbm"):
            if key in ref_meta and key in self.source_meta and ref_meta[key] != self.source_meta[key]:
                self.log(
                    f"Attention : {key} = {self.source_meta[key]} mais {ref_meta[key]} dans la référence "
                    "(reprendre la référence)"
                )

    # -------------------------------------------------------------- per frame

    def expired(self, t: float) -> bool:
        return (
            self.args.max_seconds is not None
            and self.t_first is not None
            and t - self.t_first > self.args.max_seconds + _EPS_T
        )

    def push(self, frame: SpectrumFrame, *, send: bool = True) -> None:
        t = float(frame.t)
        if self.t_first is None:
            self.t_first = t
            self.next_msg_t = t
        elif self._last_t is not None and t < self._last_t - _EPS_T:
            # Frame clock stepped back (review-final #14): message grid restarted from now (else
            # no heartbeat for the size of the step), stale detection forgotten, durations kept.
            self.log(f"Attention : l'horloge des trames a reculé de {_fr(self._last_t - t)} s (NTP ?)")
            self.next_msg_t = t
            self.t_first += t - self._last_t
            self.last_det = None
            self._recent.clear()
            self._eval_t = t
        self._last_t = t
        if self.recorder is not None:
            self.recorder.write(frame)
        self.n_frames += 1
        was_baseline = self.detector.state == "baseline"
        det = self.detector.push(frame)
        if det is not None:
            self.last_det = det
        self._check_rate(t, det is not None)
        self.overrange |= bool(frame.overrange)
        if was_baseline and self.detector.state == "armed":
            self._on_armed()

        assert self.next_msg_t is not None
        if t < self.next_msg_t - _EPS_T:
            return
        self.next_msg_t += MSG_PERIOD_S
        if self.next_msg_t <= t:  # source stalled (reconnect...): restart the grid from now
            self.next_msg_t = t + MSG_PERIOD_S
        msg, measured = self._message(t)
        if send:
            self.emit_msg(msg)
            self.n_msgs += 1
            if self.emit_tel is not None:
                self.emit_tel(self._telemetry(t, frame, measured))
        self.overrange = False
        self._status_line(msg)

    def _check_rate(self, t: float, evaluated: bool) -> None:
        """Say it loudly when the sweeps are too slow for the detector (review-final #5).

        After at least 3 frames, no evaluation for more than max(2 s, 2 windows) means fewer than
        3 sweeps per (stretched) window: the detector would stay silent forever (learning stuck,
        or "RAS" with a green "Passif" light). Repeated every SLOW_REPEAT_S while it lasts.
        """
        self._recent.append(t)
        w = float(self.detector.cfg.window_s)
        if evaluated and not self._stretch_logged and self.detector.window_span_s >= w - 1e-3:
            self._stretch_logged = True
            self.log(
                f"Attention : cadence lente ({_fr(self._rate())} balayage(s)/s) : fenêtre du détecteur "
                f"élargie à 3 balayages ({_fr(self.detector.window_span_s)} s au lieu de {_fr(w)} s). "
                "Préférer --window 2, ou moins de bandes (ex. --bands 5725:5885)."
            )
        if evaluated or self._eval_t is None:
            self._eval_t = t
            self._slow_warn_t = None
            return
        if self.n_frames < 3 or t - self._eval_t <= max(2.0, 2.0 * w):
            return
        if self._slow_warn_t is not None and t - self._slow_warn_t < SLOW_REPEAT_S:
            return
        self._slow_warn_t = t
        self.log(
            f"Attention : aucune évaluation du détecteur depuis {_fr(t - self._eval_t, 0)} s : cadence "
            f"mesurée {_fr(self._rate())} balayage(s)/s, trop lente pour --window {_fr(w)} s (il faut au moins "
            f"3 balayages en {_fr(3.0 * w)} s). Relancer avec --window 2 (ou plus), ou avec moins de "
            "bandes (ex. --bands 5725:5885)."
        )

    def _rate(self) -> float:
        """Sweeps per second over the last frames (0 if unknown)."""
        span = self._recent[-1] - self._recent[0] if self._recent else 0.0
        return (len(self._recent) - 1) / span if span > 0 else 0.0

    def _on_armed(self) -> None:
        ref = self.detector.reference
        if ref is None:
            return
        extra = {"backend": self.backend, **{k: v for k, v in self.source_meta.items() if k != "backend"}}
        ref = dataclasses.replace(ref, meta={**ref.meta, **extra})
        self.detector.reference = ref
        target = self._ref_target()
        if target is not None and not self.ref_saved:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                ref.save(target)
                self.ref_saved = True
                self.log(f"Référence enregistrée : {target}")
            except OSError as exc:
                self.log(f"Attention : impossible d'écrire la référence {target} : {exc}")

    def _message(self, t: float) -> tuple[RsaMsg, Detection | None]:
        det = self.last_det
        # Detection state is only meaningful if the detector spoke recently (in frame time).
        if det is None or t - det.t > 2.0 * MSG_PERIOD_S + _EPS_T:
            return RsaMsg(t=t, detected=False), None
        if not det.detected:
            return RsaMsg(t=t, detected=False), None
        if det.f_center_hz is None or det.p_dbm is None:
            return RsaMsg(t=t, detected=True), None
        range_m, sigma_m = self.cal.range_for(det.f_center_hz, det.p_dbm)
        msg = RsaMsg(
            t=t,
            detected=True,
            f_center_hz=det.f_center_hz,
            bw_hz=det.bw_hz,
            p_dbm=det.p_dbm,
            range_m=range_m,
            range_sigma_m=sigma_m,
        )
        return msg, det

    def _telemetry(self, t: float, frame: SpectrumFrame, measured: Detection | None) -> dict:
        stats = self.detector.last_stats()
        if stats is not None:
            freqs, power = stats
        else:
            freqs, power = frame.freqs_hz, frame.power_dbm
        freqs = np.asarray(freqs, dtype=np.float64)
        rows = [self._fill_display(np.asarray(power, dtype=np.float64))]
        ref = self.detector.reference if self.detector.state == "armed" else None
        has_ref = ref is not None
        if ref is not None:
            ref_freqs = np.asarray(ref.freqs_hz, dtype=np.float64)
            ref_row = np.asarray(ref.levels_db[0], dtype=np.float64)
            if ref_freqs.shape != freqs.shape or not np.array_equal(ref_freqs, freqs):
                ref_row = np.interp(freqs, ref_freqs, ref_row)
            rows.append(ref_row)
        bin_hz = float(ref.bin_hz) if ref is not None else float(frame.bin_hz)
        grid_bands = _grid_bands(freqs, bin_hz)
        if grid_bands:
            self._grid_bounds = tuple((float(lo), float(hi)) for lo, hi in grid_bands)
        listen = self.detector.listen_hz
        f_view, rows_view = freqs, rows
        if listen is not None and freqs.size >= 2:
            half = bin_hz / 2.0
            mask = np.zeros(freqs.shape, dtype=bool)
            for lo, hi in listen:
                mask |= (freqs + half >= lo) & (freqs - half <= hi)
            if int(np.count_nonzero(mask)) >= 2:
                f_view = freqs[mask]
                rows_view = [r[mask] for r in rows]
        f_out, r_out = decimate_max(f_view, rows_view, bin_hz)
        band = None
        if measured is not None and measured.f_center_hz is not None and measured.bw_hz is not None:
            lo = _finite_round(measured.f_center_hz - measured.bw_hz / 2, None)
            hi = _finite_round(measured.f_center_hz + measured.bw_hz / 2, None)
            band = None if lo is None or hi is None else [lo, hi]
        locked = self.detector.locked_band_hz
        locked_json = None
        if locked is not None:
            la, lb = _finite_round(locked[0], None), _finite_round(locked[1], None)
            locked_json = None if la is None or lb is None else [la, lb]
        listen_json = None
        if listen is not None:
            listen_json = [[_finite_round(lo, None), _finite_round(hi, None)] for lo, hi in listen]
        full_bounds = _receiver_full_bounds(self.backend)
        # Every number goes through _finite_round: one NaN/Inf must never kill pf-detect.
        return {
            "src": "rsa_spectrum",
            "t": _finite_round(t, 3),
            "backend": self.backend,
            "state": self.detector.state,
            "baseline_progress": _finite_round(self.detector.baseline_progress, 3),
            "calibrated": bool(frame.calibrated),
            "overrange": bool(self.overrange),
            "f_hz": _round_list(f_out, None),
            "p_dbm": _round_list(r_out[0], 1),
            "ref_dbm": _round_list(r_out[1], 1) if has_ref else None,
            "band_hz": band,
            "kind": None if measured is None else measured.kind,
            "excess_db": None if measured is None else _finite_round(measured.excess_db, 1),
            "signature": None if measured is None else measured.signature,  # "dji_video" or None
            "emitters": [_emitter_json(e) for e in self.detector.last_emitters[:MAX_EMITTERS]],
            "bin_hz": _finite_round(bin_hz, None),
            "rbw_hz": _finite_round(frame.rbw_hz, None),
            "sweep_hz": _finite_round(self._rate(), 2),
            "grid_bands_hz": grid_bands,
            "listen_hz": listen_json,
            "locked_band_hz": locked_json,
            "control_port": self.control_port,
            "full_spectrum": bool(self._full_spectrum),
            "full_spectrum_supported": full_bounds is not None,
            "receiver_bounds_hz": None if full_bounds is None else [round(full_bounds[0]), round(full_bounds[1])],
        }

    def _fill_display(self, power: np.ndarray) -> np.ndarray:
        """Missing bins (outside the RSA focus while band-locked) keep their last known value."""
        prev = self._display
        if prev is not None and prev.shape == power.shape:
            power = np.where(np.isfinite(power), power, prev)
        self._display = power
        return power

    def focus_band(self) -> tuple[float, float] | None:
        """Band the receiver should focus on (detector band lock), None for a full sweep."""
        return self.detector.locked_band_hz

    def listen_bands(self) -> Bands | None:
        """User-selected listening bands (None: every band of the grid)."""
        return self.detector.listen_hz

    def set_listen(self, bands_hz: Bands | None) -> None:
        """Apply a bounded listening selection to the detector (None = all bands)."""
        if bands_hz is None:
            bounded: Bands | None = None
        else:
            clamped: list[tuple[float, float]] = []
            for lo, hi in bands_hz:
                lo_f, hi_f = float(lo), float(hi)
                if not (math.isfinite(lo_f) and math.isfinite(hi_f)) or hi_f <= lo_f:
                    return
                for b_lo, b_hi in self._grid_bounds:
                    c_lo, c_hi = max(lo_f, b_lo), min(hi_f, b_hi)
                    if c_hi > c_lo:
                        clamped.append((c_lo, c_hi))
            if not clamped:
                return
            bounded = tuple(sorted(clamped))
        if bounded == self.detector.listen_hz:
            return
        self.detector.set_listen(bounded)
        self.last_det = None
        if bounded is None:
            self.log("Écoute : toutes les bandes")
        else:
            desc = ", ".join(f"{_fr(lo / 1e6, 1)}–{_fr(hi / 1e6, 1)} MHz" for lo, hi in bounded)
            self.log(f"Écoute restreinte : {desc}")

    def active_bands(self) -> Bands:
        """Current receiver grid bands (startup bands or full receiver spectrum)."""
        return self._active_bands

    def set_full_spectrum(self, enabled: bool) -> None:
        """Switch live between startup/default bands and the full receiver spectrum."""
        full_span = _receiver_full_bounds(self.backend)
        if full_span is None:
            return
        want = bool(enabled)
        new_bands: Bands = (full_span,) if want else self._base_bands
        if new_bands == self._active_bands:
            return
        if self.detector.state == "armed" and self.detector.reference is not None:
            self._saved_refs[self._active_bands] = self.detector.reference
        self._active_bands = new_bands
        self._full_spectrum = want
        self._grid_bounds = new_bands
        win_s = max(self._base_cfg.window_s, 2.0) if want else self._base_cfg.window_s
        cfg = dataclasses.replace(self._base_cfg, window_s=win_s)
        cached = self._saved_refs.get(new_bands)
        if cached is not None:
            self.detector = Detector(cfg, cached)
            self.loaded_ref = True
            self.ref_saved = True
        else:
            self.detector = Detector(cfg, None)
            self.loaded_ref = False
            self.ref_saved = False
        self.last_det = None
        self._display = None
        self._recent.clear()
        self._eval_t = None
        self._slow_warn_t = None
        self._stretch_logged = False
        if self.recorder is not None and self.args.record is not None:
            from pf.spectrum.replay import FrameRecorder

            try:
                self.recorder.close()
            except (OSError, ValueError) as exc:
                self.log(f"Attention : enregistrement précédent non écrit : {exc}")
            self._record_part += 1
            base = self.args.record
            next_path = base.with_name(f"{base.stem}-part{self._record_part}{base.suffix}")
            self.recorder = FrameRecorder(next_path, meta={"backend": self.backend, **self.source_meta})
            self.log(f"Nouvel enregistrement des spectres : {next_path}")
        if want:
            lo_mhz, hi_mhz = full_span[0] / 1e6, full_span[1] / 1e6
            self.log(f"Mode plein spectre activé ({_fr(lo_mhz, 3)}–{_fr(hi_mhz, 0)} MHz)")
        else:
            desc = ", ".join(f"{_fr(lo / 1e6, 0)}–{_fr(hi / 1e6, 0)} MHz" for lo, hi in new_bands)
            self.log(f"Retour aux bandes par défaut ({desc})")

    def relearn(self) -> None:
        """Forget the reference and learn a new one (--baseline s, no drone on).

        The new reference is written to --save-ref, else over the --ref file it replaces, so the
        next start loads it (run_live.sh starts with --ref once a reference exists).
        """
        self.detector.relearn()
        self.relearned = True
        self.loaded_ref = False
        self.ref_saved = False
        self.last_det = None
        self.log(f"Nouvel apprentissage de la référence ({_fr(self.args.baseline, 0)} s) : drone éteint")

    def _ref_target(self) -> Any:
        """File the learned reference goes to: --save-ref, else the --ref it replaced (relearn)."""
        if self._full_spectrum and self._active_bands != tuple(self.args.bands):
            return None  # do not overwrite the normal-bands reference on disk when toggled from the GUI
        if self.args.save_ref is not None:
            return self.args.save_ref
        return self.args.ref if self.relearned else None

    def handle_control(self, cmd: dict) -> None:
        """Process one local UDP control command from pf-fusion."""
        if cmd.get("cmd") == "relearn":
            self.relearn()
            return
        if cmd.get("cmd") == "set_full_spectrum":
            self.set_full_spectrum(bool(cmd.get("enabled")))
            return
        if cmd.get("cmd") != "set_listen":
            return
        raw = cmd.get("bands_hz")
        if raw is None:
            self.set_listen(None)
            return
        if not isinstance(raw, list):
            return
        pairs: list[tuple[float, float]] = []
        for item in raw:
            if not isinstance(item, list) or len(item) != 2:
                return
            try:
                lo, hi = float(item[0]), float(item[1])
            except (TypeError, ValueError):
                return
            if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
                return
            pairs.append((lo, hi))
        self.set_listen(tuple(pairs) if pairs else None)

    def _status_line(self, msg: RsaMsg) -> None:
        if self.detector.state == "baseline":
            elapsed = self.detector.baseline_progress * self.args.baseline
            status: Any = ("baseline", int(elapsed + _EPS_T))
            text = f"Référence : {status[1]}/{_fr(self.args.baseline, 0)} s"
        elif msg.detected and msg.f_center_hz is not None:
            status = "drone"
            rng = "?" if msg.range_m is None else f"{msg.range_m:.0f}"
            text = (
                f"DRONE {_fr(msg.f_center_hz / 1e6)} MHz, {_fr((msg.bw_hz or 0.0) / 1e6)} MHz, "
                f"{_fr(msg.p_dbm or 0.0)} dBm, ≈ {rng} m"
            )
        elif msg.detected:
            return  # release delay without measurements: keep the previous line
        else:
            status = "ras"
            text = "RAS"
        if status != self.status:
            self.status = status
            self.log(text)

    def close(self) -> None:
        if self.recorder is not None:
            try:
                self.recorder.close()
                self.log(f"Spectres enregistrés : {self.args.record}")
            except (OSError, ValueError) as exc:
                self.log(f"Attention : enregistrement {self.args.record} non écrit : {exc}")
            self.recorder = None


# --------------------------------------------------------------------------- sources


def _make_rsa_device(args: argparse.Namespace) -> Any:
    from pf.spectrum.rsa import FakeRsaDevice, TekRsaDevice

    if args.fake_rsa:
        from pf.cli.rsa_check import FAKE_EMITTERS

        return FakeRsaDevice(FAKE_EMITTERS, seed=args.seed)
    return TekRsaDevice(args.rsa_lib_dir)


def _sim_frames(
    args: argparse.Namespace, clock: Callable[[], float], sleep: Callable[[float], None]
) -> Iterator[tuple[SpectrumFrame, bool]]:
    """Sim frames as (frame, send). Realtime pacing is done here, on Unix frame time.

    With a past `--t0` (synchronised demo), frames already elapsed are fed to the detector
    as fast as possible but not sent, like pf-sim skips elapsed events.
    """
    from pf.spectrum.sim import SimSource

    t0 = clock() if args.t0 is None else args.t0
    src = SimSource(
        SCENARIOS[args.scenario], seed=args.seed, realtime=False, t0=t0, loop=getattr(args, "loop", False)
    )
    try:
        for frame in src.frames():
            if args.no_realtime:
                yield frame, True
                continue
            now = clock()
            if frame.t > now:
                sleep(frame.t - now)
                yield frame, True
            else:
                yield frame, frame.t >= now - LATE_TOLERANCE_S
    finally:
        src.close()


# --------------------------------------------------------------------------- run


def _stderr(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def run(
    args: argparse.Namespace,
    sink: list | None = None,
    telemetry_sink: list | None = None,
    *,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    device_factory: Callable[[], Any] | None = None,
    log: Callable[[str], None] | None = None,
) -> int:
    """Run pf-detect. Returns the exit code (0 ok, 2 source failure).

    With `sink` (a list), `RsaMsg` objects are appended instead of sent over UDP; telemetry
    dicts go to `telemetry_sink` if given, else are dropped (never UDP when `sink` is set).
    `device_factory` builds a new RSA device for each (re)connection (tests); `sleep` is used
    for the 2 s reconnection wait and the sim realtime pacing; `clock` gives the sim origin and
    the RSA frame timestamps.
    """
    if log is None:
        log = _stderr

    contract = telemetry = None
    if sink is None:
        contract = UdpSender(args.host, args.port)
        emit_msg: Callable[[RsaMsg], None] = contract.send
    else:
        emit_msg = sink.append
    emit_tel: Callable[[dict], None] | None
    if telemetry_sink is not None:
        emit_tel = telemetry_sink.append
    elif sink is None:
        telemetry = UdpSender(args.telemetry_host, args.telemetry_port)
        emit_tel = telemetry.send_raw
    else:
        emit_tel = None

    ctrl: _ControlReceiver | None = None
    ctrl_port_req = getattr(args, "control_port", 0)
    if sink is None and ctrl_port_req >= 0:
        try:
            ctrl = _ControlReceiver(ctrl_port_req)
        except OSError as exc:
            log(f"Attention : port de contrôle {ctrl_port_req} indisponible ({exc}) : sélection de bande désactivée")

    pipe: Pipeline | None = None
    try:
        pipe = Pipeline(args, emit_msg, emit_tel, log, clock, control_port=None if ctrl is None else ctrl.port)
        if args.source == "rsa":
            return _run_rsa(args, pipe, sleep, device_factory, log, ctrl=ctrl)
        return _run_simple(args, pipe, clock, sleep, ctrl=ctrl)
    except SourceError as exc:
        log(f"ÉCHEC : {exc}")
        return 2
    except KeyboardInterrupt:
        return 0
    finally:
        if pipe is not None:
            pipe.close()
        for s in (contract, telemetry, ctrl):
            if s is not None:
                s.close()


def _poll_control(ctrl: _ControlReceiver | None, pipe: Pipeline) -> None:
    if ctrl is None:
        return
    for cmd in ctrl.poll():
        pipe.handle_control(cmd)


def _feed(
    pipe: Pipeline,
    frames: Iterator[tuple[SpectrumFrame, bool]],
    bands: Bands,
    *,
    ctrl: _ControlReceiver | None = None,
) -> bool:
    """Push frames until exhausted or --max-seconds. Returns True if stopped by --max-seconds."""
    cache: dict = {}
    for frame, send in frames:
        _poll_control(ctrl, pipe)
        if bands != BANDS_HZ and pipe.backend in ("sim", "replay"):
            frame = _restrict(frame, bands, cache)
        if pipe.expired(float(frame.t)):
            return True
        pipe.push(frame, send=send)
    return False


def _run_simple(
    args: argparse.Namespace,
    pipe: Pipeline,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    *,
    ctrl: _ControlReceiver | None = None,
) -> int:
    bands: Bands = tuple(args.bands)
    if args.source == "sim":
        pipe.set_source("sim", {"scenario": args.scenario, "seed": args.seed})
        _feed(pipe, _sim_frames(args, clock, sleep), bands, ctrl=ctrl)
        return 0

    if args.source == "replay":
        from pf.spectrum.replay import ReplaySource

        if args.replay_file is None:
            raise SourceError("--source replay demande --replay-file FICHIER.npz")
        try:
            src: Any = ReplaySource(args.replay_file, realtime=not args.no_realtime)
        except (OSError, ValueError, KeyError) as exc:
            raise SourceError(f"enregistrement illisible {args.replay_file} : {exc}") from exc
        meta = {k: v for k, v in src.meta.items() if k not in ("bin_hz", "rbw_hz", "calibrated")}
        meta["recorded_backend"] = meta.pop("backend", "unknown")
        pipe.set_source("replay", meta)
        try:
            _feed(pipe, ((f, True) for f in src.frames()), bands, ctrl=ctrl)
        finally:
            src.close()
        return 0

    # hackrf
    from pf.spectrum.hackrf import HackrfError, HackrfSweepSource

    while True:
        cur_bands = pipe.active_bands()
        src = HackrfSweepSource(bands_hz=cur_bands)
        pipe.set_source("hackrf", src.meta)
        restarted = False
        try:
            for frame in src.frames():
                _poll_control(ctrl, pipe)
                if pipe.active_bands() != cur_bands:
                    restarted = True
                    break
                if pipe.expired(float(frame.t)):
                    return 0
                pipe.push(frame, send=True)
        except HackrfError as exc:
            raise SourceError(str(exc)) from exc
        finally:
            src.close()
        if not restarted:
            return 0


def _run_rsa(
    args: argparse.Namespace,
    pipe: Pipeline,
    sleep: Callable[[float], None],
    device_factory: Callable[[], Any] | None,
    log: Callable[[str], None],
    *,
    ctrl: _ControlReceiver | None = None,
) -> int:
    from pf.spectrum.rsa import RsaError, RsaFatalError, RsaSource

    factory = device_factory if device_factory is not None else (lambda: _make_rsa_device(args))
    failures = 0
    while True:
        source: Any = None
        try:
            cur_bands = pipe.active_bands()
            source = RsaSource(
                factory(), bands_hz=cur_bands, ref_level_dbm=args.ref_level, clock=pipe.clock
            )
            info = ", ".join(f"{k}={v}" for k, v in source.info.items())
            log(f"RSA connecté : {info}")
            pipe.set_source("rsa", {"ref_level_dbm": args.ref_level, "fake": bool(args.fake_rsa)})
            listen: Bands | None = _apply_listen(source, pipe.listen_bands(), None, log)
            focus: tuple[float, float] | None = None
            for frame in source.frames():
                failures = 0
                _poll_control(ctrl, pipe)
                if pipe.active_bands() != cur_bands:
                    cur_bands = pipe.active_bands()
                    source.set_bands(cur_bands)
                    listen = _apply_listen(source, pipe.listen_bands(), None, log)
                    focus = None
                    continue  # drop frame from the previous grid; next sweep uses the new bands
                listen = _apply_listen(source, pipe.listen_bands(), listen, log)
                if pipe.expired(float(frame.t)):
                    return 0
                pipe.push(frame)
                focus = _apply_focus(source, pipe.focus_band(), focus, log)
            return 0
        except RsaFatalError as exc:
            log(f"ÉCHEC : RSA inutilisable, erreur permanente (pas de nouvelle tentative) : {exc}")
            return 2
        except RsaError as exc:
            failures += 1
            log(f"Erreur RSA : {exc}")
            if failures > RECONNECT_ATTEMPTS:
                log(
                    f"ÉCHEC : RSA injoignable après {RECONNECT_ATTEMPTS} tentatives. "
                    "Vérifier le câble USB et lancer pf-rsa-check (runbook §10.2)."
                )
                return 2
            log(f"Reconnexion dans {RECONNECT_WAIT_S:.0f} s (tentative {failures}/{RECONNECT_ATTEMPTS})…")
            sleep(RECONNECT_WAIT_S)
        finally:
            if source is not None:
                with contextlib.suppress(Exception):
                    source.close()


def _apply_listen(
    source: Any,
    bands: Bands | None,
    current: Bands | None,
    log: Callable[[str], None],
) -> Bands | None:
    """Pass the user's listening selection to the source if it changed (and the source supports it)."""
    set_listen = getattr(source, "set_listen", None)
    if bands == current or set_listen is None:
        return bands
    set_listen(bands)
    segs = getattr(source, "listen_segments", None)
    n_plan = len(getattr(source, "plan", ()))
    if segs is None:
        log("Balayage récepteur : complet")
    else:
        log(f"Balayage récepteur : {len(segs)} segment(s) sur {n_plan}")
    return bands


def _apply_focus(
    source: Any,
    band: tuple[float, float] | None,
    current: tuple[float, float] | None,
    log: Callable[[str], None],
) -> tuple[float, float] | None:
    """Pass the detector's locked band to the source if it changed (and the source can focus)."""
    set_focus = getattr(source, "set_focus", None)
    if band == current or set_focus is None:
        return band
    set_focus(band)
    if band is None:
        log("Verrou de bande relâché : balayage complet")
    else:
        segs = getattr(source, "focus_segments", None)
        n_plan = len(getattr(source, "plan", ()))
        where = f" ({len(segs)} segment(s) sur {n_plan}, balayage complet 1 fois sur 5)" if segs else ""
        log(f"Verrou de bande : {_fr(band[0] / 1e6)}–{_fr(band[1] / 1e6)} MHz{where}")
    return band


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.baseline <= 0 and args.ref is None:
        print("ÉCHEC : --baseline doit être > 0 (ou donner --ref)", file=sys.stderr)
        return 2
    from pf.cli.sim import install_stop_handlers

    install_stop_handlers()
    try:
        return run(args)
    except KeyboardInterrupt:  # second signal during clean-up
        return 0


if __name__ == "__main__":
    sys.exit(main())
