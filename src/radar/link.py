"""Link budget: echo-to-direct ratio, detection range, range accuracy (spec §3)."""

from __future__ import annotations

import argparse
import math
import sys

from radar.config import C, add_common_args, config_from_args

DEFAULT_FREQ_HZ = 869.45e6
DEFAULT_FLOOR_DBC = -70.0
BUDGET_COUPLINGS_DB = (-27.0, -30.0, -40.0, -50.0)


def _echo_constant_db(rcs_m2: float, freq_hz: float, gt_dbi: float, gr_dbi: float) -> float:
    """10*log10(Gt*Gr*lambda^2*sigma / (4*pi)^3), i.e. the echo/direct ratio at R = 1 m, C = 0 dB."""
    lam = C / freq_hz
    g = 10.0 ** ((gt_dbi + gr_dbi) / 10.0)
    return 10.0 * math.log10(g * lam * lam * rcs_m2 / (4.0 * math.pi) ** 3)


def echo_to_direct_db(
    range_m: float,
    rcs_m2: float = 0.01,
    coupling_db: float = -40.0,
    freq_hz: float = DEFAULT_FREQ_HZ,
    gt_dbi: float = 2.15,
    gr_dbi: float = 2.15,
) -> float:
    """Echo power relative to the direct (TX->RX leakage) path, in dB."""
    if range_m <= 0:
        raise ValueError("range_m doit être > 0")
    if rcs_m2 <= 0:
        raise ValueError("rcs_m2 doit être > 0")
    return _echo_constant_db(rcs_m2, freq_hz, gt_dbi, gr_dbi) - 40.0 * math.log10(range_m) - coupling_db


def detection_range_m(
    floor_dbc: float = DEFAULT_FLOOR_DBC,
    rcs_m2: float = 0.01,
    coupling_db: float = -40.0,
    freq_hz: float = DEFAULT_FREQ_HZ,
    gt_dbi: float = 2.15,
    gr_dbi: float = 2.15,
) -> float:
    """Range at which echo_to_direct_db(R) == floor_dbc (closed form in R^4)."""
    k = _echo_constant_db(rcs_m2, freq_hz, gt_dbi, gr_dbi) - coupling_db
    return 10.0 ** ((k - floor_dbc) / 40.0)


def range_sigma_m(snr_lo_db: float, snr_hi_db: float, delta_f_hz: float) -> float:
    """sigma_R = c/(4*pi*df) * sqrt(1/(2*snr_lo) + 1/(2*snr_hi)), SNRs in dB (spec §3.3)."""
    if delta_f_hz <= 0:
        return float("inf")
    s_lo = 10.0 ** (snr_lo_db / 10.0)
    s_hi = 10.0 ** (snr_hi_db / 10.0)
    sigma_phi = math.sqrt(1.0 / (2.0 * s_lo) + 1.0 / (2.0 * s_hi))
    return C / (4.0 * math.pi * delta_f_hz) * sigma_phi


def budget_table(
    freq_hz: float,
    floor_dbc: float = DEFAULT_FLOOR_DBC,
    rcs_m2: float = 0.01,
    couplings_db: tuple[float, ...] = BUDGET_COUPLINGS_DB,
) -> list[tuple[float, float, float]]:
    """Rows (coupling_db, detection_range_m, echo_dbc_at_10m)."""
    return [
        (
            c,
            detection_range_m(floor_dbc, rcs_m2=rcs_m2, coupling_db=c, freq_hz=freq_hz),
            echo_to_direct_db(10.0, rcs_m2=rcs_m2, coupling_db=c, freq_hz=freq_hz),
        )
        for c in couplings_db
    ]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="radar budget", description="Bilan de liaison et portée attendue (spec §3).")
    p.add_argument("--floor", type=float, default=DEFAULT_FLOOR_DBC, help="plancher de détection en dBc (défaut −70)")
    p.add_argument("--rcs", type=float, default=0.01, help="surface équivalente radar en m² (défaut 0,01)")
    add_common_args(p)
    args = p.parse_args(argv)
    try:
        cfg = config_from_args(args)
        cfg.validate()
    except (ValueError, OSError) as e:
        print(f"radar budget : configuration : {e}", file=sys.stderr)
        return 2
    freq = sum(cfg.tones_hz) / len(cfg.tones_hz)

    print(f"Profil {cfg.profile} : tons {', '.join(f'{t / 1e6:.3f}' for t in cfg.tones_hz)} MHz")
    print(f"SER {args.rcs:g} m², plancher {args.floor:g} dBc, dipôles 2,15 dBi")
    print()
    print(f"{'couplage C (dB)':>16} | {'portée (m)':>10} | {'écho à 10 m (dBc)':>17}")
    print("-" * 51)
    for c, r, e10 in budget_table(freq, args.floor, args.rcs):
        print(f"{c:>16.0f} | {r:>10.1f} | {e10:>17.1f}")

    if cfg.delta_f_hz > 0:
        print()
        print(f"Précision en distance (Δf = {cfg.delta_f_hz / 1e3:g} kHz, R_u = {cfg.unambiguous_range_m:.1f} m) :")
        for snr in (13.0, 20.0, 30.0):
            print(f"  SNR {snr:>4.0f} dB : σ_R ≈ {range_sigma_m(snr, snr, cfg.delta_f_hz):.1f} m")
    else:
        print()
        print("Un seul ton : pas de mesure de distance.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
