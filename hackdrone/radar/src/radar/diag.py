"""Bring-up tools (spec §6.10): `radar gain-scan` and `radar check`."""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass, replace

import numpy as np

from radar.channelizer import Channelizer
from radar.config import CALIB_FILENAME, RadarConfig, add_common_args, config_from_args
from radar.doppler import DopplerProcessor
from radar.link import detection_range_m
from radar.sources import RTL_MIN_MANUAL_GAIN, RtlSdrSource, SimSource, add_source_args, make_source

# RTL-SDR Blog V4 (R828D) gain table, dB
RTL_GAINS_DB = (
    0.0, 0.9, 1.4, 2.7, 3.7, 7.7, 8.7, 12.5, 14.4, 15.7, 16.6, 19.7, 20.7, 22.9, 25.4,
    28.0, 29.7, 32.8, 33.8, 36.4, 37.2, 38.6, 40.2, 42.1, 43.4, 43.9, 44.5, 48.0, 49.6,
)
SCAN_SECONDS = 0.3
MAX_CLIP_FRACTION = 1e-4
MAX_PEAK_DBFS = -1.0
MIN_NOISE_LSB = 0.5  # §5.7: noise alone must exceed 0.5 quantization step rms
SIM_REF_GAIN_DB = 20.7  # gain at which the simulator's SimParams levels are defined
CHECK_COUPLINGS_DB = (-30.0, -40.0, -50.0)
CHECK_RCS_M2 = 0.01
CHECK_MAX_CLIP = 0.01
LSB = 127.5  # cu8: full scale 1.0 = 127.5 quantization steps
CLIP_LEVEL = 1.0 - 1e-6


# ---- calibration file ---------------------------------------------------------------

def merge_calib(updates: dict, path: str = CALIB_FILENAME) -> dict:
    """Merges `updates` into the JSON object stored at `path` (created if missing or unreadable),
    keeping the other keys. Returns the written dict."""
    import json
    import os

    data: dict = {}
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                data = d
        except (OSError, ValueError):
            print(f"avertissement : {path} illisible, il sera réécrit", file=sys.stderr)
    data.update(updates)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    return data


# ---- gain scan ----------------------------------------------------------------------

@dataclass
class GainMeasure:
    gain_db: float
    rms_lsb: float  # rms per rail, in quantization steps (DC removed)
    peak_dbfs: float  # max |I|,|Q| relative to full scale 1.0
    clip_fraction: float  # part of I and Q components at full scale


def measure_block(x: np.ndarray, gain_db: float) -> GainMeasure:
    rails = np.asarray(x, dtype=np.complex64).view(np.float32).reshape(-1, 2)
    if rails.size == 0:
        return GainMeasure(gain_db, 0.0, -200.0, 0.0)
    rms = float(np.sqrt(np.mean(np.var(rails.astype(np.float64), axis=0)))) * LSB
    peak = float(np.max(np.abs(rails)))
    peak_dbfs = 20.0 * math.log10(peak) if peak > 0 else -200.0
    clip = float(np.count_nonzero(np.abs(rails) >= CLIP_LEVEL)) / rails.size
    return GainMeasure(gain_db, rms, max(peak_dbfs, -200.0), clip)


def sim_source_at_gain(cfg: RadarConfig, scenario_name: str, seed: int, gain_db: float) -> SimSource:
    """Simulated RTL-SDR at a given gain: the input level (direct path, echoes) and the receiver
    noise both scale with the gain relative to `SIM_REF_GAIN_DB`; the cu8 quantization of the
    simulator then clips the strong signals."""
    from radar.sim import scenario

    params, _, _ = scenario(scenario_name)
    d = gain_db - SIM_REF_GAIN_DB
    params = replace(
        params,
        seed=seed,
        direct_dbfs=params.direct_dbfs + d,
        noise_rms_lsb=params.noise_rms_lsb * 10.0 ** (d / 20.0),
        quantize=True,
    )
    return SimSource(cfg, scenario_name, seed=seed, realtime=False, params=params)


def scan_gains(cfg: RadarConfig, kind: str, scenario_name: str = "approach", seed: int = 0,
               gains=None, seconds: float = SCAN_SECONDS, out=None) -> list[GainMeasure]:
    if gains is None:
        gains = RTL_GAINS_DB
    n = int(round(seconds * cfg.rx_sample_rate))
    res: list[GainMeasure] = []
    for g in gains:
        if kind == "sim":
            src = sim_source_at_gain(cfg, scenario_name, seed, g)
        else:
            src = RtlSdrSource(cfg.replace(rx_gain_db=float(g)))
        try:
            x = src.read(n)
        finally:
            src.close()
        if x is None:
            raise RuntimeError(f"aucun échantillon reçu au gain {g:g} dB")
        m = measure_block(x, float(g))
        res.append(m)
        if out is not None:
            print(_gain_row(m), file=out, flush=True)
    return res


