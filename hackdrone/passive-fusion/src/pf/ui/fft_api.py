"""Bounded channel selector & extensible FFT/decoding HTTP API mounted on the fusion server."""

from __future__ import annotations

import csv
import functools
import io
import json
import logging
import math
import socket
import time
from collections.abc import Sequence
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from pf.config import SCAN_BANDS_HZ as BANDS_HZ  # pf-detect default bands

log = logging.getLogger("pf.fft_api")

MIN_BANDWIDTH_HZ = 1e6  # minimum selectable channel width (1 MHz)
CONTROL_HOST = "127.0.0.1"

Bands = tuple[tuple[float, float], ...]

# Common drone / ISM frequency shortcuts (MHz) and standard channels.
SHORTCUTS: tuple[dict[str, Any], ...] = (
    {"id": "all", "label": "Toutes", "bands_hz": None, "desc": "Toutes les bandes du récepteur"},
    {"id": "2g4", "label": "2,4 GHz", "bands_hz": [[2.400e9, 2.500e9]], "desc": "2,4 GHz (Wi-Fi, RC, OcuSync)"},
    {"id": "5g8", "label": "5,8 GHz", "bands_hz": [[5.645e9, 5.945e9]], "desc": "5,8 GHz (FPV, DJI, OcuSync)"},
    {"id": "6g", "label": "5,9–6,2 GHz", "bands_hz": [[5.925e9, 6.200e9]], "desc": "Haut de bande (FPV étendu, Wi-Fi 6E)"},
)

