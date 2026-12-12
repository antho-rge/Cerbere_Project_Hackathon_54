"""Transmit tone file generation for the HackRF (spec §5.2, §6.8)."""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from radar.config import RadarConfig, add_common_args, config_from_args

USB_BLOCK_SAMPLES = 131_072  # 262 144 bytes of interleaved int8 I/Q
MAX_BLOCKS = 125
FULL_SCALE_BUDGET = 120  # total amplitude shared by all tones (int8 steps)


def _integer_offsets(offsets_hz: Sequence[float]) -> list[int]:
    """Round offsets to the Hz and check they are multiples of 1 kHz."""
    out = []
    for o in offsets_hz:
        o_int = int(round(float(o)))
        if abs(float(o) - o_int) > 1e-3 or o_int % 1000:
            raise ValueError(f"décalage d'émission {float(o):.3f} Hz non multiple de 1 kHz")
        out.append(o_int)
    return out


def tx_buffer_length(offsets_hz: Sequence[float], fs: int) -> int:
    """Smallest N = 131072·m (1 ≤ m ≤ 125) such that N·o_k/fs is an integer for every tone."""
    offsets = _integer_offsets(offsets_hz)
    if not offsets:
        raise ValueError("au moins un ton est requis")
    fs = int(fs)
    if fs <= 0:
        raise ValueError(f"fréquence d'échantillonnage invalide : {fs}")
    for m in range(1, MAX_BLOCKS + 1):
        n = USB_BLOCK_SAMPLES * m
        if all((n * o) % fs == 0 for o in offsets):
            return n
    raise ValueError(
        f"aucune longueur de tampon ≤ {MAX_BLOCKS}×{USB_BLOCK_SAMPLES} échantillons ne contient "
        f"un nombre entier de périodes pour les décalages {offsets} Hz à {fs} éch/s"
    )


def default_amplitude(n_tones: int) -> int:
    if n_tones < 1:
        raise ValueError("au moins un ton est requis")
    return FULL_SCALE_BUDGET // n_tones


def make_tone_buffer(offsets_hz: Sequence[float], fs: int, amplitude: int | None = None) -> np.ndarray:
    """Sum of complex exponentials, int8 with I/Q interleaved (cs8), loop-seamless."""
    offsets = _integer_offsets(offsets_hz)
    fs = int(fs)
    n = tx_buffer_length(offsets, fs)
    amp = default_amplitude(len(offsets)) if amplitude is None else int(amplitude)
    if amp <= 0:
        raise ValueError(f"amplitude {amp} : doit être > 0")
    if amp * len(offsets) > 127:
        raise ValueError(f"amplitude {amp} × {len(offsets)} tons > 127 : écrêtage")
    idx = np.arange(n, dtype=np.int64)
    x = np.zeros(n, dtype=np.complex128)
    for o in offsets:
        # exact phase: (n·o mod fs)/fs, computed in integers (no float drift)
        phase = 2.0 * np.pi * ((idx * o) % fs).astype(np.float64) / fs
        x += amp * np.exp(1j * phase)
    out = np.empty(2 * n, dtype=np.int8)
    out[0::2] = np.clip(np.rint(x.real), -127, 127).astype(np.int8)
    out[1::2] = np.clip(np.rint(x.imag), -127, 127).astype(np.int8)
    return out


def _fingerprint(offsets: Sequence[int], fs: int, amplitude: int) -> str:
    key = f"{','.join(str(o) for o in offsets)}|{fs}|{amplitude}"
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def default_tone_path(cfg: RadarConfig) -> Path:
    offsets = _integer_offsets(cfg.tx_offsets_hz)
    amp = default_amplitude(len(offsets))
    return Path.home() / ".cache" / "radar" / f"tones_{_fingerprint(offsets, cfg.tx_sample_rate, amp)}.cs8"


def write_tone_file(cfg: RadarConfig, path: Path | None = None) -> Path:
    """Write the cs8 tone file (default ~/.cache/radar/tones_<fingerprint>.cs8)."""
    if path is None:
        path = default_tone_path(cfg)
    path = Path(path)
    buf = make_tone_buffer(cfg.tx_offsets_hz, cfg.tx_sample_rate)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    buf.tofile(tmp)
    os.replace(tmp, path)
    return path


def build_command(cfg: RadarConfig, path: Path, allow_amp: bool = False) -> list[str]:
    """hackrf_transfer command line of §5.2; binary = $RADAR_HACKRF_BIN or hackrf_transfer."""
    if cfg.tx_amp_enable and not allow_amp:
        raise ValueError("amplificateur HackRF (-a 1) refusé : il faut --allow-amp")
    amp = "1" if (cfg.tx_amp_enable and allow_amp) else "0"
    binary = os.environ.get("RADAR_HACKRF_BIN") or "hackrf_transfer"
    return [
        binary,
        "-t", str(path),
        "-R",
        "-f", str(int(round(cfg.tx_center_hz))),
        "-s", str(int(cfg.tx_sample_rate)),
        "-b", str(int(cfg.tx_bb_filter_hz)),
        "-a", amp,
        "-x", str(int(cfg.tx_vga_gain_db)),
    ]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="radar txgen", description="fabrique le fichier d'émission cs8 du HackRF")
    p.add_argument("--out", type=Path, default=None, help="fichier cs8 de sortie (défaut : ~/.cache/radar/)")
    add_common_args(p)
    args = p.parse_args(argv)
    try:
        cfg = config_from_args(args)
        cfg.validate()
        path = write_tone_file(cfg, args.out)
        cmd = build_command(cfg, path, allow_amp=bool(args.allow_amp))
    except (ValueError, OSError) as e:
        print(f"radar txgen : {e}", file=sys.stderr)
        return 1
    n = path.stat().st_size // 2
    print(f"fichier : {path}")
    print(f"{n} échantillons, durée {n / cfg.tx_sample_rate * 1e3:.3f} ms (rejoué en boucle)")
    for t, o in zip(cfg.tones_hz, cfg.tx_offsets_hz):
        print(f"  ton {t / 1e6:.6f} MHz (décalage {o / 1e3:+.0f} kHz)")
    print("commande : " + " ".join(cmd))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