def _clean(m: GainMeasure) -> bool:
    return m.clip_fraction < MAX_CLIP_FRACTION and m.peak_dbfs < MAX_PEAK_DBFS


def recommend_gain(measures: list[GainMeasure]) -> GainMeasure | None:
    """Highest gain > 0 dB with clip fraction < 1e-4 and peak < -1 dBFS (None if none qualifies).
    0 dB is never recommended: `rtl_sdr -g 0` (and any tool given rx_gain_db = 0) means AGC."""
    ok = [m for m in measures if _clean(m) and m.gain_db >= RTL_MIN_MANUAL_GAIN]
    return max(ok, key=lambda m: m.gain_db) if ok else None


def _gain_row(m: GainMeasure) -> str:
    return f"{m.gain_db:>9.1f} | {m.rms_lsb:>14.2f} | {m.peak_dbfs:>10.1f} | {100.0 * m.clip_fraction:>10.3f}"


def main_gain_scan(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="radar gain-scan",
        description="Balaye le gain du RTL-SDR (0,3 s par gain) et recommande le plus élevé sans écrêtage. "
        "À lancer émetteur éteint (bruit seul) puis émetteur allumé.",
    )
    ap.add_argument("--save", action="store_true", help=f"écrit le gain recommandé dans {CALIB_FILENAME} (rx_gain_db)")
    add_source_args(ap)
    add_common_args(ap)
    args = ap.parse_args(argv)
    if args.source == "file":
        print("radar gain-scan : impossible avec --source file (le gain d'un enregistrement est figé)", file=sys.stderr)
        return 2
    try:
        cfg = config_from_args(args)
        cfg.validate()
    except ValueError as e:
        print(f"radar gain-scan : {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"radar gain-scan : fichier de configuration illisible : {_os_error(e)}", file=sys.stderr)
        return 2

    print(f"Balayage du gain ({args.source}), {SCAN_SECONDS:g} s par valeur")
    print(f"{'gain (dB)':>9} | {'efficace (pas)':>14} | {'crête dBFS':>10} | {'écrêté (%)':>10}")
    print("-" * 52)
    try:
        measures = scan_gains(cfg, args.source, args.scenario, args.seed, out=sys.stdout)
    except RuntimeError as e:
        print(f"radar gain-scan : {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nradar gain-scan : interrompu, rien n'est écrit", file=sys.stderr)
        return 1

    best = recommend_gain(measures)
    print()
    if best is None and any(_clean(m) for m in measures):
        print("Seul le gain 0 dB n'écrête pas : il n'est ni recommandé ni enregistré, car pour rtl_sdr "
              "« -g 0 » signifie gain automatique (AGC), qui fausse la mesure. Le couplage direct est trop "
              "fort : éloigner ou désaccoupler les antennes, baisser la puissance d'émission (-x), puis recommencer.")
        return 1
    if best is None:
        print("Aucun gain sans écrêtage : même à 0 dB le signal sature. Éloigner ou désaccoupler les antennes, "
              "baisser la puissance d'émission (-x), puis recommencer.")
        return 1
    print(f"Gain recommandé : {best.gain_db:g} dB (crête {best.peak_dbfs:.1f} dBFS, "
          f"efficace {best.rms_lsb:.2f} pas, écrêtage {100.0 * best.clip_fraction:.3f} %)")
    if best.rms_lsb < MIN_NOISE_LSB:
        print(f"Attention : valeur efficace {best.rms_lsb:.2f} pas < {MIN_NOISE_LSB} pas. Émetteur éteint, le bruit seul "
              "doit dépasser 0,5 pas (sinon la quantification 8 bits masque les échos faibles, §5.7).")
    else:
        print(f"Rappel : émetteur éteint, le bruit seul doit dépasser {MIN_NOISE_LSB} pas efficace (§5.7).")
    if args.save:
        merge_calib({"rx_gain_db": best.gain_db})
        print(f"Écrit dans {CALIB_FILENAME} : rx_gain_db = {best.gain_db:g}")
    else:
        print(f"Pour l'enregistrer : radar gain-scan --save (écrit rx_gain_db dans {CALIB_FILENAME})")
    return 0


# ---- check --------------------------------------------------------------------------

class FloorEstimator:
    """Detection floor in dBc from one slow-time frame.

    The detector (§5.5) works on the normalised envelope a = |z|/mean|z| − 1. An echo of amplitude
    ρ relative to the direct path (level ρ² in dBc, i.e. 20·log10 ρ) at Doppler f gives
    |d + e| ≈ |d|·(1 + ρ·cos(2πft + ψ)), so a carries a sinusoid of amplitude ρ. With a Hann window
    w, its spectral peak is |X(f)| ≈ (ρ/2)·Σw, i.e. P_peak = ρ²·(Σw)²/4. The detector declares a
    detection when P_peak ≥ T·noise, with noise = median(P[Doppler band, minus the --notch bins])/ln 2
    (mean noise power per bin) and T = 10^(detect_snr_db/10) (13 dB). Hence the smallest detectable echo:

        floor_dBc = 10·log10( 4·T·noise / (Σw)² )

    computed per tone with the same normalisation, detrending, window, nfft and band as
    `DopplerProcessor`.
    """

    def __init__(self, cfg: RadarConfig):
        self.cfg = cfg
        self.dp = DopplerProcessor(cfg)
        self.thr = 10.0 ** (cfg.detect_snr_db / 10.0)
        self.wsum = float(np.sum(self.dp.window))
        # same noise bins as the detector: the Doppler band minus the --notch lines (B3)
        dp = self.dp
        self.noise_bins = dp.noise_bins if dp.noise_bins is not None else slice(dp.band_lo, dp.band_hi)

    def floor_dbc(self, z: np.ndarray) -> tuple[float, ...]:
        z = np.atleast_2d(np.asarray(z))
        env = np.abs(z).astype(np.float64)
        mean = env.mean(axis=1, keepdims=True)
        a = np.where(mean > 0, env / np.maximum(mean, 1e-30) - 1.0, 0.0)
        a = self.dp._detrend(a)
        X = np.fft.rfft(a * self.dp.window, self.cfg.nfft, axis=1)
        P = X.real ** 2 + X.imag ** 2
        noise = np.median(P[:, self.noise_bins], axis=1) / math.log(2.0)
        lin = 4.0 * self.thr * noise / self.wsum ** 2
        return tuple(float(10.0 * math.log10(v)) if v > 0 else -200.0 for v in lin)


def _os_error(e: OSError) -> str:
    name = getattr(e, "filename", None)
    reason = e.strerror or str(e)
    return f"{name} : {reason}" if name else reason


def _tone_label(cfg: RadarConfig, k: int) -> str:
    return f"{cfg.tones_hz[k] / 1e6:.3f} MHz"


def run_check(cfg: RadarConfig, source, seconds: float, out=None) -> int:
    """Runs the check loop on `source` and prints the report. Returns the exit code."""
    if out is None:
        out = sys.stdout
    ch = Channelizer(cfg)
    fe = FloorEstimator(cfg)
    K = cfg.n_tones
    chunk = cfg.chunk_samples
    per_sec = cfg.rx_sample_rate // chunk
    n_sec = max(1, int(math.ceil(seconds)))
    zbuf = np.zeros((K, 0), dtype=np.complex64)
    lbuf = np.zeros((K, 0), dtype=bool)  # lock state of each sample of zbuf
    floors: list[tuple[float, ...]] = []
    clips: list[float] = []
    last_locked = np.zeros(K, dtype=bool)
    last_level: tuple[float, ...] = (-200.0,) * K
    for s in range(n_sec):
        zs, ls, cl = [], [], []
        out_lv: list[tuple[float, ...]] = []
        offs: tuple[float, ...] = (0.0,) * K
        for _ in range(per_sec):
            x = source.read(chunk)
            if x is None:
                break
            o = ch.process(x)
            zs.append(o.z)
            ls.append(o.locked)
            cl.append(o.clip_fraction)
            out_lv.append(o.level_dbfs)
            offs = o.freq_offset_hz
        if not zs:
            print("fin du flux d'échantillons", file=out)
            break
        z = np.concatenate(zs, axis=1)
        locked = np.concatenate(ls, axis=1)
        zbuf = np.concatenate([zbuf, z], axis=1)[:, -cfg.frame_len:]
        lbuf = np.concatenate([lbuf, locked], axis=1)[:, -cfg.frame_len:]
        mean_abs = np.mean(np.abs(z), axis=1)
        last_level = tuple(20.0 * math.log10(v) if v > 0 else -200.0 for v in mean_abs)
        last_locked = locked.all(axis=1)
        clip = float(np.mean(cl))
        clips.append(clip)
        parts = []
        for k in range(K):
            state = "accroché" if last_locked[k] else ("partiel" if locked[k].any() else "NON accroché")
            parts.append(f"ton {_tone_label(cfg, k)} : {last_level[k]:6.1f} dBFS, écart {offs[k]:+8.1f} Hz, {state}")
        line = f"[{s + 1:>3} s] " + " | ".join(parts) + f" | écrêtage {100.0 * clip:.2f} %"
        if zbuf.shape[1] >= cfg.frame_len and lbuf.all():
            f = fe.floor_dbc(zbuf)
            floors.append(f)
            line += " | plancher " + " / ".join(f"{v:.1f}" for v in f) + " dBc"
        print(line, file=out, flush=True)

    print(file=out)
    clip_tot = float(np.mean(clips)) if clips else 0.0
    print(f"Écrêtage moyen : {100.0 * clip_tot:.2f} %", file=out)
    floor = None
    if floors:
        per_tone = np.median(np.asarray(floors), axis=0)
        floor = float(np.max(per_tone))  # the worst tone limits the range measurement
        print("Plancher de détection (seuil {:.0f} dB au-dessus du bruit médian de l'enveloppe) : {}".format(
            cfg.detect_snr_db, " / ".join(f"{v:.1f}" for v in per_tone)) + " dBc par ton", file=out)
        print(f"Plancher retenu (ton le moins bon) : {floor:.1f} dBc", file=out)
        freq = sum(cfg.tones_hz) / K
        print(f"Portée de détection pour {CHECK_RCS_M2:g} m² (dipôles 2,15 dBi) :", file=out)
        for c in CHECK_COUPLINGS_DB:
            r = detection_range_m(floor, rcs_m2=CHECK_RCS_M2, coupling_db=c, freq_hz=freq)
            print(f"  couplage {c:5.0f} dB : {r:6.1f} m", file=out)
    else:
        print("Plancher de détection : non mesuré (pas une seconde entière accrochée)", file=out)

    problems = []
    for k in range(K):
        if not last_locked[k]:
            problems.append(f"le ton {_tone_label(cfg, k)} n'est pas accroché (niveau {last_level[k]:.1f} dBFS) : "
                            "vérifier que l'émetteur tourne, les fréquences (--profile) et le câblage des antennes")
    if K < 2:
        problems.append("un seul ton configuré : il en faut deux (profil wide ou legal)")
    if clip_tot >= CHECK_MAX_CLIP:
        problems.append(f"écrêtage {100.0 * clip_tot:.2f} % ≥ 1 % : baisser le gain (radar gain-scan) "
                        "ou éloigner les antennes")
    print(file=out)
    if problems:
        print("ÉCHEC :", file=out)
        for p in problems:
            print(f"  - {p}", file=out)
        return 1
    print("OK : les deux tons sont accrochés et l'écrêtage est < 1 %. Pour gagner en portée : déplacer les "
          "antennes pour faire baisser le niveau direct, puis remonter le gain.", file=out)
    return 0


def main_check(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="radar check",
        description="Émetteur allumé : niveau direct, écart de fréquence et accrochage de chaque ton, écrêtage, "
        "plancher de détection (dBc) et portée attendue. Sert d'« isolomètre ».",
    )
    ap.add_argument("--seconds", type=float, default=10.0, help="durée de la mesure en s (défaut 10)")
    ap.add_argument("--no-realtime", dest="realtime", action="store_false", default=None,
                    help="source sim : calcule au plus vite au lieu du temps réel")
    add_source_args(ap)
    add_common_args(ap)
    args = ap.parse_args(argv)
    if args.seconds <= 0:
        print("radar check : --seconds doit être > 0", file=sys.stderr)
        return 2
    try:
        cfg = config_from_args(args)
        cfg.validate()
        source = make_source(cfg, args)
    except ValueError as e:
        print(f"radar check : {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"radar check : fichier de configuration illisible : {_os_error(e)}", file=sys.stderr)
        return 2
    except RuntimeError as e:
        print(f"radar check : {e}", file=sys.stderr)
        return 1
    try:
        return run_check(cfg, source, args.seconds)
    except RuntimeError as e:
        print(f"radar check : {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 1
    finally:
        source.close()