# Standard channels inside the 2.4 GHz and 5.8 GHz drone/ISM bands.
CHANNELS: tuple[dict[str, Any], ...] = (
    # 2.4 GHz
    {"id": "2g4_full", "band": "2g4", "label": "2,4 GHz complet (2400–2500 MHz)", "center_hz": 2.450e9, "bw_hz": 100e6, "group": "2,4 GHz — Wi-Fi / RC"},
    {"id": "wifi_ch1", "band": "2g4", "label": "Wi-Fi Ch 1 · 2412 MHz (20 MHz)", "center_hz": 2.412e9, "bw_hz": 20e6, "group": "2,4 GHz — Wi-Fi / RC"},
    {"id": "wifi_ch6", "band": "2g4", "label": "Wi-Fi Ch 6 · 2437 MHz (20 MHz)", "center_hz": 2.437e9, "bw_hz": 20e6, "group": "2,4 GHz — Wi-Fi / RC"},
    {"id": "wifi_ch11", "band": "2g4", "label": "Wi-Fi Ch 11 · 2462 MHz (20 MHz)", "center_hz": 2.462e9, "bw_hz": 20e6, "group": "2,4 GHz — Wi-Fi / RC"},
    # 5.8 GHz — FPV Raceband & DJI / ISM
    {"id": "5g8_ism", "band": "5g8", "label": "5,8 GHz ISM (5725–5885 MHz)", "center_hz": 5.805e9, "bw_hz": 160e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "5g8_full", "band": "5g8", "label": "5,8 GHz complet (5645–6200 MHz)", "center_hz": 5.9225e9, "bw_hz": 555e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "fpv_e1", "band": "5g8", "label": "FPV Bande E1 · 5705 MHz (20 MHz)", "center_hz": 5.705e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "fpv_r3", "band": "5g8", "label": "FPV Raceband R3 · 5732 MHz (20 MHz)", "center_hz": 5.735e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "wifi_149", "band": "5g8", "label": "ISM Ch 149 · 5745 MHz (20 MHz)", "center_hz": 5.745e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "wifi_153", "band": "5g8", "label": "ISM Ch 153 · 5765 MHz (20 MHz)", "center_hz": 5.765e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "fpv_r4", "band": "5g8", "label": "FPV Raceband R4 · 5769 MHz (20 MHz)", "center_hz": 5.769e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "wifi_157", "band": "5g8", "label": "ISM Ch 157 · 5785 MHz (20 MHz)", "center_hz": 5.785e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "dji_5800", "band": "5g8", "label": "DJI / OcuSync · 5800 MHz (20 MHz)", "center_hz": 5.800e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "fpv_r5", "band": "5g8", "label": "FPV Raceband R5 · 5806 MHz (20 MHz)", "center_hz": 5.806e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "wifi_165", "band": "5g8", "label": "ISM Ch 165 · 5825 MHz (20 MHz)", "center_hz": 5.825e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "fpv_r6", "band": "5g8", "label": "FPV Raceband R6 · 5843 MHz (20 MHz)", "center_hz": 5.843e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "fpv_r7", "band": "5g8", "label": "FPV Raceband R7 · 5880 MHz (10 MHz)", "center_hz": 5.880e9, "bw_hz": 10e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    {"id": "fpv_r8", "band": "5g8", "label": "FPV Raceband R8 · 5917 MHz (20 MHz)", "center_hz": 5.917e9, "bw_hz": 20e6, "group": "5,8 GHz — FPV / DJI / ISM"},
    # 5.9-6.2 GHz — extended FPV, Wi-Fi 6E (UNII-5)
    {"id": "hi_full", "band": "5g8", "label": "Haut de bande (5925–6200 MHz)", "center_hz": 6.0625e9, "bw_hz": 275e6, "group": "5,9–6,2 GHz — FPV étendu / Wi-Fi 6E"},
    {"id": "fpv_e8", "band": "5g8", "label": "FPV Bande E8 · 5945 MHz (20 MHz)", "center_hz": 5.945e9, "bw_hz": 20e6, "group": "5,9–6,2 GHz — FPV étendu / Wi-Fi 6E"},
    {"id": "hi_6000", "band": "5g8", "label": "6000–6100 MHz (100 MHz)", "center_hz": 6.050e9, "bw_hz": 100e6, "group": "5,9–6,2 GHz — FPV étendu / Wi-Fi 6E"},
    {"id": "wifi6e_low", "band": "5g8", "label": "Wi-Fi 6E · 6105–6185 MHz (80 MHz)", "center_hz": 6.145e9, "bw_hz": 80e6, "group": "5,9–6,2 GHz — FPV étendu / Wi-Fi 6E"},
)

_CHANNEL_MAP: dict[str, dict[str, Any]] = {c["id"]: c for c in CHANNELS}
_SHORTCUT_MAP: dict[str, dict[str, Any]] = {s["id"]: s for s in SHORTCUTS}


def _clean_bounds(raw: Any) -> Bands:
    """Normalise a list of [lo, hi] frequency segments (Hz), falling back to BANDS_HZ."""
    if not isinstance(raw, (list, tuple)) or not raw:
        return BANDS_HZ
    out: list[tuple[float, float]] = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            continue
        try:
            lo, hi = float(item[0]), float(item[1])
        except (TypeError, ValueError):
            continue
        if math.isfinite(lo) and math.isfinite(hi) and hi > lo:
            out.append((lo, hi))
    if not out:
        return BANDS_HZ
    out.sort()
    merged: list[tuple[float, float]] = [out[0]]
    for lo, hi in out[1:]:
        p_lo, p_hi = merged[-1]
        if lo <= p_hi:
            merged[-1] = (p_lo, max(p_hi, hi))
        else:
            merged.append((lo, hi))
    return tuple(merged)


def active_bounds_hz(spectrum: dict[str, Any] | None) -> Bands:
    """Available frequency bounds (Hz) reported by pf-detect, or default BANDS_HZ."""
    if not isinstance(spectrum, dict):
        return BANDS_HZ
    gb = spectrum.get("grid_bands_hz")
    if isinstance(gb, (list, tuple)) and gb:
        return _clean_bounds(gb)
    f = spectrum.get("f_hz")
    if isinstance(f, list) and len(f) >= 2:
        vals = [float(x) for x in f if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)]
        if len(vals) >= 2:
            vals.sort()
            diffs = [vals[i] - vals[i - 1] for i in range(1, len(vals)) if vals[i] > vals[i - 1]]
            step = sorted(diffs)[len(diffs) >> 1] if diffs else 200e3
            segs: list[tuple[float, float]] = []
            s0 = vals[0]
            for i in range(1, len(vals)):
                if vals[i] - vals[i - 1] > 4.0 * step:
                    segs.append((s0 - step / 2, vals[i - 1] + step / 2))
                    s0 = vals[i]
            segs.append((s0 - step / 2, vals[-1] + step / 2))
            return _clean_bounds(segs)
    return BANDS_HZ


