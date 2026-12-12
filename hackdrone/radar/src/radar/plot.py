"""Figures for a recorded run (bonus B2): Doppler spectrogram, range vs time, SNR/level vs time.

`radar plot runs/<dossier> [--out DIR]` reads the format written by `radar.recorder`
(`config.json`, `slow_*.npz`, `detections.jsonl`). A `.cu8` file is first run through
the pipeline (no network) into a temporary run directory.
matplotlib is an optional extra (`plot`), imported lazily with the `Agg` backend.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from dataclasses import fields
from pathlib import Path

import numpy as np

from radar.config import RadarConfig, add_common_args
from radar.doppler import DopplerProcessor

F_MAX_PLOT_HZ = 200.0
_EPS = 1e-30
_CHUNK_FRAMES = 256
FIGURES = ("doppler.png", "distance.png", "snr.png")


# ---- data -------------------------------------------------------------------------------

def load_run_config(run_dir: Path) -> RadarConfig:
    cfg_file = run_dir / "config.json"
    if not cfg_file.is_file():
        return RadarConfig()
    with open(cfg_file, encoding="utf-8") as f:
        d = json.load(f)
    known = {f.name for f in fields(RadarConfig)}
    return RadarConfig.from_dict({k: v for k, v in d.items() if k in known})


def load_detections(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # truncated last line of an interrupted run
    return out


def _segments(records: list[dict], slow_rate: int):
    """Merge consecutive slow records into contiguous segments: (t0_of_index_0, index0, z)."""
    seg: list[np.ndarray] = []
    seg_index0 = end = 0
    seg_t0 = 0.0
    for rec in records:
        i0 = int(rec["index0"])
        if seg and i0 != end:
            yield seg_t0, seg_index0, np.concatenate(seg, axis=1)
            seg = []
        if not seg:
            seg_index0 = i0
            seg_t0 = (rec["t0"] - i0 / slow_rate) if rec["t0"] is not None else 0.0
        seg.append(rec["z"])
        end = i0 + rec["z"].shape[1]
    if seg:
        yield seg_t0, seg_index0, np.concatenate(seg, axis=1)


def doppler_spectrogram(cfg: RadarConfig, records: list[dict]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Combined envelope spectrum per frame, as in `DopplerProcessor` (SNR in dB per bin).

    Frames start at global slow indices multiple of `hop` (like `Framer`). Returns
    (t_unix (n_frames,), freqs (n_bins,), S_db (n_bins, n_frames)) limited to 0–200 Hz.
    """
    proc = DopplerProcessor(cfg)
    noise_bins = proc.noise_bins if proc.noise_bins is not None else slice(proc.band_lo, proc.band_hi)
    L, hop, rate = cfg.frame_len, cfg.hop, cfg.slow_rate
    n_bins = int(np.searchsorted(proc.freqs, F_MAX_PLOT_HZ, side="right"))
    freqs = proc.freqs[:n_bins]
    times: list[np.ndarray] = []
    cols: list[np.ndarray] = []
    for seg_t0, index0, z in _segments(records, rate):
        first = -(-index0 // hop) * hop - index0
        starts = np.arange(first, z.shape[1] - L + 1, hop)
        if starts.size == 0:
            continue
        env_all = np.abs(z).astype(float)
        for c in range(0, starts.size, _CHUNK_FRAMES):
            st = starts[c:c + _CHUNK_FRAMES]
            env = np.stack([env_all[:, s:s + L] for s in st])  # (F, K, L)
            mean_env = env.mean(axis=2, keepdims=True)
            a = np.where(mean_env > _EPS, env / np.maximum(mean_env, _EPS) - 1.0, 0.0)
            a = proc._detrend(a)
            X = np.fft.rfft(a * proc.window, proc.nfft, axis=2)
            P = X.real**2 + X.imag**2
            noise = np.median(P[:, :, noise_bins], axis=2) / math.log(2.0)  # --notch excluded, as the detector
            S = (P / np.maximum(noise, _EPS)[:, :, None]).mean(axis=1)  # (F, nfft/2+1)
            cols.append(10.0 * np.log10(np.maximum(S[:, :n_bins], _EPS)))
            times.append(seg_t0 + (index0 + st + L / 2.0) / rate)
    if not cols:
        return np.zeros(0), freqs, np.zeros((n_bins, 0))
    return np.concatenate(times), freqs, np.concatenate(cols).T


def run_t0(records: list[dict], dets: list[dict], slow_rate: int) -> float:
    for rec in records:
        if rec["t0"] is not None:
            return rec["t0"] - rec["index0"] / slow_rate
    return float(dets[0]["t"]) if dets else 0.0


# ---- figures ----------------------------------------------------------------------------

def _num(v) -> float:
    return float(v) if isinstance(v, (int, float)) and math.isfinite(v) else float("nan")


def make_figures(run_dir: Path, out_dir: Path, title: str | None = None) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from radar.pipeline import find_slow_files
    from radar.recorder import load_slow

    cfg = load_run_config(run_dir)
    records = load_slow(find_slow_files(run_dir))
    dets = load_detections(run_dir / "detections.jsonl")
    t0 = run_t0(records, dets, cfg.slow_rate)
    name = title or run_dir.name
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    det_t = np.array([_num(d.get("t")) - t0 for d in dets])
    is_det = np.array([bool(d.get("detected")) for d in dets], dtype=bool)
    if det_t.size == 0:
        is_det = np.zeros(0, dtype=bool)

    # (1) Doppler spectrogram + detections
    t_sp, freqs, S_db = doppler_spectrogram(cfg, records)
    fig, ax = plt.subplots(figsize=(10, 5), dpi=100)
    if t_sp.size:
        t_rel = t_sp - t0
        dt = cfg.hop / cfg.slow_rate
        df = freqs[1] - freqs[0] if freqs.size > 1 else 1.0
        extent = (t_rel[0] - dt / 2, t_rel[-1] + dt / 2, freqs[0] - df / 2, freqs[-1] + df / 2)
        vmax = max(float(np.percentile(S_db, 99.9)), cfg.detect_snr_db + 3.0)
        im = ax.imshow(S_db, origin="lower", aspect="auto", extent=extent, cmap="viridis",
                       vmin=0.0, vmax=vmax, interpolation="nearest")
        fig.colorbar(im, ax=ax, label="SNR combiné (dB)")
    f_lo, f_hi = cfg.doppler_band_hz
    for f in (f_lo, min(f_hi, F_MAX_PLOT_HZ)):
        ax.axhline(f, color="white", lw=0.8, ls=":", alpha=0.7)
    if is_det.any():
        fd = np.array([_num(d.get("doppler_hz")) for d in dets])[is_det]
        td = det_t[is_det]
        app = fd > 0
        ax.scatter(td[app], fd[app], s=14, c="#ff4d4d", edgecolors="black", linewidths=0.4,
                   label="détection (approche, f_D > 0)")
        ax.scatter(td[~app], -fd[~app], s=14, c="#ffd23f", marker="s", edgecolors="black",
                   linewidths=0.4, label="détection (éloignement, |f_D|)")
        ax.legend(loc="upper right", fontsize=8)
    ax.set_ylim(0.0, F_MAX_PLOT_HZ)
    ax.set_xlabel("temps (s)")
    ax.set_ylabel("fréquence Doppler de l'enveloppe (Hz)")
    ax.set_title(f"Spectrogramme Doppler — {name}")
    fig.tight_layout()
    written.append(_save(fig, out_dir / FIGURES[0], plt))

    # (2) range vs time
    fig, ax = plt.subplots(figsize=(10, 4), dpi=100)
    rng = np.array([_num(d.get("range_m")) for d in dets]) if dets else np.zeros(0)
    sig = np.array([_num(d.get("range_sigma_m")) for d in dets]) if dets else np.zeros(0)
    ok = is_det & np.isfinite(rng) if dets else np.zeros(0, dtype=bool)
    if ok.any():
        ax.errorbar(det_t[ok], rng[ok], yerr=np.nan_to_num(sig[ok]), fmt="o", ms=3, lw=0.8,
                    color="#1f77b4", ecolor="#9ecae1", capsize=0, label="distance ± σ")
        ax.legend(loc="upper right", fontsize=8)
        ax.set_ylim(bottom=0.0)
    else:
        ax.text(0.5, 0.5, "aucune distance mesurée", transform=ax.transAxes, ha="center", va="center")
    if det_t.size:
        ax.set_xlim(np.nanmin(det_t), np.nanmax(det_t))
    ax.set_xlabel("temps (s)")
    ax.set_ylabel("distance (m)")
    ax.set_title(f"Distance en fonction du temps — {name}")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    written.append(_save(fig, out_dir / FIGURES[1], plt))

    # (3) SNR and direct level per tone
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6), dpi=100, sharex=True)
    tones = list(cfg.tones_hz)
    if dets:
        snr = np.array([_num(d.get("snr_db")) for d in dets])
        ax1.plot(det_t, snr, color="black", lw=1.2, label="SNR combiné")
        for k in range(cfg.n_tones):
            lab = f"ton {k} ({tones[k] / 1e6:.3f} MHz)" if k < len(tones) else f"ton {k}"
            ts = np.array([_tone(d, "tone_snr_db", k) for d in dets])
            if np.isfinite(ts).any():
                ax1.plot(det_t, ts, lw=0.8, alpha=0.8, label=f"SNR {lab}")
            lv = np.array([_tone(d, "direct_dbfs", k) for d in dets])
            if np.isfinite(lv).any():
                ax2.plot(det_t, lv, lw=1.0, label=f"direct {lab}")
        if is_det.any():
            ax1.plot(det_t[is_det], snr[is_det], "o", ms=3, color="#d62728", label="détection")
        ax1.axhline(cfg.detect_snr_db, color="#d62728", ls="--", lw=0.8, label="seuil")
        ax1.legend(loc="upper right", fontsize=7, ncol=2)
        if ax2.lines:
            ax2.legend(loc="upper right", fontsize=7)
        else:
            ax2.text(0.5, 0.5, "niveau direct non enregistré", transform=ax2.transAxes,
                     ha="center", va="center")
    ax1.set_ylabel("SNR (dB)")
    ax1.set_title(f"SNR et niveau du trajet direct par ton — {name}")
    ax1.grid(alpha=0.3)
    ax2.set_ylabel("niveau direct (dBFS)")
    ax2.set_xlabel("temps (s)")
    ax2.grid(alpha=0.3)
    fig.tight_layout()
    written.append(_save(fig, out_dir / FIGURES[2], plt))
    return written


