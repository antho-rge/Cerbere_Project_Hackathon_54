"""IQ simulator of the two-tone CW radar as seen by the RTL-SDR (spec §5.3, §6.7).

Received signal, per tone k (receive offset o_k = tone_k - rx_center):

    direct : A * exp(j(2*pi*o_k*t + phi(t) - 2*pi*f_k*L/c))
    echo   : B(t) * exp(j(2*pi*o_k*t + phi(t) - 2*pi*f_k*2R(t)/c))     (one per active target)

phi(t) is common to everything: frequency offset (cfo + drift) plus a random-walk phase
noise. Optional receiver impairments (tests): a DC residual and a CW spur at a fixed offset
from the RX centre (neither shares the TX frequency offset), and a TX switched on only after
`tx_on_s`. Then Gaussian noise per I/Q rail and an optional cu8 quantization round trip.

The signal is produced in fixed internal blocks (10 slow samples) whose random draws depend
only on (seed, block index), so the output does not depend on how `read` is chunked.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass, replace

import numpy as np

from radar.config import C, RadarConfig, add_common_args, config_from_args
from radar.iqformat import complex_to_cu8
from radar.link import _echo_constant_db

SLOW_PER_BLOCK = 10  # internal block = 10 slow samples (24 000 samples at 2.4 MS/s)
MIN_RANGE_M = 1.0


@dataclass
class Target:
    r0_m: float
    v_mps: float
    rcs_m2: float = 0.01
    accel_mps2: float = 0.0
    t_start: float = 0.0
    t_end: float = float("inf")

    def active(self, t):
        return (t >= self.t_start) & (t < self.t_end)

    def range_at(self, t):
        """R(t) = r0 + v*tau + a*tau^2/2 with tau = t - t_start, clamped to >= 1 m."""
        tau = np.asarray(t, dtype=np.float64) - self.t_start
        r = self.r0_m + self.v_mps * tau + 0.5 * self.accel_mps2 * tau * tau
        return np.maximum(r, MIN_RANGE_M)

    def velocity_at(self, t):
        """dR/dt; 0 while the range is clamped at 1 m (the target is then still in the IQ)."""
        tau = np.asarray(t, dtype=np.float64) - self.t_start
        r = self.r0_m + self.v_mps * tau + 0.5 * self.accel_mps2 * tau * tau
        v = self.v_mps + self.accel_mps2 * tau
        return np.where(r > MIN_RANGE_M, v, 0.0)


@dataclass
class SimParams:
    direct_dbfs: float = -12.0  # direct path level, per tone
    coupling_db: float = -40.0
    noise_rms_lsb: float = 0.7  # noise per rail, in quantization steps
    cfo_hz: float = 7300.0  # common frequency offset
    cfo_drift_hz_s: float = 2.0
    phase_noise_rw: float = 2e-4  # random-walk step std, rad per sample
    quantize: bool = True
    echo_dbc_override: float | None = None  # forces the echo level (tests)
    seed: int = 0
    dc_offset_lsb: complex = 0j  # receiver DC residual (I + jQ), in quantization steps
    spur_offset_hz: float | None = None  # CW spur, offset from the RX centre (no TX CFO)
    spur_dbfs: float = -60.0
    tx_on_s: float = 0.0  # TX tones (direct + echoes) present only from this time


class IQSimulator:
    """Simulated RTL-SDR source (IQSource protocol). Time 0 is the first sample read."""

    def __init__(self, cfg: RadarConfig, params: SimParams | None = None, targets: list[Target] | None = None):
        self.cfg = cfg
        self.params = params if params is not None else SimParams()
        self.targets = list(targets or [])
        self.sample_rate = int(cfg.rx_sample_rate)
        if self.sample_rate % cfg.slow_rate:
            raise ValueError("rx_sample_rate doit être un multiple de slow_rate")
        if self.params.seed < 0:
            raise ValueError("la graine doit être ≥ 0")
        self._spb = self.sample_rate // cfg.slow_rate  # samples per slow sample
        self._block = self._spb * SLOW_PER_BLOCK
        self._tones = np.asarray(cfg.tones_hz, dtype=np.float64)
        self._offsets = np.asarray(cfg.rx_offsets_hz, dtype=np.float64)
        self._amp = 10.0 ** (self.params.direct_dbfs / 20.0)
        self._direct = self._amp * np.exp(-2j * np.pi * self._tones * cfg.baseline_m / C)
        # per tone, per target: echo/direct ratio at R = 1 m (dB)
        self._echo_k = [
            [_echo_constant_db(tg.rcs_m2, f, 2.15, 2.15) - self.params.coupling_db for tg in self.targets]
            for f in self._tones
        ]
        i = np.arange(self._block, dtype=np.float64)
        self._tau = i / self.sample_rate
        self._tau2pi = 2.0 * np.pi * self._tau
        self._tau2pi_sq = 2.0 * np.pi * self._tau * self._tau
        self._w = (np.arange(self._spb, dtype=np.float64) / self._spb)[None, :]
        # per-tone carrier over one block, relative to the block start
        self._carrier = [np.exp(2j * np.pi * o * self._tau).astype(np.complex64) for o in self._offsets]
        p = self.params
        if p.spur_offset_hz is not None:
            self._spur_carrier = np.exp(2j * np.pi * p.spur_offset_hz * self._tau).astype(np.complex64)
            self._spur_amp = 10.0 ** (p.spur_dbfs / 20.0)
        self._dc = np.complex64(complex(p.dc_offset_lsb) / 127.5)
        self.reset()

    def reset(self) -> None:
        self._block_index = 0
        self._rw_phase = 0.0
        self._buf = np.zeros(0, dtype=np.complex64)
        self._pos = 0
        self.samples_read = 0

    def close(self) -> None:
        pass

    # ---- truth --------------------------------------------------------------------

    def truth(self, t: float) -> list[tuple[float, float]]:
        """(R, v) of every target active at time t."""
        return [
            (float(tg.range_at(t)), float(tg.velocity_at(t))) for tg in self.targets if bool(tg.active(t))
        ]

    # ---- generation ---------------------------------------------------------------

    def _echo_slow(self, t_slow: np.ndarray) -> np.ndarray | None:
        """Echo factor sum_targets B(t)*exp(-j*2*pi*f_k*2R(t)/c), shape (K, len(t_slow)), or None."""
        out = None
        for j, tg in enumerate(self.targets):
            act = tg.active(t_slow)
            if not np.any(act):
                continue
            r = tg.range_at(t_slow)
            if out is None:
                out = np.zeros((len(self._tones), len(t_slow)), dtype=np.complex128)
            for k, f in enumerate(self._tones):
                if self.params.echo_dbc_override is not None:
                    level_db = np.full_like(r, self.params.echo_dbc_override)
                else:
                    level_db = self._echo_k[k][j] - 40.0 * np.log10(r)
                b = self._amp * 10.0 ** (level_db / 20.0)
                out[k] += np.where(act, b * np.exp(-2j * np.pi * f * 2.0 * r / C), 0.0)
        return out

    def _carrier_cycles0(self, o: float, n0: int) -> float:
        """Fractional cycles of o*n0/fs, exact for integer offsets."""
        oi = round(o)
        if abs(o - oi) < 1e-9:
            return ((oi * n0) % self.sample_rate) / self.sample_rate
        return math.fmod(o * n0 / self.sample_rate, 1.0)

    def _gen_block(self) -> np.ndarray:
        p = self.params
        b = self._block_index
        n0 = b * self._block
        fs = self.sample_rate
        t0 = n0 / fs
        tau = self._tau
        rng = np.random.default_rng([p.seed, b])

        # common phase phi(t): cfo + drift (cycles) + random walk (rad); float64, reduced
        # modulo 2*pi before the float32 cos/sin
        # (|phi| stays below ~2*pi*250 rad: the float32 rounding is < 1e-4 rad, and common to
        # every path, so invisible in the envelope)
        cyc0 = math.fmod(p.cfo_hz * t0 + 0.5 * p.cfo_drift_hz_s * t0 * t0, 1.0)
        f0 = p.cfo_hz + p.cfo_drift_hz_s * t0
        phi = self._tau2pi * f0
        if p.cfo_drift_hz_s:
            phi += self._tau2pi_sq * (0.5 * p.cfo_drift_hz_s)
        phi += 2.0 * np.pi * cyc0
        if p.phase_noise_rw > 0:
            rw = rng.standard_normal(self._block)
            rw[0] += self._rw_phase / p.phase_noise_rw
            rw = np.cumsum(rw, out=rw)
            rw *= p.phase_noise_rw
            self._rw_phase = float(rw[-1])
            phi += rw
        phi32 = phi.astype(np.float32)
        common = np.empty(self._block, dtype=np.complex64)
        common.real = np.cos(phi32)
        common.imag = np.sin(phi32)

        # slow echo factor on the 1 kHz grid (block edges included), linearly interpolated
        s0 = b * SLOW_PER_BLOCK
        t_slow = np.arange(s0, s0 + SLOW_PER_BLOCK + 1, dtype=np.float64) / self.cfg.slow_rate
        echo = self._echo_slow(t_slow)

        x = np.zeros(self._block, dtype=np.complex64)
        for k, o in enumerate(self._offsets):
            c0 = np.exp(2j * np.pi * self._carrier_cycles0(o, n0))
            if echo is None:
                x += np.complex64(self._direct[k] * c0) * self._carrier[k]
            else:
                e = echo[k]
                env = self._direct[k] + (e[:-1, None] * (1.0 - self._w) + e[1:, None] * self._w).ravel()
                x += (c0 * env).astype(np.complex64) * self._carrier[k]
        x *= common
        if p.tx_on_s > t0:  # TX still off for (part of) this block
            x[t0 + tau < p.tx_on_s] = 0

        if p.spur_offset_hz is not None:
            c0 = np.exp(2j * np.pi * math.fmod(p.spur_offset_hz * n0 / fs, 1.0))
            x += np.complex64(self._spur_amp * c0) * self._spur_carrier
        if self._dc:
            x += self._dc

        v = x.view(np.float32)  # interleaved I/Q
        if p.noise_rms_lsb > 0:
            sigma = np.float32(p.noise_rms_lsb / 127.5)
            v += rng.standard_normal(2 * self._block, dtype=np.float32) * sigma

        if p.quantize:
            # same as cu8_to_complex(complex_to_cu8(x)), without the uint8/float64 round trip
            q = np.clip(np.round(v * np.float32(127.5) + np.float32(127.5)), 0, 255)
            v[:] = (q - np.float32(127.5)) / np.float32(127.5)
        else:
            np.clip(v, -1.0, 1.0, out=v)
        self._block_index += 1
        return x

    def read(self, n: int) -> np.ndarray:
        """Next n samples (complex64), continuous from one call to the next."""
        n = int(n)
        if n < 0:
            raise ValueError("n doit être ≥ 0")
        out = np.empty(n, dtype=np.complex64)
        filled = 0
        while filled < n:
            if self._pos >= len(self._buf):
                self._buf = self._gen_block()
                self._pos = 0
            take = min(n - filled, len(self._buf) - self._pos)
            out[filled : filled + take] = self._buf[self._pos : self._pos + take]
            filled += take
            self._pos += take
        self.samples_read += n
        return out


# ---- scenarios --------------------------------------------------------------------

SCENARIOS = ("approach", "recede", "flyby", "hover", "empty", "walker", "weak")


def scenario(name: str) -> tuple[SimParams, list[Target], float]:
    """Named scenario: (params, targets, duration_s)."""
    p = SimParams()
    if name == "approach":
        return p, [Target(40.0, -5.0)], 7.0
    if name == "recede":
        return p, [Target(8.0, 5.0)], 6.4
    if name == "flyby":
        # 45 m -> 6 m at -5 m/s (7.8 s), hover 3 s, back to 45 m at +5 m/s (7.8 s)
        t1, t2, t3 = 7.8, 10.8, 18.6
        return p, [
            Target(45.0, -5.0, t_start=0.0, t_end=t1),
            Target(6.0, 0.0, t_start=t1, t_end=t2),
            Target(6.0, 5.0, t_start=t2, t_end=t3),
        ], t3
    if name == "hover":
        return p, [Target(20.0, 0.0)], 10.0
    if name == "empty":
        return p, [], 10.0
    if name == "walker":
        return p, [Target(10.0, -1.4, rcs_m2=0.5)], 5.0
    if name == "weak":
        return replace(p, echo_dbc_override=-70.0), [Target(30.0, -5.0)], 5.0
    raise ValueError(f"scénario inconnu : {name!r} (choix : {', '.join(SCENARIOS)})")


# ---- CLI --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="radar sim", description="Génère un fichier IQ simulé (cu8) et ses métadonnées.")
    ap.add_argument("--scenario", choices=SCENARIOS, default="approach", help="scénario (défaut : approach)")
    ap.add_argument("--seconds", type=float, default=None, help="durée en s (défaut : durée du scénario)")
    ap.add_argument("--out", required=True, help="fichier de sortie .cu8 (métadonnées dans <out>.json)")
    ap.add_argument("--seed", type=int, default=0, help="graine (défaut 0)")
    ap.add_argument("--echo-dbc", type=float, default=None, help="force le niveau d'écho (dBc)")
    ap.add_argument("--noise", type=float, default=None, help="bruit efficace par voie, en pas (défaut 0,7)")
    add_common_args(ap)
    args = ap.parse_args(argv)

    try:
        cfg = config_from_args(args)
        cfg.validate()
    except ValueError as e:
        print(f"radar sim : {e}", file=sys.stderr)
        return 2

    params, targets, duration = scenario(args.scenario)
    params = replace(params, seed=args.seed)
    if args.echo_dbc is not None:
        params = replace(params, echo_dbc_override=args.echo_dbc)
    if args.noise is not None:
        params = replace(params, noise_rms_lsb=args.noise)
    seconds = duration if args.seconds is None else args.seconds
    if seconds <= 0:
        print("radar sim : --seconds doit être > 0", file=sys.stderr)
        return 2

    sim = IQSimulator(cfg, params, targets)
    total = int(round(seconds * cfg.rx_sample_rate))
    chunk = cfg.chunk_samples
    with open(args.out, "wb") as f:
        done = 0
        while done < total:
            n = min(chunk, total - done)
            f.write(complex_to_cu8(sim.read(n)).tobytes())
            done += n

    meta = {
        "format": "cu8",
        "scenario": args.scenario,
        "seed": args.seed,
        "profile": cfg.profile,
        "tones_hz": list(cfg.tones_hz),
        "rx_center_hz": cfg.rx_center_hz,
        "tx_center_hz": cfg.tx_center_hz,
        "rx_offsets_hz": list(cfg.rx_offsets_hz),
        "sample_rate": cfg.rx_sample_rate,
        "n_samples": total,
        "seconds": total / cfg.rx_sample_rate,
        "t0": None,
        "params": {k: [v.real, v.imag] if isinstance(v, complex) else v for k, v in asdict(params).items()},
        "targets": [
            {**asdict(tg), "t_end": tg.t_end if math.isfinite(tg.t_end) else None} for tg in targets
        ],
        "config": cfg.to_dict(),
    }
    with open(args.out + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2, allow_nan=False)
    print(
        f"{args.out} : {total} échantillons ({total / cfg.rx_sample_rate:.2f} s), scénario {args.scenario}, "
        f"graine {args.seed}, profil {cfg.profile}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
