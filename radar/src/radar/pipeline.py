"""Real-time chain (spec §6.9): source -> Channelizer -> frames -> DopplerProcessor -> sinks.

`radar run` and `radar replay` live here.
"""

from __future__ import annotations

import argparse
import math
import signal
import sys
import time
from pathlib import Path
from typing import Callable, Iterable, TextIO

import numpy as np

from radar.channelizer import Channelizer
from radar.config import RadarConfig, _CLI_FIELDS, add_common_args, config_from_args
from radar.doppler import DopplerProcessor
from radar.messages import UdpSender, detection_to_message
from radar.tracker import MOfNConfirmer, parse_confirm
from radar.types import Detection, IQSource

Sink = Callable[[Detection], None]


# ---- framing: slow time -> frames --------------------------------------------------

class Framer:
    """Sliding (K, ·) buffer of slow-time samples; one frame every `hop` samples.

    Frames start at global slow indices that are multiples of `hop`, so a replay of a
    recording starting at `start_index` produces exactly the same frames as the live run.
    The frame time is `t0 + (start + frame_len/2) / slow_rate`.
    """

    def __init__(self, cfg: RadarConfig, processor: DopplerProcessor | None = None,
                 t0: float = 0.0, start_index: int = 0):
        self.cfg = cfg
        self.proc = processor if processor is not None else DopplerProcessor(cfg)
        self.K = cfg.n_tones
        self.L = int(cfg.frame_len)
        self.hop = int(cfg.hop)
        self.slow_rate = float(cfg.slow_rate)
        self.t0 = float(t0)
        self._z = np.zeros((self.K, 0), dtype=np.complex64)
        self._locked = np.zeros((self.K, 0), dtype=bool)
        self._clip = np.zeros(0, dtype=np.float32)
        self._buf_start = int(start_index)  # global index of buffer column 0
        self._next = -(-int(start_index) // self.hop) * self.hop  # next frame start (global)
        self.frames = 0
        self.detections = 0

    @property
    def end_index(self) -> int:
        """Global index one past the last pushed sample."""
        return self._buf_start + self._z.shape[1]

    def push(self, z: np.ndarray, locked: np.ndarray | None = None, clip: float | np.ndarray = 0.0,
             direct_dbfs: tuple[float, ...] = (), freq_offset_hz: tuple[float, ...] = ()) -> list[Detection]:
        n = z.shape[1]
        if locked is None:
            locked = np.ones(z.shape, dtype=bool)
        clip_arr = np.broadcast_to(np.asarray(clip, dtype=np.float32), (n,))
        self._z = np.concatenate([self._z, z.astype(np.complex64, copy=False)], axis=1)
        self._locked = np.concatenate([self._locked, locked.astype(bool, copy=False)], axis=1)
        self._clip = np.concatenate([self._clip, clip_arr])
        out: list[Detection] = []
        while self._next + self.L <= self.end_index:
            a = self._next - self._buf_start
            b = a + self.L
            t = self.t0 + (self._next + self.L / 2.0) / self.slow_rate
            det = self.proc.process_frame(
                self._z[:, a:b], t,
                locked=bool(self._locked[:, a:b].all()),
                clip_fraction=float(self._clip[a:b].max()),
                direct_dbfs=tuple(float(v) for v in direct_dbfs),
                freq_offset_hz=tuple(float(v) for v in freq_offset_hz),
            )
            self.frames += 1
            self.detections += int(det.detected)
            out.append(det)
            self._next += self.hop
        # drop what no future frame needs
        drop = min(self._next, self.end_index) - self._buf_start
        if drop > 0:
            self._z = self._z[:, drop:]
            self._locked = self._locked[:, drop:]
            self._clip = self._clip[drop:]
            self._buf_start += drop
        return out


# ---- sinks ----------------------------------------------------------------------------

class UdpSink:
    """Sends each detection as a §4 message (main target + mirrors)."""

    def __init__(self, cfg: RadarConfig, mirrors: Iterable[tuple[str, int]] = ()):
        self.sender = UdpSender(cfg.udp_host, cfg.udp_port, mirrors=list(mirrors))

    def __call__(self, det: Detection) -> None:
        self.sender.send(detection_to_message(det))

    @property
    def errors(self) -> int:
        return self.sender.errors

    @property
    def sent(self) -> int:
        return self.sender.sent

    def close(self) -> None:
        self.sender.close()


_REASONS = {
    "below_threshold": "sous le seuil",
    "slow_clutter": "fouillis lent",
    "unlocked": "non accroché",
    "clipping": "écrêtage",
    "unconfirmed": "non confirmé",
}


def _fmt_list(vals: tuple[float, ...], fmt: str) -> str:
    return "/".join(format(v, fmt) for v in vals) if vals else "?"


def format_detection(det: Detection) -> str:
    """One human-readable line (French) per frame."""
    if math.isfinite(det.t) and det.t > 1e8:
        lt = time.localtime(det.t)
        ts = time.strftime("%H:%M:%S", lt) + f".{int((det.t % 1) * 1000):03d}"
    else:
        ts = f"{det.t:10.3f}s"
    parts = [ts, "DET" if det.detected else "---", f"SNR {det.snr_db:5.1f} dB"]
    if det.detected:
        parts.append(f"Doppler {det.doppler_hz:+7.1f} Hz")
        parts.append(f"v {det.v_radial_mps:+6.2f} m/s")
        if det.range_m is not None:
            sig = det.range_sigma_m if det.range_sigma_m is not None else 0.0
            parts.append(f"R {det.range_m:6.1f} ± {sig:.1f} m")
        else:
            parts.append("R    --        ")
        parts.append(f"signe {det.sign_source}")
    else:
        parts.append(f"({_REASONS.get(det.reason, det.reason or '-')})")
    parts.append(f"direct {_fmt_list(det.direct_dbfs, '.1f')} dBFS")
    parts.append(f"δf {_fmt_list(det.freq_offset_hz, '+.0f')} Hz")
    return "  ".join(parts)


class ConsoleSink:
    """Prints one line per frame; `quiet=True` prints detections only."""

    def __init__(self, quiet: bool = False, stream: TextIO | None = None):
        self.quiet = quiet
        self.stream = stream

    def __call__(self, det: Detection) -> None:
        if self.quiet and not det.detected:
            return
        stream = self.stream if self.stream is not None else sys.stdout
        print(format_detection(det), file=stream, flush=True)


# ---- live loop ------------------------------------------------------------------------

def _emit(dets: list[Detection], sinks: list[Sink], recorder, confirmer: MOfNConfirmer | None = None) -> None:
    for det in dets:
        if confirmer is not None:
            det = confirmer(det)
        if recorder is not None:
            recorder.write_detection(det)
        for sink in sinks:
            sink(det)


def _stats(framer: Framer | None, blocks: int, seconds: float, sinks: list[Sink],
           wall: float, interrupted: bool) -> dict:
    """`detections` counts raw detections; callers subtract what a confirmer suppressed."""
    return {
        "frames": framer.frames if framer else 0,
        "detections": framer.detections if framer else 0,
        "blocks": blocks,
        "seconds": seconds,
        "udp_errors": int(sum(getattr(s, "errors", 0) for s in sinks)),
        "wall_s": wall,
        "realtime_ratio": seconds / wall if wall > 0 else float("inf"),
        "interrupted": interrupted,
    }


def run_pipeline(cfg: RadarConfig, source: IQSource, sinks: list[Sink], recorder=None,
                 max_seconds: float | None = None, t0: float | None = None,
                 health_check: Callable[[], None] | None = None,
                 confirm: tuple[int, int] | None = None) -> dict:
    """Process `source` until it ends, `max_seconds` of signal are done, or Ctrl-C.

    `t0` (Unix time of the first sample) defaults to the arrival time of the first block
    minus its duration. `health_check` is called before each block and may raise RuntimeError
    (e.g. the transmitter died) to abort the run. `confirm=(M, N)` inserts an M-of-N
    confirmation (bonus B1) between the Doppler processor and the recorder/sinks. Returns
    statistics. Closing the source and sinks is the caller's job.
    """
    confirmer = MOfNConfirmer(*confirm) if confirm is not None else None
    fs = int(getattr(source, "sample_rate", cfg.rx_sample_rate) or cfg.rx_sample_rate)
    if fs != cfg.rx_sample_rate:
        raise ValueError(f"débit de la source {fs} ≠ rx_sample_rate {cfg.rx_sample_rate}")
    unit = fs // cfg.slow_rate
    chunk = cfg.chunk_samples
    max_samples = None if max_seconds is None else int(round(max_seconds * cfg.slow_rate)) * unit
    ch = Channelizer(cfg)
    framer: Framer | None = None
    samples = blocks = 0
    interrupted = False
    wall0 = time.monotonic()
    try:
        while True:
            n = chunk
            if max_samples is not None:
                n = min(n, max_samples - samples)
                if n <= 0:
                    break
            if health_check is not None:
                health_check()
            x = source.read(n)
            if x is None or len(x) == 0:
                break
            if len(x) % unit:
                x = x[: (len(x) // unit) * unit]
                if len(x) == 0:
                    break
            if framer is None:
                if t0 is None:
                    t0 = time.time() - len(x) / fs
                framer = Framer(cfg, t0=t0)
                if recorder is not None:
                    recorder.start(t0)
            if recorder is not None:
                recorder.write_iq(x)
            out = ch.process(x)
            if recorder is not None:
                recorder.write_slow(out.z, out.locked, out.clip_fraction)
            dets = framer.push(out.z, out.locked, out.clip_fraction, out.level_dbfs, out.freq_offset_hz)
            _emit(dets, sinks, recorder, confirmer)
            samples += len(x)
            blocks += 1
    except KeyboardInterrupt:
        interrupted = True
    return _apply_confirm_stats(
        _stats(framer, blocks, samples / fs, sinks, time.monotonic() - wall0, interrupted), confirmer)


def _apply_confirm_stats(st: dict, confirmer: MOfNConfirmer | None) -> dict:
    if confirmer is not None:
        st["detections"] -= confirmer.suppressed
        st["unconfirmed"] = confirmer.suppressed
    return st


# ---- replay of slow time -------------------------------------------------------------

def replay_slow(cfg: RadarConfig, records: list[dict], sinks: list[Sink], realtime: bool = False,
                t0: float | None = None, confirm: tuple[int, int] | None = None) -> dict:
    """Feed recorded slow time (see `recorder.load_slow`) through the same Framer.

    `confirm=(M, N)`: M-of-N confirmation, its history restarts at each discontinuity."""
    confirmer = MOfNConfirmer(*confirm) if confirm is not None else None
    slow_rate = cfg.slow_rate
    proc = DopplerProcessor(cfg)
    framer: Framer | None = None
    step = max(1, int(round(0.1 * slow_rate)))
    total = blocks = 0
    interrupted = False
    wall0 = time.monotonic()
    frames = detections = 0
    try:
        for rec in records:
            if rec.get("slow_rate") not in (None, slow_rate):
                raise ValueError(f"{rec['path']} : slow_rate {rec['slow_rate']} ≠ {slow_rate}")
            z = rec["z"]
            if z.shape[0] != cfg.n_tones:
                raise ValueError(f"{rec['path']} : {z.shape[0]} tons, la configuration en a {cfg.n_tones}")
            index0 = int(rec["index0"])
            if framer is None or framer.end_index != index0:
                if framer is not None:
                    frames += framer.frames
                    detections += framer.detections
                # each discontinuous segment keeps its own time origin (unless the caller forces one)
                if t0 is not None:
                    seg_t0 = t0
                elif rec["t0"] is not None:
                    seg_t0 = rec["t0"] - index0 / slow_rate
                elif framer is None:
                    seg_t0 = time.time()
                else:
                    seg_t0 = framer.t0
                framer = Framer(cfg, proc, t0=seg_t0, start_index=index0)
                if confirmer is not None:
                    confirmer.reset()
            for a in range(0, z.shape[1], step):
                b = min(a + step, z.shape[1])
                dets = framer.push(z[:, a:b], rec["locked"][:, a:b], rec["clip"][a:b])
                _emit(dets, sinks, None, confirmer)
                total += b - a
                blocks += 1
                if realtime:
                    delay = wall0 + total / slow_rate - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
    except KeyboardInterrupt:
        interrupted = True
    st = _stats(framer, blocks, total / slow_rate, sinks, time.monotonic() - wall0, interrupted)
    st["frames"] += frames
    st["detections"] += detections
    return _apply_confirm_stats(st, confirmer)


def find_slow_files(path: Path) -> list[Path]:
    if path.is_dir():
        files = sorted(path.glob("slow_*.npz"))
        if not files:
            raise FileNotFoundError(f"aucun fichier slow_*.npz dans {path}")
        return files
    return [path]


# ---- CLI helpers ----------------------------------------------------------------------

def _host_port(s: str) -> tuple[str, int]:
    host, sep, port = s.rpartition(":")
    try:
        if not sep or not host:
            raise ValueError
        p = int(port)
        if not 0 < p < 65536:
            raise ValueError
    except ValueError:
        raise argparse.ArgumentTypeError(f"HOTE:PORT attendu, reçu {s!r}") from None
    return host, p


def _add_output_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--mirror", type=_host_port, action="append", default=[], metavar="HOTE:PORT",
                   help="copie UDP supplémentaire (répétable)")
    p.add_argument("--quiet", action="store_true", help="n'affiche que les détections")
    p.add_argument("--confirm", type=parse_confirm, default=None, metavar="M/N",
                   help="ne publie une détection que si M des N dernières trames ont un pic à ±15 Hz "
                        "du même Doppler (recommandé : 3/5 ; désactivé par défaut)")


def _print_stats(prog: str, st: dict, recorder=None) -> None:
    msg = (f"{prog} : {st['frames']} trames, {st['detections']} détections, "
           f"{st['seconds']:.1f} s de signal en {st['wall_s']:.1f} s "
           f"(×{st['realtime_ratio']:.1f} temps réel), erreurs UDP {st['udp_errors']}")
    if "unconfirmed" in st:
        msg += f", {st['unconfirmed']} non confirmées"
    if st.get("interrupted"):
        msg += " — interrompu"
    print(msg, file=sys.stderr)
    if recorder is not None:
        print(f"{prog} : enregistrement dans {recorder.path}", file=sys.stderr)


def _close_all(*objs) -> None:
    """Close/stop everything, shielded from a second Ctrl-C (or SIGTERM/SIGHUP)."""
    old = {}
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            old[sig] = signal.signal(sig, signal.SIG_IGN)
        except ValueError:  # not in the main thread
            break
    try:
        _close_each(objs)
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


def _close_each(objs) -> None:
    for o in objs:
        if o is None:
            continue
        try:
            close = getattr(o, "close", None) or getattr(o, "stop", None)
            if close is not None:
                close()
        except Exception as e:  # cleanup must go on
            print(f"radar : erreur à la fermeture de {type(o).__name__} : {e}", file=sys.stderr)


def preflight(cfg: RadarConfig, tx: bool = False) -> None:
    """Checks, before anything starts (and before any RF emission), what `validate()` cannot see
    and the chain would only find out on the first block: Doppler band left empty by --notch,
    channelizer offsets, and with `tx` the HackRF tone buffer length. Raises ValueError."""
    DopplerProcessor(cfg)
    Channelizer(cfg)
    if tx:
        from radar.txgen import tx_buffer_length

        tx_buffer_length(cfg.tx_offsets_hz, cfg.tx_sample_rate)


# ---- radar run ------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    from radar import sources  # lazy: keeps `radar replay` of .npz independent of L6

    p = argparse.ArgumentParser(prog="radar run", description="chaîne temps réel : réception, traitement, sortie UDP")
    sources.add_source_args(p)
    rt = p.add_mutually_exclusive_group()
    rt.add_argument("--realtime", dest="realtime", action="store_true", default=None,
                    help="cadence la source sim/file au temps réel (défaut : oui pour sim, non pour file)")
    rt.add_argument("--no-realtime", dest="realtime", action="store_false", help="lit la source aussi vite que possible")
    p.add_argument("--tx", action="store_true", help="lance aussi l'émission HackRF (accord des organisateurs requis)")
    p.add_argument("--record", action="store_true", help="enregistre temps lent et détections dans runs/")
    p.add_argument("--record-iq", type=float, default=0.0, metavar="S", help="enregistre aussi S s d'IQ brut (max 120)")
    p.add_argument("--runs-dir", default="runs", help="dossier des enregistrements (défaut : runs)")
    p.add_argument("--max-seconds", type=float, default=None, help="s'arrête après S secondes de signal")
    _add_output_args(p)
    add_common_args(p)
    args = p.parse_args(argv)

    try:
        if args.source == "file" and getattr(args, "file", None):
            cfg = _config_for_replay(args, Path(args.file))
        else:
            cfg = config_from_args(args)
        cfg.validate()
        preflight(cfg, tx=args.tx)
    except (ValueError, OSError) as e:
        print(f"radar run : configuration : {e}", file=sys.stderr)
        return 2

    from radar.hackrf_tx import install_stop_signals, restore_signals

    tx = source = recorder = udp = None
    health_check = None
    old_signals = install_stop_signals()  # SIGTERM/SIGHUP = Ctrl-C: the finally below stops the TX
    try:
        if args.tx:
            from radar.hackrf_tx import HackrfTx, print_tx_banner

            allow_amp = bool(args.allow_amp)
            try:
                tx = HackrfTx(cfg, allow_amp=allow_amp)
            except ValueError as e:
                print(f"radar run : {e}", file=sys.stderr)
                return 1
            print_tx_banner(cfg, allow_amp, file=sys.stderr)
            try:
                tx.start()
            except (RuntimeError, OSError, ValueError) as e:
                print(f"radar run : l'émission n'a pas démarré : {e}", file=sys.stderr)
                return 1

            def health_check() -> None:
                if not tx.is_alive():
                    raise RuntimeError(f"l'émission HackRF s'est arrêtée en cours de route, arrêt du radar : "
                                       f"{tx.failure_message()}")
        try:
            source = sources.make_source(cfg, args)
        except (ValueError, RuntimeError, OSError) as e:
            print(f"radar run : source : {e}", file=sys.stderr)
            return 1
        if args.record or args.record_iq > 0:
            from radar.recorder import Recorder
            recorder = Recorder(cfg, args.runs_dir, record_iq_s=args.record_iq)
        udp = UdpSink(cfg, mirrors=args.mirror)
        sinks: list[Sink] = [udp, ConsoleSink(quiet=args.quiet)]
        print(f"radar run : source {args.source}, profil {cfg.profile}, UDP {cfg.udp_host}:{cfg.udp_port}"
              + "".join(f" + {h}:{pt}" for h, pt in args.mirror), file=sys.stderr)
        t0 = getattr(source, "t0", None) if args.source == "file" else None
        try:
            st = run_pipeline(cfg, source, sinks, recorder=recorder, max_seconds=args.max_seconds, t0=t0,
                              health_check=health_check, confirm=args.confirm)
        except (RuntimeError, ValueError) as e:
            print(f"radar run : {e}", file=sys.stderr)
            return 1
        if tx is not None and not tx.is_alive():
            print(f"radar run : attention, l'émission s'est arrêtée : {tx.failure_message()}", file=sys.stderr)
        _print_stats("radar run", st, recorder)
        return 0
    except KeyboardInterrupt:
        print("radar run : interrompu", file=sys.stderr)
        return 0
    finally:
        _close_all(tx, source, recorder, udp)
        restore_signals(old_signals)


# ---- radar replay ---------------------------------------------------------------------

_META_FIELDS = ("profile", "tones_hz", "rx_center_hz", "tx_center_hz")


def _recording_config_dict(path: Path) -> dict | None:
    """Config stored next to a recording: `<file>.cu8.json` (or `<stem>.json`), key "config" or the
    top-level profile/tones/centres (written by `radar sim` and the Recorder); else the run
    directory's `config.json`. None if nothing usable."""
    import json

    def load(f: Path) -> dict | None:
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) else None

    if path.is_file() and path.suffix == ".cu8":
        for cand in (Path(str(path) + ".json"), path.with_suffix(".json")):
            meta = load(cand) if cand.is_file() else None
            if meta is None:
                continue
            if isinstance(meta.get("config"), dict):
                return meta["config"]
            d = {k: meta[k] for k in _META_FIELDS if meta.get(k) is not None}
            if meta.get("sample_rate"):
                d["rx_sample_rate"] = meta["sample_rate"]
            if d:
                return d
    run_dir = path if path.is_dir() else path.parent
    cfg_file = run_dir / "config.json"
    return load(cfg_file) if cfg_file.is_file() else None


def _config_for_replay(args: argparse.Namespace, path: Path) -> RadarConfig:
    """Recording's own config (if any, and no --config/--profile) < CLI options."""
    d = None
    if getattr(args, "config", None) is None and getattr(args, "profile", None) is None:
        d = _recording_config_dict(path)
    if d is None:
        return config_from_args(args)
    from dataclasses import fields
    known = {f.name for f in fields(RadarConfig)}
    base = RadarConfig.from_profile(d.get("profile", "wide")).to_dict()
    base.update({k: v for k, v in d.items() if k in known})
    cfg = RadarConfig.from_dict(base)
    changes = {fld: getattr(args, dest) for dest, fld in _CLI_FIELDS if getattr(args, dest, None) is not None}
    if getattr(args, "allow_amp", None):
        changes["tx_amp_enable"] = True
    return cfg.replace(**changes) if changes else cfg


def main_replay(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="radar replay", description="rejoue un enregistrement (.cu8, slow_*.npz ou dossier runs/…)")
    p.add_argument("path", metavar="CHEMIN", help="fichier .cu8, fichier slow_*.npz ou dossier runs/…")
    rt = p.add_mutually_exclusive_group()
    rt.add_argument("--realtime", dest="realtime", action="store_true", default=False, help="cadence au temps réel")
    rt.add_argument("--no-realtime", dest="realtime", action="store_false", help="aussi vite que possible (défaut)")
    _add_output_args(p)
    add_common_args(p)
    args = p.parse_args(argv)
    path = Path(args.path)
    if not path.exists():
        print(f"radar replay : {path} introuvable", file=sys.stderr)
        return 2
    try:
        cfg = _config_for_replay(args, path)
        cfg.validate()
        preflight(cfg)
    except (ValueError, OSError) as e:
        print(f"radar replay : {e}", file=sys.stderr)
        return 2

    source = udp = None
    try:
        udp = UdpSink(cfg, mirrors=args.mirror)
        sinks: list[Sink] = [udp, ConsoleSink(quiet=args.quiet)]
        if path.suffix == ".cu8":
            from radar.sources import FileSource

            try:
                source = FileSource(path, realtime=args.realtime)
            except (RuntimeError, OSError) as e:
                print(f"radar replay : {e}", file=sys.stderr)
                return 1
            t0 = getattr(source, "t0", None)
            st = run_pipeline(cfg, source, sinks, t0=t0 if t0 is not None else time.time(),
                              confirm=args.confirm)
        else:
            from radar.recorder import load_slow
            try:
                records = load_slow(find_slow_files(path))
            except (OSError, ValueError, KeyError) as e:
                print(f"radar replay : lecture impossible : {e}", file=sys.stderr)
                return 1
            st = replay_slow(cfg, records, sinks, realtime=args.realtime, confirm=args.confirm)
        _print_stats("radar replay", st)
        return 0
    except ValueError as e:
        print(f"radar replay : {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("radar replay : interrompu", file=sys.stderr)
        return 0
    finally:
        _close_all(source, udp)
