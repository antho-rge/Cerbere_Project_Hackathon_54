"""Radar configuration: profiles, validation, common CLI options."""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import os
import sys
from dataclasses import dataclass, fields
from typing import Any

import numpy as np

C = 299_792_458.0

CALIB_FILENAME = "radar_calib.json"
CALIB_KEYS = ("range_offset_m", "baseline_m", "rx_gain_db")

PROFILES: dict[str, dict[str, Any]] = {
    "wide": dict(
        tones_hz=(868.950e6, 869.950e6),
        tx_center_hz=869.675e6,
        rx_center_hz=869.450e6,
    ),
    "legal": dict(
        tones_hz=(869.730e6, 869.970e6),
        tx_center_hz=869.850e6,
        rx_center_hz=869.850e6,
    ),
    # bonus B4: `wide` plus a third tone at 869.800 MHz (rx +350 kHz, tx +125 kHz). The RX
    # centre itself is forbidden (DC zone), and a tone near the centre barely improves the
    # phase-slope fit; near an edge it gives ~14 % less range variance at equal SNR. Not
    # 869.850 MHz: 100 kHz from 869.950 = stage1_rate, a first-rank CIC fold (see validate()).
    "wide3": dict(
        tones_hz=(868.950e6, 869.800e6, 869.950e6),
        tx_center_hz=869.675e6,
        rx_center_hz=869.450e6,
    ),
    "cw": dict(
        tones_hz=(869.850e6,),
        tx_center_hz=869.800e6,
        rx_center_hz=869.750e6,
    ),
}


FREQ_KEYS = ("tones_hz", "tx_center_hz", "rx_center_hz")
NOTCH_HALF_WIDTH_HZ = 3.0

# Tone spacings vs. the stage-1 decimation (channelizer): after decimation to stage1_rate, the
# other tone of a pair spaced by r·stage1_rate (spacing taken modulo rx_sample_rate) folds right
# onto the wanted one, only attenuated by the CIC, and the TX/RX clock error turns it into an
# envelope line at ppm·1e-6·Δf Hz (a few Hz to tens of Hz: slow clutter or false detections).
# A fold of rank r is refused when its worst-case CIC rejection over a common offset of
# ±FOLD_MAX_CFO_HZ is below FOLD_MIN_REJECTION_DB (≥ 8 dB below the −72 dBc per-tone detection
# floor measured in simulation): with the default rates, ranks 0–4 (≤ −75.6 dB) are refused,
# 5 and beyond (−81 dB … `wide`: rank 10, −94 dB) are accepted. Within FOLD_GUARD_HZ of such a
# fold the pair is refused (the fold lands inside the ±40 kHz acquisition band).
FOLD_MIN_REJECTION_DB = 80.0
FOLD_MAX_CFO_HZ = 20e3
FOLD_GUARD_HZ = 25e3


def _is_multiple(offset_hz: float, step_hz: float) -> bool:
    k = offset_hz / step_hz
    return abs(k - round(k)) < 1e-6


def _is_khz_multiple(offset_hz: float) -> bool:
    return _is_multiple(offset_hz, 1000.0)