def _fmt_bounds(bounds: Bands) -> str:
    return ", ".join(f"{lo / 1e6:.0f}–{hi / 1e6:.0f} MHz" for lo, hi in bounds)


def bound_bands(
    requested: Sequence[tuple[float, float]],
    bounds_hz: Bands,
    *,
    min_bw_hz: float = MIN_BANDWIDTH_HZ,
) -> tuple[Bands, bool]:
    """Clamp requested frequency bands strictly inside `bounds_hz`.

    Returns `(bounded_bands, clamped)`. Raises `ValueError` if any input is non-finite,
    inverted, or falls completely outside `bounds_hz`.
    """
    if not requested:
        raise ValueError("aucune bande demandée")
    bounds = _clean_bounds(bounds_hz)
    out: list[tuple[float, float]] = []
    clamped = False
    for pair in requested:
        if len(pair) != 2:
            raise ValueError("bande invalide (attendu [début, fin])")
        lo, hi = float(pair[0]), float(pair[1])
        if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
            raise ValueError(f"bornes invalides ({lo / 1e6:.1f}–{hi / 1e6:.1f} MHz : début doit être < fin)")
        hits: list[tuple[float, float]] = []
        for b_lo, b_hi in bounds:
            c_lo = max(lo, b_lo)
            c_hi = min(hi, b_hi)
            if c_hi > c_lo:
                if c_lo != lo or c_hi != hi:
                    clamped = True
                # Enforce minimum width when the containing bound allows it.
                if c_hi - c_lo < min_bw_hz and (b_hi - b_lo) >= min_bw_hz:
                    mid = 0.5 * (c_lo + c_hi)
                    c_lo = max(b_lo, min(mid - min_bw_hz / 2, b_hi - min_bw_hz))
                    c_hi = c_lo + min_bw_hz
                    clamped = True
                hits.append((round(c_lo), round(c_hi)))
        if not hits:
            raise ValueError(
                f"plage {lo / 1e6:.1f}–{hi / 1e6:.1f} MHz hors bornes disponibles ({_fmt_bounds(bounds)})"
            )
        out.extend(hits)
    merged = _clean_bounds(out)
    # If the bounded selection covers every available bound, treat it as full coverage? Keep explicit
    # bounded ranges so callers know exact [lo, hi], while preset "all" sets listen_hz=None.
    return merged, clamped


def _band_covered(lo: float, hi: float, bounds: Bands) -> bool:
    return any(min(hi, b_hi) - max(lo, b_lo) >= MIN_BANDWIDTH_HZ for b_lo, b_hi in bounds)


@functools.lru_cache(maxsize=16)
def _catalog_for_bounds(bounds: Bands) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    shortcuts = []
    for s in SHORTCUTS:
        sb = s["bands_hz"]
        available = True if sb is None else any(_band_covered(lo, hi, bounds) for lo, hi in sb)
        shortcuts.append({**s, "available": available})
    channels = []
    for c in CHANNELS:
        lo = c["center_hz"] - c["bw_hz"] / 2.0
        hi = c["center_hz"] + c["bw_hz"] / 2.0
        channels.append({
            **c,
            "lo_hz": lo,
            "hi_hz": hi,
            "available": _band_covered(lo, hi, bounds),
        })
    return shortcuts, channels


def _control_port(spectrum: dict[str, Any] | None) -> int | None:
    if not isinstance(spectrum, dict):
        return None
    p = spectrum.get("control_port")
    if isinstance(p, int) and not isinstance(p, bool) and 1 <= p <= 65535:
        return p
    return None