def _tone(d: dict, key: str, k: int) -> float:
    v = d.get(key) or []
    return _num(v[k]) if k < len(v) else float("nan")


def _save(fig, path: Path, plt) -> Path:
    fig.savefig(path)
    plt.close(fig)
    return path


# ---- .cu8 input -------------------------------------------------------------------------

def run_cu8(cfg: RadarConfig, path: Path, base_dir: Path) -> Path:
    """Run a .cu8 file through the pipeline (no network) into a fresh run directory."""
    from radar.pipeline import run_pipeline
    from radar.recorder import Recorder
    from radar.sources import FileSource

    source = FileSource(path, realtime=False)
    try:
        with Recorder(cfg, base_dir) as rec:
            run_pipeline(cfg, source, [], recorder=rec, t0=getattr(source, "t0", None) or 0.0)
            return rec.path
    finally:
        source.close()


# ---- CLI --------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="radar plot",
        description="figures PNG d'un enregistrement : spectrogramme Doppler, distance, SNR",
    )
    p.add_argument("path", metavar="CHEMIN", help="dossier runs/<date> (ou fichier .cu8)")
    p.add_argument("--out", default=None, metavar="DIR", help="dossier des PNG (défaut : <run>/figures)")
    add_common_args(p)
    args = p.parse_args(argv)

    try:
        import matplotlib  # noqa: F401
    except ImportError:
        print("radar plot : matplotlib absent ; installer l'extra : uv sync --extra plot", file=sys.stderr)
        return 2

    path = Path(args.path)
    if not path.exists():
        print(f"radar plot : {path} introuvable", file=sys.stderr)
        return 2
    try:
        if path.suffix == ".cu8":
            from radar.pipeline import _config_for_replay, preflight

            cfg = _config_for_replay(args, path)  # same as `radar replay`: <file>.cu8.json first
            cfg.validate()
            preflight(cfg)
            out = Path(args.out) if args.out else path.parent / f"{path.stem}_figures"
            with tempfile.TemporaryDirectory() as tmp:
                run_dir = run_cu8(cfg, path, Path(tmp))
                written = make_figures(run_dir, out, title=path.name)
        elif path.is_dir():
            out = Path(args.out) if args.out else path / "figures"
            written = make_figures(path, out)
        else:
            print(f"radar plot : {path} n'est ni un dossier runs/… ni un fichier .cu8", file=sys.stderr)
            return 2
    except (OSError, ValueError, KeyError, RuntimeError) as e:
        print(f"radar plot : {e}", file=sys.stderr)
        return 1
    for w in written:
        print(w)
    return 0