@dataclass(frozen=True)
class RadarConfig:
    profile: str = "wide"
    tones_hz: tuple[float, ...] = (868.950e6, 869.950e6)
    # transmit (HackRF)
    tx_center_hz: float = 869.675e6
    tx_sample_rate: int = 2_000_000
    tx_bb_filter_hz: int = 1_750_000
    tx_vga_gain_db: int = 30  # option -x, 0..47
    tx_amp_enable: bool = False  # option -a
    # receive (RTL-SDR)
    rx_center_hz: float = 869.450e6
    rx_sample_rate: int = 2_400_000
    rx_gain_db: float = 20.7  # option -g
    rx_ppm: int = 0
    # processing
    stage1_rate: int = 100_000
    slow_rate: int = 1_000
    frame_len: int = 512
    hop: int = 128
    nfft: int = 1024
    v_min_mps: float = 2.0
    v_max_mps: float = 30.0
    detect_snr_db: float = 13.0
    range_min_snr_db: float = 10.0
    max_range_m: float | None = None  # None -> unambiguous_range_m / 2
    baseline_m: float = 1.0  # distance between antennas
    range_offset_m: float = 0.0  # calibration
    # bonus B3: envelope lines (Hz) ignored in the Doppler search (see DopplerProcessor)
    notch_hz: tuple[float, ...] = ()
    # output
    udp_host: str = "127.0.0.1"
    udp_port: int = 5005

    # ---- derived quantities -------------------------------------------------

    @property
    def n_tones(self) -> int:
        return len(self.tones_hz)

    @property
    def wavelength_m(self) -> float:
        return C / (sum(self.tones_hz) / len(self.tones_hz))

    @property
    def delta_f_hz(self) -> float:
        if len(self.tones_hz) < 2:
            return 0.0
        return float(max(self.tones_hz) - min(self.tones_hz))

    @property
    def unambiguous_range_m(self) -> float:
        df = self.delta_f_hz
        return C / (2.0 * df) if df > 0 else float("inf")

    @property
    def effective_max_range_m(self) -> float:
        if self.max_range_m is not None:
            return float(self.max_range_m)
        return self.unambiguous_range_m / 2.0

    @property
    def rx_offsets_hz(self) -> tuple[float, ...]:
        return tuple(float(t - self.rx_center_hz) for t in self.tones_hz)

    @property
    def tx_offsets_hz(self) -> tuple[float, ...]:
        return tuple(float(t - self.tx_center_hz) for t in self.tones_hz)

    @property
    def doppler_band_hz(self) -> tuple[float, float]:
        lam = self.wavelength_m
        return (2.0 * self.v_min_mps / lam, 2.0 * self.v_max_mps / lam)

    @property
    def chunk_samples(self) -> int:
        return self.rx_sample_rate // 10

    # ---- construction -------------------------------------------------------

    @classmethod
    def from_profile(cls, name: str, **overrides: Any) -> RadarConfig:
        if name not in PROFILES:
            raise ValueError(f"profil inconnu : {name!r} (choix : {', '.join(PROFILES)})")
        params: dict[str, Any] = {"profile": name, **PROFILES[name]}
        params.update(overrides)
        return cls.from_dict(params)

    def to_dict(self) -> dict[str, Any]:
        d = dataclasses.asdict(self)
        d["tones_hz"] = list(self.tones_hz)
        d["notch_hz"] = list(self.notch_hz)
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> RadarConfig:
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"clés de configuration inconnues : {', '.join(sorted(unknown))}")
        params = dict(d)
        for key in ("tones_hz", "notch_hz"):
            if key in params:
                params[key] = tuple(float(t) for t in params[key])
        return cls(**params)

    def replace(self, **changes: Any) -> RadarConfig:
        for key in ("tones_hz", "notch_hz"):
            if key in changes:
                changes[key] = tuple(float(t) for t in changes[key])
        return dataclasses.replace(self, **changes)

    # ---- validation ---------------------------------------------------------

    def validate(self) -> None:
        errors: list[str] = []
        if not self.tones_hz:
            errors.append("au moins un ton est requis")
        if len(set(self.tones_hz)) != len(self.tones_hz):
            errors.append("tons dupliqués : chaque ton doit être distinct")
        # the channelizer needs an integer number of periods over rx_sample_rate // slow_rate
        # samples, i.e. rx offsets multiple of slow_rate (1 kHz by default)
        rx_step = float(self.slow_rate) if self.slow_rate > 0 else 1000.0
        for t, o in zip(self.tones_hz, self.tx_offsets_hz):
            if not _is_khz_multiple(o):
                errors.append(f"ton {t / 1e6:.6f} MHz : décalage émission {o:.1f} Hz non multiple de 1 kHz")
            if abs(o) > 875e3 + 1e-3:
                errors.append(f"ton {t / 1e6:.6f} MHz : |décalage émission| {abs(o) / 1e3:.1f} kHz > 875 kHz")
        for t, o in zip(self.tones_hz, self.rx_offsets_hz):
            if not _is_multiple(o, rx_step):
                errors.append(f"ton {t / 1e6:.6f} MHz : décalage réception {o:.1f} Hz non multiple de {rx_step:g} Hz")
            if abs(o) < 50e3 - 1e-3 or abs(o) > 1e6 + 1e-3:
                errors.append(
                    f"ton {t / 1e6:.6f} MHz : |décalage réception| {abs(o) / 1e3:.1f} kHz hors de [50 kHz ; 1 MHz]"
                )
        if self.stage1_rate <= 0 or self.slow_rate <= 0:
            errors.append("stage1_rate et slow_rate doivent être > 0")
        else:
            if self.rx_sample_rate % self.stage1_rate:
                errors.append(f"rx_sample_rate / stage1_rate = {self.rx_sample_rate}/{self.stage1_rate} non entier")
            if self.stage1_rate % self.slow_rate:
                errors.append(f"stage1_rate / slow_rate = {self.stage1_rate}/{self.slow_rate} non entier")
            elif self.rx_sample_rate > 0 and self.rx_sample_rate % self.stage1_rate == 0:
                errors.extend(self._fold_errors())
        if not (0 < self.hop <= self.frame_len <= self.nfft):
            errors.append(f"il faut 0 < hop ≤ frame_len ≤ nfft (hop={self.hop}, frame_len={self.frame_len}, nfft={self.nfft})")
        if not (0 <= self.tx_vga_gain_db <= 47):
            errors.append(f"tx_vga_gain_db = {self.tx_vga_gain_db} hors de [0 ; 47]")
        if not (0 < self.v_min_mps < self.v_max_mps):
            errors.append(f"il faut 0 < v_min < v_max (v_min={self.v_min_mps}, v_max={self.v_max_mps})")
        for f in self.notch_hz:
            if not (f > 0.0 and f < float("inf")):
                errors.append(f"fréquence de réjection invalide : {f} Hz (doit être > 0)")
        if not (0 < self.udp_port < 65536):
            errors.append(f"port UDP invalide : {self.udp_port}")
        if errors:
            raise ValueError("configuration invalide :\n  - " + "\n  - ".join(errors))

    def fold_rejection_db(self, rank: int) -> float:
        """Worst-case CIC rejection (dB, < 0) of a tone spaced rank·stage1_rate from the wanted
        one, over a common frequency offset in ±FOLD_MAX_CFO_HZ (both signs of the spacing)."""
        from radar.channelizer import CIC_ORDER, _boxcar_gain  # lazy: channelizer imports config

        fs = float(self.rx_sample_rate)
        d1 = self.rx_sample_rate // self.stage1_rate
        cfo = np.linspace(-FOLD_MAX_CFO_HZ, FOLD_MAX_CFO_HZ, 81)
        g0 = np.abs(_boxcar_gain(cfo, d1, fs)) ** CIC_ORDER
        worst = 0.0 if rank == 0 else -math.inf
        for s in (1.0, -1.0):
            g = np.abs(_boxcar_gain(cfo + s * rank * self.stage1_rate, d1, fs)) ** CIC_ORDER
            worst = max(worst, float(np.max(20.0 * np.log10(np.maximum(g, 1e-300) / g0))))
        return worst

    def _fold_errors(self) -> list[str]:
        errors = []
        fs = float(self.rx_sample_rate)
        step = float(self.stage1_rate)
        tones = sorted(set(self.tones_hz))
        for i, a in enumerate(tones):
            for b in tones[i + 1:]:
                df = b - a
                wrapped = abs((df + fs / 2.0) % fs - fs / 2.0)  # spacing as seen at rx_sample_rate
                rank = int(round(wrapped / step))
                if abs(wrapped - rank * step) >= FOLD_GUARD_HZ:
                    continue
                rej = self.fold_rejection_db(rank)
                if rej > -FOLD_MIN_REJECTION_DB:
                    near = (f"à moins de {FOLD_GUARD_HZ / 1e3:g} kHz" if rank == 0 else
                            f"à moins de {FOLD_GUARD_HZ / 1e3:g} kHz de {rank} × stage1_rate ({rank * step / 1e3:g} kHz)")
                    if abs(wrapped - df) > 1e-3:
                        near += f" modulo rx_sample_rate ({fs / 1e6:g} MHz)"
                    errors.append(
                        f"tons {a / 1e6:.6f} et {b / 1e6:.6f} MHz : écart {df / 1e3:.1f} kHz {near} : "
                        f"l'autre ton se replie sur le ton utile après décimation, réjection CIC "
                        f"{max(0.0, -rej):.0f} dB seulement (il faut ≥ {FOLD_MIN_REJECTION_DB:g} dB) — éloigner l'écart des "
                        f"multiples de {step / 1e3:g} kHz (ex. +50 kHz)"
                    )
        return errors


