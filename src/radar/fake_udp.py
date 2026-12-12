"""`radar fake`: emit §4-compliant radar messages from scenario kinematics (no signal processing)."""

from __future__ import annotations

import argparse
import math
import sys
import time

import numpy as np

from radar.config import C, RadarConfig, add_common_args, config_from_args
from radar.listen import silence_stdout
from radar.messages import UdpSender, detection_to_message, encode
from radar.types import Detection

SCENARIOS = ("approach", "recede", "flyby", "hover", "empty")

R_FAR_M = 45.0
R_NEAR_M = 6.0
SPEED_MPS = 5.0
HOVER_S = 3.0
HOVER_RANGE_M = 20.0
STATIC_DURATION_S = 10.0

NOISE_FLOOR_DB = 4.0  # peak SNR of a noise-only frame
SNR_JITTER_DB = 1.0
TONE_SNR_JITTER_DB = 1.5
DOPPLER_JITTER_HZ = 0.5


def scenario_duration(name: str) -> float:
    leg = (R_FAR_M - R_NEAR_M) / SPEED_MPS
    return {
        "approach": leg,
        "recede": leg,
        "flyby": 2 * leg + HOVER_S,
        "hover": STATIC_DURATION_S,
        "empty": STATIC_DURATION_S,
    }[name]


def kinematics(name: str, t: float) -> tuple[float | None, float]:
    """Return (range_m or None if no target, v_radial_mps) at scenario time t (clamped to the end)."""
    leg = (R_FAR_M - R_NEAR_M) / SPEED_MPS
    t = max(0.0, min(t, scenario_duration(name)))
    if name == "approach":
        return R_FAR_M - SPEED_MPS * t, (-SPEED_MPS if t < leg else 0.0)
    if name == "recede":
        return R_NEAR_M + SPEED_MPS * t, (SPEED_MPS if t < leg else 0.0)
    if name == "flyby":
        if t < leg:
            return R_FAR_M - SPEED_MPS * t, -SPEED_MPS
        if t < leg + HOVER_S:
            return R_NEAR_M, 0.0
        tt = t - leg - HOVER_S
        return R_NEAR_M + SPEED_MPS * tt, (SPEED_MPS if tt < leg else 0.0)
    if name == "hover":
        return HOVER_RANGE_M, 0.0
    if name == "empty":
        return None, 0.0
    raise ValueError(f"scénario inconnu : {name!r}")


def snr_model_db(range_m: float) -> float:
    """Local stand-in for link.py: 16 dB at 22 m, -40 dB/decade."""
    return 16.0 + 40.0 * math.log10(22.0 / max(range_m, 0.5))


def range_sigma_m(cfg: RadarConfig, snr1_db: float, snr2_db: float) -> float:
    """§3.3: σ_R = c/(4πΔf)·sqrt(1/(2·SNR1) + 1/(2·SNR2))."""
    s1, s2 = 10 ** (snr1_db / 10), 10 ** (snr2_db / 10)
    return C / (4 * math.pi * cfg.delta_f_hz) * math.sqrt(1 / (2 * s1) + 1 / (2 * s2))


def fake_detection(cfg: RadarConfig, scenario: str, t_scen: float, t_unix: float, rng: np.random.Generator) -> Detection:
    r_true, v_true = kinematics(scenario, t_scen)
    moving = r_true is not None and abs(v_true) >= cfg.v_min_mps
    # A target that does not move gives no Doppler line: the peak is then just noise.
    base = snr_model_db(r_true) if r_true is not None and moving else NOISE_FLOOR_DB
    snr = float(base + rng.normal(0.0, SNR_JITTER_DB))
    if r_true is None or not moving or snr < cfg.detect_snr_db:
        return Detection(t=t_unix, detected=False, doppler_hz=0.0, v_radial_mps=0.0, snr_db=snr,
                         range_m=None, range_sigma_m=None, reason="below_threshold")
    lam = cfg.wavelength_m
    doppler = -2.0 * v_true / lam + rng.normal(0.0, DOPPLER_JITTER_HZ)
    v_rad = -doppler * lam / 2.0
    range_m = sigma = None
    if cfg.n_tones >= 2:
        tone_snr = [snr + rng.normal(0.0, TONE_SNR_JITTER_DB) for _ in range(2)]
        if min(tone_snr) >= cfg.range_min_snr_db:
            sigma = range_sigma_m(cfg, tone_snr[0], tone_snr[1])
            range_m = max(0.0, r_true + rng.normal(0.0, sigma))
    return Detection(t=t_unix, detected=True, doppler_hz=doppler, v_radial_mps=v_rad, snr_db=snr,
                     range_m=range_m, range_sigma_m=sigma, sign_source="mt")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="radar fake", description="Émet des messages radar simulés en UDP (contrat §4).")
    p.add_argument("--scenario", choices=SCENARIOS, default="flyby", help="scénario cinématique (défaut : flyby)")
    p.add_argument("--duration", type=float, default=None, metavar="S",
                   help="durée d'émission en s (défaut : durée du scénario ; infini avec --loop)")
    p.add_argument("--loop", action="store_true", help="rejoue le scénario en boucle")
    p.add_argument("--rate", type=float, default=7.8, help="messages par seconde (défaut : 7.8)")
    p.add_argument("--seed", type=int, default=None, help="graine du bruit")
    p.add_argument("--stdout", action="store_true", help="écrit aussi chaque ligne sur la sortie standard")
    p.add_argument("--no-realtime", action="store_true", help="émet sans attendre (horodatage avancé de 1/rate)")
    add_common_args(p)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg = config_from_args(args)
        cfg.validate()
    except (ValueError, OSError) as e:
        print(f"radar fake : {e}", file=sys.stderr)
        return 2
    if args.rate <= 0:
        print("radar fake : --rate doit être > 0", file=sys.stderr)
        return 2
    scen_len = scenario_duration(args.scenario)
    total = args.duration if args.duration is not None else (math.inf if args.loop else scen_len)
    n_total = math.inf if math.isinf(total) else max(0, int(math.floor(total * args.rate + 1e-9)))
    rng = np.random.default_rng(args.seed)
    period = 1.0 / args.rate
    sender = UdpSender(cfg.udp_host, cfg.udp_port)
    print(
        f"radar fake : scénario {args.scenario}, {args.rate:g} msg/s vers {cfg.udp_host}:{cfg.udp_port}",
        file=sys.stderr,
    )
    t0 = time.time()
    t0_mono = time.monotonic()  # pacing clock: immune to wall-clock steps (chrony, date -s)
    i = 0
    try:
        while i < n_total:
            t_elapsed = i * period
            if args.no_realtime:
                t_unix = t0 + t_elapsed
            else:
                delay = t0_mono + t_elapsed - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                t_unix = time.time()
            t_scen = t_elapsed % scen_len if args.loop and scen_len > 0 else t_elapsed
            msg = detection_to_message(fake_detection(cfg, args.scenario, t_scen, t_unix, rng))
            sender.send(msg)
            if args.stdout:
                sys.stdout.write(encode(msg).decode("utf-8"))
                sys.stdout.flush()
            i += 1
    except KeyboardInterrupt:
        pass
    except BrokenPipeError:  # e.g. `radar fake --stdout | head -1`
        silence_stdout()
    finally:
        sender.close()
    print(f"radar fake : {i} message(s) émis, {sender.errors} erreur(s) réseau", file=sys.stderr)
    return 0
