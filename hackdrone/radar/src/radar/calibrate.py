"""Range calibration (spec §6.11): `radar calibrate --true-range R`.

Someone stands at the given distance and waves a metal plate back and forth. The median of the
published ranges gives the constant bias left by fixed clutter (reference phase shift):
range_offset_m = true_range − median (added to the existing offset), written to radar_calib.json.
"""

from __future__ import annotations

import argparse
import math
import sys

import numpy as np

from radar.channelizer import Channelizer
from radar.config import CALIB_FILENAME, RadarConfig, add_common_args, config_from_args
from radar.diag import merge_calib
from radar.doppler import DopplerProcessor
from radar.sim import Target
from radar.sources import SimSource, add_source_args, make_source
from radar.types import Detection

MIN_FRAMES = 20
DEFAULT_V_MIN = 0.5
# simulated plate: back and forth around the true range
PLATE_SPEED_MPS = 1.5
PLATE_LEG_S = 1.5
PLATE_RCS_M2 = 0.1


def plate_targets(true_range_m: float, duration_s: float, speed: float = PLATE_SPEED_MPS,
                  leg_s: float = PLATE_LEG_S, rcs_m2: float = PLATE_RCS_M2) -> list[Target]:
    """Piecewise targets oscillating around `true_range_m` (mean range = true range)."""
    half = 0.5 * speed * leg_s
    targets: list[Target] = []
    n_legs = int(math.ceil(duration_s / leg_s)) + 1
    for i in range(n_legs):
        t0 = i * leg_s
        if i % 2 == 0:
            targets.append(Target(true_range_m + half, -speed, rcs_m2=rcs_m2, t_start=t0, t_end=t0 + leg_s))
        else:
            targets.append(Target(true_range_m - half, +speed, rcs_m2=rcs_m2, t_start=t0, t_end=t0 + leg_s))
    return targets


