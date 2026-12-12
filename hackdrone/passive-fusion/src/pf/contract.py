"""Frozen UDP contract (SPEC §5): message types, strict encoder, tolerant decoder, UDP helpers."""

from __future__ import annotations

import json
import math
import socket
import time
from dataclasses import dataclass
from typing import Any, ClassVar


class ContractError(ValueError):
    """Raised when a line does not satisfy the contract."""


@dataclass(frozen=True, slots=True)
class RsaMsg:
    t: float | None
    detected: bool
    f_center_hz: float | None = None
    bw_hz: float | None = None
    p_dbm: float | None = None
    range_m: float | None = None
    range_sigma_m: float | None = None
    src: ClassVar[str] = "rsa"


@dataclass(frozen=True, slots=True)
class RadarMsg:
    t: float | None
    detected: bool
    range_m: float | None = None
    range_sigma_m: float | None = None
    doppler_hz: float | None = None
    v_radial_mps: float | None = None
    snr_db: float | None = None
    src: ClassVar[str] = "radar"


Msg = RsaMsg | RadarMsg

# Optional numeric keys in contract order (after "src", "t", "detected"), with rounding:
# an int -> round to that many decimals; None -> round to integer (Hz).
_RSA_FIELDS: tuple[tuple[str, int | None], ...] = (
    ("f_center_hz", None),
    ("bw_hz", None),
    ("p_dbm", 1),
    ("range_m", 1),
    ("range_sigma_m", 1),
)
_RADAR_FIELDS: tuple[tuple[str, int | None], ...] = (
    ("range_m", 1),
    ("range_sigma_m", 1),
    ("doppler_hz", 1),
    ("v_radial_mps", 2),
    ("snr_db", 1),
)
_FIELDS: dict[str, tuple[type, tuple[tuple[str, int | None], ...]]] = {
    "rsa": (RsaMsg, _RSA_FIELDS),
    "radar": (RadarMsg, _RADAR_FIELDS),
}
_T_DECIMALS = 3


def _round(value: float | None, decimals: int | None) -> float | int | None:
    if value is None:
        return None
    v = float(value)
    if not math.isfinite(v):
        return None
    if decimals is None:
        return round(v)
    r = round(v, decimals)
    return 0.0 if r == 0 else r  # avoid "-0.0"


def encode(msg: Msg) -> bytes:
    """One compact JSON line + "\\n", keys in contract order, rounded, NaN/Inf -> null."""
    _, fields = _FIELDS[msg.src]
    obj: dict[str, Any] = {
        "src": msg.src,
        "t": _round(msg.t, _T_DECIMALS),
        "detected": bool(msg.detected),
    }
    for name, decimals in fields:
        obj[name] = _round(getattr(msg, name), decimals)
    return (json.dumps(obj, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def _reject_constant(name: str) -> Any:
    raise ContractError(f"non-finite number not allowed: {name}")


def _number(obj: dict[str, Any], key: str) -> float | None:
    if key not in obj or obj[key] is None:
        return None
    v = obj[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ContractError(f"{key!r} must be a number or null, got {type(v).__name__}")
    f = float(v)
    if not math.isfinite(f):
        raise ContractError(f"{key!r} is not finite")
    return f


def decode(line: bytes | str) -> Msg:
    """Decode one contract line (tolerant reader, SPEC §5.2). Raises ContractError."""
    if isinstance(line, bytes):
        try:
            line = line.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ContractError(f"invalid UTF-8: {e}") from e
    try:
        obj = json.loads(line, parse_constant=_reject_constant)
    except ContractError:
        raise
    except (ValueError, RecursionError) as e:
        raise ContractError(f"invalid JSON: {e}") from e
    if not isinstance(obj, dict):
        raise ContractError(f"expected a JSON object, got {type(obj).__name__}")
    src = obj.get("src")
    if not isinstance(src, str) or src not in _FIELDS:
        raise ContractError(f"unknown src: {src!r}")
    if "detected" not in obj:
        raise ContractError("missing 'detected'")
    detected = obj["detected"]
    if not isinstance(detected, bool):
        raise ContractError(f"'detected' must be a bool, got {type(detected).__name__}")
    cls, fields = _FIELDS[src]
    kwargs = {name: _number(obj, name) for name, _ in fields}
    return cls(t=_number(obj, "t"), detected=detected, **kwargs)


def decode_datagram(data: bytes) -> tuple[list[Msg], int]:
    """Decode every non-empty line of a datagram. Returns (valid messages, number of invalid lines)."""
    msgs: list[Msg] = []
    errors = 0
    for raw in data.split(b"\n"):
        if not raw.strip():
            continue
        try:
            msgs.append(decode(raw))
        except ContractError:
            errors += 1
    return msgs, errors


class UdpSender:
    def __init__(self, host: str, port: int) -> None:
        self._addr = (host, port)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, msg: Msg) -> None:
        self._sock.sendto(encode(msg), self._addr)

    def send_raw(self, obj: dict) -> None:
        """Side channel: compact JSON + "\\n" (NaN not allowed)."""
        data = json.dumps(obj, separators=(",", ":"), allow_nan=False) + "\n"
        self._sock.sendto(data.encode("utf-8"), self._addr)

    def close(self) -> None:
        self._sock.close()


class UdpReceiver:
    """Blocking receiver, for tests and simple CLIs."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind((host, port))
        self.port: int = self._sock.getsockname()[1]

    def recv(self, timeout_s: float) -> tuple[bytes, float] | None:
        """Return (datagram, arrival time.time()) or None on timeout."""
        self._sock.settimeout(max(timeout_s, 0.0) or 1e-6)
        try:
            data = self._sock.recv(65535)
        except (TimeoutError, BlockingIOError):
            return None
        return data, time.time()

    def close(self) -> None:
        self._sock.close()