# ---- CLI helpers ----------------------------------------------------------------

def _parse_tones(s: str) -> tuple[float, ...]:
    try:
        tones = tuple(float(x) for x in s.split(",") if x.strip())
    except ValueError:
        raise argparse.ArgumentTypeError(f"liste de tons invalide : {s!r} (ex. 868.95e6,869.95e6)")
    if not tones:
        raise argparse.ArgumentTypeError("liste de tons vide")
    return tones


def _parse_notch(s: str) -> tuple[float, ...]:
    try:
        freqs = tuple(float(x) for x in s.split(",") if x.strip())
    except ValueError:
        raise argparse.ArgumentTypeError(f"liste de fréquences invalide : {s!r} (ex. 50,100)")
    if any(not (f > 0.0 and f < float("inf")) for f in freqs):
        raise argparse.ArgumentTypeError(f"fréquences de réjection > 0 attendues : {s!r}")
    return freqs


# (cli option dest, config field)
_CLI_FIELDS: tuple[tuple[str, str], ...] = (
    ("tones", "tones_hz"),
    ("tx_center", "tx_center_hz"),
    ("rx_center", "rx_center_hz"),
    ("rx_gain", "rx_gain_db"),
    ("tx_gain", "tx_vga_gain_db"),
    ("v_min", "v_min_mps"),
    ("v_max", "v_max_mps"),
    ("snr", "detect_snr_db"),
    ("baseline", "baseline_m"),
    ("range_offset", "range_offset_m"),
    ("notch", "notch_hz"),
    ("host", "udp_host"),
    ("port", "udp_port"),
)