def _local_pipeline(cfg: RadarConfig, source, sinks, max_seconds: float) -> None:
    """Minimal channelizer -> framing -> Doppler loop (used when radar.pipeline is unavailable)."""
    ch = Channelizer(cfg)
    dp = DopplerProcessor(cfg)
    unit = cfg.rx_sample_rate // cfg.slow_rate
    max_samples = int(round(max_seconds * cfg.slow_rate)) * unit
    K = cfg.n_tones
    z_buf = np.zeros((K, 0), dtype=np.complex64)
    l_buf = np.zeros((K, 0), dtype=bool)
    c_buf = np.zeros(0)
    start = 0  # slow index of z_buf[:, 0]
    done = 0
    level: tuple[float, ...] = ()
    offs: tuple[float, ...] = ()
    while done < max_samples:
        x = source.read(min(cfg.chunk_samples, max_samples - done))
        if x is None or len(x) == 0:
            break
        x = x[: (len(x) // unit) * unit]
        if len(x) == 0:
            break
        done += len(x)
        o = ch.process(x)
        level, offs = o.level_dbfs, o.freq_offset_hz
        z_buf = np.concatenate([z_buf, o.z], axis=1)
        l_buf = np.concatenate([l_buf, o.locked], axis=1)
        c_buf = np.concatenate([c_buf, np.full(o.z.shape[1], o.clip_fraction)])
        while z_buf.shape[1] >= cfg.frame_len:
            t = (start + cfg.frame_len / 2.0) / cfg.slow_rate
            det = dp.process_frame(
                z_buf[:, : cfg.frame_len], t,
                locked=bool(l_buf[:, : cfg.frame_len].all()),
                clip_fraction=float(c_buf[: cfg.frame_len].max()),
                direct_dbfs=level, freq_offset_hz=offs,
            )
            for s in sinks:
                s(det)
            z_buf, l_buf, c_buf = z_buf[:, cfg.hop:], l_buf[:, cfg.hop:], c_buf[cfg.hop:]
            start += cfg.hop


def collect_ranges(cfg: RadarConfig, source, seconds: float) -> tuple[list[float], int]:
    """Runs the processing chain for `seconds` and returns (published ranges, number of frames)."""
    ranges: list[float] = []
    frames = [0]

    def sink(det: Detection) -> None:
        frames[0] += 1
        if det.detected and det.range_m is not None and math.isfinite(det.range_m):
            ranges.append(float(det.range_m))

    try:
        from radar.pipeline import run_pipeline
    except ModuleNotFoundError as e:
        if e.name != "radar.pipeline":
            raise
        _local_pipeline(cfg, source, [sink], seconds)
    else:
        run_pipeline(cfg, source, [sink], max_seconds=seconds, t0=0.0)
    return ranges, frames[0]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="radar calibrate",
        description="Calibre le biais de distance : une personne se tient à la distance indiquée et agite "
        "d'avant en arrière une plaque métallique. Écrit range_offset_m dans radar_calib.json.",
    )
    ap.add_argument("--true-range", type=float, required=True, help="distance réelle de la plaque (m)")
    ap.add_argument("--seconds", type=float, default=20.0, help="durée de la mesure en s (défaut 20)")
    ap.add_argument("--no-realtime", dest="realtime", action="store_false", default=None,
                    help="source sim : calcule au plus vite au lieu du temps réel")
    ap.add_argument("--sim-bias", type=float, default=0.0, metavar="M",
                    help="source sim (tests) : ajoute un biais de M mètres aux distances mesurées")
    add_source_args(ap)
    ap.set_defaults(scenario=None)
    add_common_args(ap)
    args = ap.parse_args(argv)
    if args.true_range <= 0 or args.seconds <= 0:
        print("radar calibrate : --true-range et --seconds doivent être > 0", file=sys.stderr)
        return 2
    if args.v_min is None:
        args.v_min = DEFAULT_V_MIN
    if args.sim_bias and args.source != "sim":
        print("radar calibrate : --sim-bias n'a de sens qu'avec --source sim", file=sys.stderr)
        return 2
    try:
        cfg = config_from_args(args)
        cfg.validate()
    except ValueError as e:
        print(f"radar calibrate : {e}", file=sys.stderr)
        return 2
    except OSError as e:
        name = getattr(e, "filename", None)
        reason = e.strerror or str(e)
        print(f"radar calibrate : fichier de configuration illisible : {name + ' : ' if name else ''}{reason}",
              file=sys.stderr)
        return 2

    existing = float(cfg.range_offset_m)
    # processing config: the simulated bias shifts the measured ranges like fixed clutter would
    proc_cfg = cfg.replace(range_offset_m=existing + args.sim_bias) if args.sim_bias else cfg
    try:
        if args.source == "sim" and args.scenario is None:
            realtime = True if args.realtime is None else bool(args.realtime)
            source = SimSource(cfg, "approach", seed=args.seed, realtime=realtime,
                               targets=plate_targets(args.true_range, args.seconds))
        else:
            if args.scenario is None:
                args.scenario = "approach"
            if args.source == "sim":
                print(f"avertissement : la cible du scénario {args.scenario!r} ne reste pas à "
                      f"{args.true_range:g} m ; sans --scenario, la source sim simule une plaque agitée à cette distance",
                      file=sys.stderr)
            source = make_source(cfg, args)
    except (ValueError, RuntimeError) as e:
        print(f"radar calibrate : {e}", file=sys.stderr)
        return 2

    print(f"Calibration : plaque à {args.true_range:g} m, mesure pendant {args.seconds:g} s "
          f"(v_min {cfg.v_min_mps:g} m/s, décalage actuel {existing:+.2f} m)…", flush=True)
    try:
        ranges, frames = collect_ranges(proc_cfg, source, args.seconds)
    except RuntimeError as e:
        print(f"radar calibrate : {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("radar calibrate : interrompu, rien n'est écrit", file=sys.stderr)
        return 1
    finally:
        source.close()

    n = len(ranges)
    if n < MIN_FRAMES:
        print(f"ÉCHEC : seulement {n} trame(s) avec distance sur {frames} (il en faut au moins {MIN_FRAMES}). "
              "Rien n'est écrit. Vérifier que la plaque bouge assez vite (au moins "
              f"{cfg.v_min_mps:g} m/s), qu'elle est assez grande et proche, que `radar check` passe, "
              "ou allonger --seconds.")
        return 1
    r = np.asarray(ranges)
    median = float(np.median(r))
    std = float(np.std(r))
    offset = existing + (args.true_range - median)
    merge_calib({"range_offset_m": round(offset, 3)})
    print(f"{n} trames avec distance sur {frames} : médiane {median:.2f} m, écart-type {std:.2f} m")
    print(f"Biais mesuré : {median - args.true_range:+.2f} m → range_offset_m = {offset:+.2f} m "
          f"(ancien {existing:+.2f} m), écrit dans {CALIB_FILENAME}")
    if std > 3.0:
        print("Attention : dispersion élevée ; refaire la mesure plus près ou avec une plaque plus grande.")
    return 0
