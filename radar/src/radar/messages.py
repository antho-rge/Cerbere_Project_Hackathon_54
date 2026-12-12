"""Frozen UDP contract (SPEC §4): build, encode, parse, validate and send radar messages."""

from __future__ import annotations

import json
import math
import socket
import sys
import time
from typing import Any, Iterable

from radar.types import Detection

KEYS = ("src", "t", "detected", "range_m", "range_sigma_m", "doppler_hz", "v_radial_mps", "snr_db")

_LOG_INTERVAL_S = 60.0


def _finite(x: Any) -> float | None:
    """Return float(x) if finite, else None."""
    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _rnd(x: Any, ndigits: int) -> float:
    """Round, replacing non-finite with 0.0 and never returning -0.0."""
    v = _finite(x)
    if v is None:
        return 0.0
    return round(v, ndigits) + 0.0


def detection_to_message(det: Detection) -> dict:
    """Apply §4/§5.6 rules: key order, rounding, 0.0 Doppler and null range when not detected,
    null pairing, no negative range or sigma (published as null: no valid estimate)."""
    detected = bool(det.detected)
    rng = _finite(det.range_m)
    sigma = _finite(det.range_sigma_m)
    if not detected or rng is None or sigma is None or rng < 0 or sigma < 0:
        range_m = sigma_m = None
    else:
        range_m = round(rng, 2) + 0.0
        sigma_m = round(sigma, 2) + 0.0
    if detected:
        doppler = _rnd(det.doppler_hz, 2)
        v_rad = _rnd(det.v_radial_mps, 2)
    else:
        doppler = v_rad = 0.0
    return {
        "src": "radar",
        "t": _rnd(det.t, 3),
        "detected": detected,
        "range_m": range_m,
        "range_sigma_m": sigma_m,
        "doppler_hz": doppler,
        "v_radial_mps": v_rad,
        "snr_db": _rnd(det.snr_db, 1),
    }


def encode(msg: dict) -> bytes:
    """Compact JSON + newline, UTF-8. Raises ValueError on NaN/inf."""
    return (json.dumps(msg, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def parse(line: bytes | str) -> dict:
    """Decode one JSON line into a dict (ValueError if not a JSON object)."""
    if isinstance(line, (bytes, bytearray)):
        line = bytes(line).decode("utf-8")
    obj = json.loads(line)
    if not isinstance(obj, dict):
        raise ValueError("un objet JSON est attendu")
    return obj


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _check_number(msg: dict, key: str) -> None:
    x = msg[key]
    if not _is_number(x):
        raise ValueError(f"{key} : nombre attendu, reçu {x!r}")
    if not math.isfinite(x):
        raise ValueError(f"{key} : valeur non finie ({x!r})")


def validate(msg: dict) -> None:
    """Raise ValueError if msg does not strictly follow the §4 contract."""
    if not isinstance(msg, dict):
        raise ValueError("le message doit être un objet JSON")
    keys = tuple(msg.keys())
    if keys != KEYS:
        missing = [k for k in KEYS if k not in msg]
        extra = [k for k in keys if k not in KEYS]
        if missing:
            raise ValueError(f"clé(s) manquante(s) : {', '.join(missing)}")
        if extra:
            raise ValueError(f"clé(s) en trop : {', '.join(extra)}")
        raise ValueError(f"ordre des clés incorrect : {', '.join(keys)}")
    if msg["src"] != "radar":
        raise ValueError(f"src : \"radar\" attendu, reçu {msg['src']!r}")
    if not isinstance(msg["detected"], bool):
        raise ValueError(f"detected : booléen attendu, reçu {msg['detected']!r}")
    for key in ("t", "doppler_hz", "v_radial_mps", "snr_db"):
        _check_number(msg, key)
    r, s = msg["range_m"], msg["range_sigma_m"]
    if (r is None) != (s is None):
        raise ValueError("range_sigma_m doit être null si et seulement si range_m est null")
    if r is not None:
        _check_number(msg, "range_m")
        _check_number(msg, "range_sigma_m")
        if s < 0:
            raise ValueError(f"range_sigma_m négatif : {s!r}")
        if r < 0:
            raise ValueError(f"range_m négatif : {r!r}")
        if not msg["detected"]:
            raise ValueError("range_m et range_sigma_m doivent être null si detected est faux")
    if not msg["detected"] and (msg["doppler_hz"] != 0 or msg["v_radial_mps"] != 0):
        raise ValueError("doppler_hz et v_radial_mps doivent valoir 0.0 si detected est faux")
    if msg["doppler_hz"] * msg["v_radial_mps"] > 0:
        raise ValueError("doppler_hz et v_radial_mps doivent être de signes opposés (v = −f_D·λ/2)")


class UdpSender:
    """Fire-and-forget UDP sender. Never raises on network errors: counts and logs (≤ 1/min)."""

    def __init__(self, host: str, port: int, mirrors: Iterable[tuple[str, int]] = ()):
        self.targets: list[tuple[str, int]] = [(host, int(port))] + [(h, int(p)) for h, p in mirrors]
        self.sent = 0
        self.errors = 0
        self._last_log = -math.inf
        self._sock: socket.socket | None = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def _log(self, target: tuple[str, int], err: OSError) -> None:
        now = time.monotonic()
        if now - self._last_log >= _LOG_INTERVAL_S:
            self._last_log = now
            print(
                f"radar : erreur d'envoi UDP vers {target[0]}:{target[1]} ({err}) — {self.errors} erreur(s) au total",
                file=sys.stderr,
            )

    def send(self, msg: dict) -> None:
        data = encode(msg)
        if self._sock is None:
            return
        for target in self.targets:
            try:
                self._sock.sendto(data, target)
                self.sent += 1
            except OSError as e:
                self.errors += 1
                self._log(target, e)

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    def __enter__(self) -> UdpSender:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