def send_control(port: int, payload: dict[str, Any]) -> bool:
    """Best-effort local UDP control packet to pf-detect."""
    try:
        data = (json.dumps(payload, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(data, (CONTROL_HOST, port))
        return True
    except OSError as exc:
        log.warning("control UDP send to %s:%d failed: %s", CONTROL_HOST, port, exc)
        return False


def _match_preset(listen_hz: Bands | None, bounds: Bands) -> str:
    if listen_hz is None:
        return "all"
    if len(listen_hz) == 1:
        lo, hi = listen_hz[0]
        if abs(lo - 2.400e9) <= 2e6 and abs(hi - 2.480e9) <= 2e6:
            return "2g4"
        if abs(lo - 5.725e9) <= 2e6 and abs(hi - 5.885e9) <= 2e6:
            return "5g8"
    if listen_hz == bounds:
        return "all"
    return "custom"


def channel_snapshot(hub: Any) -> dict[str, Any]:
    """Serializable channel state for GET /api/channel and WS payloads."""
    spec = hub.spectrum
    bounds = active_bounds_hz(spec)
    ctrl_port = _control_port(spec)
    # Prefer live listen_hz echoed by pf-detect when available, else hub's requested selection.
    listen_raw = hub.channel.get("listen_hz")
    if isinstance(spec, dict) and "listen_hz" in spec:
        listen_raw = spec.get("listen_hz")
    listen: Bands | None = None
    if isinstance(listen_raw, (list, tuple)) and listen_raw:
        listen = _clean_bounds(listen_raw)
    preset = _match_preset(listen, bounds)
    shortcuts, channels = _catalog_for_bounds(bounds)
    full_spectrum = bool(spec.get("full_spectrum")) if isinstance(spec, dict) else False
    full_supported = bool(spec.get("full_spectrum_supported")) if isinstance(spec, dict) else False
    rx_bounds = spec.get("receiver_bounds_hz") if isinstance(spec, dict) else None
    return {
        "bounds_hz": [[round(lo), round(hi)] for lo, hi in bounds],
        "listen_hz": None if listen is None else [[round(lo), round(hi)] for lo, hi in listen],
        "preset": preset,
        "channel_id": hub.channel.get("channel_id"),
        "control_connected": ctrl_port is not None,
        "full_spectrum": full_spectrum,
        "full_spectrum_supported": full_supported,
        "receiver_bounds_hz": rx_bounds,
        "shortcuts": shortcuts,
        "channels": channels,
    }


class ChannelRequest(BaseModel):
    preset: str | None = None
    channel_id: str | None = None
    bands_hz: list[list[float]] | None = None
    lo_mhz: float | None = None
    hi_mhz: float | None = None
    center_mhz: float | None = None
    bw_mhz: float | None = Field(default=None, gt=0.0)


class FullSpectrumRequest(BaseModel):
    enabled: bool


class RoiRequest(BaseModel):
    f_lo_hz: float | None = None
    f_hi_hz: float | None = None
    decoder: str | None = None
    armed: bool = False
    note: str | None = None


def make_fft_router() -> APIRouter:
    """Router for bounded channel selection, FFT ROI, and snapshot export."""
    router = APIRouter()

    @router.get("/api/channel")
    async def get_channel(request: Request) -> JSONResponse:
        return JSONResponse(channel_snapshot(request.app.state.hub))

    @router.post("/api/channel")
    async def set_channel(req: ChannelRequest, request: Request) -> JSONResponse:
        hub = request.app.state.hub
        bounds = active_bounds_hz(hub.spectrum)
        clamped = False
        channel_id: str | None = None
        target: Bands | None = None

        try:
            if req.preset is not None:
                sc = _SHORTCUT_MAP.get(req.preset)
                if sc is None:
                    raise ValueError(f"raccourci inconnu : {req.preset!r}")
                if sc["bands_hz"] is None:
                    target = None
                else:
                    target, clamped = bound_bands([(a, b) for a, b in sc["bands_hz"]], bounds)
            elif req.channel_id is not None:
                ch = _CHANNEL_MAP.get(req.channel_id)
                if ch is None:
                    raise ValueError(f"canal inconnu : {req.channel_id!r}")
                lo = ch["center_hz"] - ch["bw_hz"] / 2.0
                hi = ch["center_hz"] + ch["bw_hz"] / 2.0
                target, clamped = bound_bands([(lo, hi)], bounds)
                channel_id = ch["id"]
            elif req.bands_hz is not None:
                if len(req.bands_hz) == 0:
                    target = None
                else:
                    pairs = [(float(b[0]), float(b[1])) for b in req.bands_hz if len(b) == 2]
                    if len(pairs) != len(req.bands_hz):
                        raise ValueError("format bands_hz invalide (attendu [[lo_hz, hi_hz], ...])")
                    target, clamped = bound_bands(pairs, bounds)
            elif req.lo_mhz is not None and req.hi_mhz is not None:
                target, clamped = bound_bands([(req.lo_mhz * 1e6, req.hi_mhz * 1e6)], bounds)
            elif req.center_mhz is not None and req.bw_mhz is not None:
                half = (req.bw_mhz * 1e6) / 2.0
                c = req.center_mhz * 1e6
                target, clamped = bound_bands([(c - half, c + half)], bounds)
            else:
                target = None
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

        listen_list = None if target is None else [[round(lo), round(hi)] for lo, hi in target]
        hub.channel = {
            "listen_hz": listen_list,
            "channel_id": channel_id,
            "updated_at": time.time(),
        }
        # Optimistically mirror in hub.spectrum so immediate GET/WS reflects the change before next sweep.
        if isinstance(hub.spectrum, dict) and "listen_hz" in hub.spectrum:
            hub.spectrum = {**hub.spectrum, "listen_hz": listen_list}

        port = _control_port(hub.spectrum)
        sent = send_control(port, {"cmd": "set_listen", "bands_hz": listen_list}) if port is not None else False
        hub.broadcast_fft()
        hub.tick(time.time())
        snap = channel_snapshot(hub)
        return JSONResponse({**snap, "clamped": clamped, "forwarded": sent})

    @router.post("/api/detect/relearn")
    async def relearn(request: Request) -> JSONResponse:
        """Ask pf-detect to drop its reference and learn a new one (no drone on)."""
        hub = request.app.state.hub
        port = _control_port(hub.spectrum)
        if port is None:
            return JSONResponse(
                {"error": "pf-detect injoignable (pas lancé, ou --control-port -1) : relancer pf-detect sans --ref"},
                status_code=503,
            )
        if not send_control(port, {"cmd": "relearn"}):
            return JSONResponse({"error": "envoi de la commande à pf-detect impossible"}, status_code=502)
        return JSONResponse({"forwarded": True})

    @router.post("/api/detect/full-spectrum")
    async def set_full_spectrum(req: FullSpectrumRequest, request: Request) -> JSONResponse:
        """Toggle full-spectrum sweeping on pf-detect (RSA306B / HackRF)."""
        hub = request.app.state.hub
        spec = hub.spectrum
        port = _control_port(spec)
        if port is None:
            return JSONResponse(
                {"error": "pf-detect injoignable (pas lancé, ou --control-port -1)"},
                status_code=503,
            )
        if not (isinstance(spec, dict) and spec.get("full_spectrum_supported")):
            return JSONResponse(
                {"error": "Plein spectre disponible uniquement avec un récepteur réel (RSA306B ou HackRF)."},
                status_code=400,
            )
        if not send_control(port, {"cmd": "set_full_spectrum", "enabled": bool(req.enabled)}):
            return JSONResponse({"error": "envoi de la commande à pf-detect impossible"}, status_code=502)
        hub.channel = {"listen_hz": None, "channel_id": None, "updated_at": time.time()}
        if isinstance(hub.spectrum, dict):
            updated = {**hub.spectrum, "full_spectrum": bool(req.enabled), "listen_hz": None}
            rx_bounds = hub.spectrum.get("receiver_bounds_hz")
            if req.enabled and isinstance(rx_bounds, list) and len(rx_bounds) == 2:
                updated["grid_bands_hz"] = [rx_bounds]
            hub.spectrum = updated
        hub.broadcast_fft()
        hub.tick(time.time())
        return JSONResponse({**channel_snapshot(hub), "forwarded": True})

    @router.get("/api/fft/roi")
    async def get_roi(request: Request) -> JSONResponse:
        hub = request.app.state.hub
        return JSONResponse({"roi": hub.roi, "bounds_hz": [[round(a), round(b)] for a, b in active_bounds_hz(hub.spectrum)]})

    @router.post("/api/fft/roi")
    async def set_roi(req: RoiRequest, request: Request) -> JSONResponse:
        hub = request.app.state.hub
        bounds = active_bounds_hz(hub.spectrum)
        if req.f_lo_hz is None or req.f_hi_hz is None:
            hub.roi = None
            hub.broadcast_fft()
            return JSONResponse({"roi": None, "clamped": False})
        try:
            bounded, clamped = bound_bands([(req.f_lo_hz, req.f_hi_hz)], bounds, min_bw_hz=200e3)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        lo, hi = bounded[0]
        hub.roi = {
            "f_lo_hz": round(lo),
            "f_hi_hz": round(hi),
            "f_center_hz": round(0.5 * (lo + hi)),
            "bw_hz": round(hi - lo),
            "decoder": req.decoder,
            "armed": bool(req.armed),
            "note": req.note,
            "updated_at": round(time.time(), 3),
        }
        hub.broadcast_fft()
        return JSONResponse({"roi": hub.roi, "clamped": clamped})

    @router.get("/api/fft/snapshot")
    async def get_snapshot(
        request: Request,
        format: str = "json",
        f_lo_hz: float | None = None,
        f_hi_hz: float | None = None,
    ):
        hub = request.app.state.hub
        spec = hub.spectrum
        if not isinstance(spec, dict) or not isinstance(spec.get("f_hz"), list):
            return JSONResponse({"error": "aucun spectre disponible"}, status_code=404)
        f_hz = spec.get("f_hz") or []
        p_dbm = spec.get("p_dbm") or []
        ref_dbm = spec.get("ref_dbm")
        n = min(len(f_hz), len(p_dbm))
        indices = []
        for i in range(n):
            fv = f_hz[i]
            if not isinstance(fv, (int, float)):
                continue
            if f_lo_hz is not None and fv < f_lo_hz:
                continue
            if f_hi_hz is not None and fv > f_hi_hz:
                continue
            indices.append(i)
        out_f = [f_hz[i] for i in indices]
        out_p = [p_dbm[i] for i in indices]
        out_ref = [ref_dbm[i] for i in indices] if isinstance(ref_dbm, list) and len(ref_dbm) >= n else None

        if format.lower() == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["f_hz", "f_mhz", "p_dbm", "ref_dbm", "excess_db"])
            for k, fv in enumerate(out_f):
                pv = out_p[k]
                rv = out_ref[k] if out_ref is not None else None
                ex = round(pv - rv, 2) if isinstance(pv, (int, float)) and isinstance(rv, (int, float)) else ""
                writer.writerow([fv, round(fv / 1e6, 4), "" if pv is None else pv, "" if rv is None else rv, ex])
            return PlainTextResponse(
                buf.getvalue(),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": 'attachment; filename="fft-snapshot.csv"'},
            )

        return JSONResponse({
            "t": spec.get("t"),
            "backend": spec.get("backend"),
            "calibrated": spec.get("calibrated"),
            "bin_hz": spec.get("bin_hz"),
            "rbw_hz": spec.get("rbw_hz"),
            "sweep_hz": spec.get("sweep_hz"),
            "channel": channel_snapshot(hub),
            "roi": hub.roi,
            "emitters": spec.get("emitters"),
            "f_hz": out_f,
            "p_dbm": out_p,
            "ref_dbm": out_ref,
        })

    return router