def add_common_args(parser: argparse.ArgumentParser) -> None:
    g = parser.add_argument_group("configuration radar")
    g.add_argument("--profile", choices=sorted(PROFILES), default=None, help="profil de fréquences (défaut : wide)")
    g.add_argument("--tones", type=_parse_tones, default=None, help="tons en Hz, séparés par des virgules")
    g.add_argument("--tx-center", type=float, default=None, help="fréquence centrale HackRF (Hz)")
    g.add_argument("--rx-center", type=float, default=None, help="fréquence centrale RTL-SDR (Hz)")
    g.add_argument("--rx-gain", type=float, default=None, help="gain RTL-SDR (dB)")
    g.add_argument("--tx-gain", type=int, default=None, help="gain VGA HackRF -x (0..47)")
    g.add_argument("--allow-amp", action="store_true", default=None, help="active l'amplificateur HackRF (-a 1)")
    g.add_argument("--v-min", type=float, default=None, help="vitesse radiale minimale (m/s)")
    g.add_argument("--v-max", type=float, default=None, help="vitesse radiale maximale (m/s)")
    g.add_argument("--snr", type=float, default=None, help="seuil de détection (dB)")
    g.add_argument("--baseline", type=float, default=None, help="distance entre antennes (m)")
    g.add_argument("--range-offset", type=float, default=None, help="correction de distance (m)")
    g.add_argument("--notch", type=_parse_notch, default=None, metavar="F1,F2",
                   help="raies d'enveloppe à ignorer (Hz, ±3,9 Hz), ex. 50,100 (défaut : aucune)")
    g.add_argument("--host", default=None, help="hôte UDP destinataire")
    g.add_argument("--port", type=int, default=None, help="port UDP destinataire")
    g.add_argument("--config", metavar="FICHIER.json", default=None, help="fichier de configuration JSON")


def _load_json(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict):
        raise ValueError(f"{path} : un objet JSON est attendu")
    return d


def config_from_args(args: argparse.Namespace) -> RadarConfig:
    """Build a config: profile < --config JSON < ./radar_calib.json < CLI options.

    An explicit --profile that differs from the "profile" key of the --config file wins
    over the file's frequencies (tones_hz, tx_center_hz, rx_center_hz): they belong to the
    other profile. Explicit frequency options (--tones, --tx-center, --rx-center) always win.
    """
    profile = getattr(args, "profile", None)
    config_path = getattr(args, "config", None)
    file_cfg: dict[str, Any] = _load_json(config_path) if config_path else {}

    if profile is None:
        profile = file_cfg.get("profile", "wide")
    elif file_cfg.get("profile", profile) != profile:
        file_cfg = {k: v for k, v in file_cfg.items() if k not in FREQ_KEYS}
    cfg = RadarConfig.from_profile(profile)
    if file_cfg:
        merged = cfg.to_dict()
        merged.update(file_cfg)
        merged["profile"] = profile
        cfg = RadarConfig.from_dict(merged)

    if os.path.isfile(CALIB_FILENAME):
        try:
            calib = _load_json(CALIB_FILENAME)
        except (OSError, ValueError) as e:
            print(f"avertissement : {CALIB_FILENAME} ignoré ({e})", file=sys.stderr)
        else:
            changes = {k: calib[k] for k in CALIB_KEYS if calib.get(k) is not None}
            if changes:
                cfg = cfg.replace(**changes)

    changes = {}
    for dest, field_name in _CLI_FIELDS:
        v = getattr(args, dest, None)
        if v is not None:
            changes[field_name] = v
    if getattr(args, "allow_amp", None):
        changes["tx_amp_enable"] = True
    if changes:
        cfg = cfg.replace(**changes)
    return cfg
