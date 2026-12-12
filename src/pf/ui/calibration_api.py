"""Calibration HTTP API mounted on the fusion server (SPEC §7.13, L10)."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import statistics
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from pf import calibration
from pf.config import band_key
from pf.contract import RsaMsg
from pf.model import DEFAULT_MODELS, LogDistanceModel

log = logging.getLogger("pf.calibration_api")

MIN_SAMPLES = 5
MAX_SECONDS = 120.0


class NotEnoughSamples(ValueError):
    """Fewer than MIN_SAMPLES detected rsa messages with a power in the collection window."""

    def __init__(self, count: int) -> None:
        super().__init__(f"{count} message(s) rsa détecté(s), il en faut au moins {MIN_SAMPLES}")
        self.count = count


def point_from_messages(
    msgs: Iterable[tuple[float, RsaMsg]], ground_m: float, alt_m: float
) -> tuple[str, calibration.CalPoint]:
    """Build a calibration point from (t_rx, RsaMsg) pairs.

    Only detected messages carrying both `p_dbm` and `f_center_hz` count. The band is the majority
    `band_key(f_center_hz)`; only that band's powers are kept. Point = median power, sample std,
    slant range, median arrival time. Raises NotEnoughSamples below MIN_SAMPLES.
    """
    usable: list[tuple[float, str, float]] = [
        (t_rx, band_key(m.f_center_hz), m.p_dbm)
        for t_rx, m in msgs
        if m.detected and m.p_dbm is not None and m.f_center_hz is not None
        and math.isfinite(m.p_dbm) and math.isfinite(m.f_center_hz)
    ]
    if not usable:
        raise NotEnoughSamples(0)
    band = Counter(b for _, b, _ in usable).most_common(1)[0][0]
    kept = [(t_rx, p) for t_rx, b, p in usable if b == band]
    if len(kept) < MIN_SAMPLES:
        raise NotEnoughSamples(len(kept))
    powers = [p for _, p in kept]
    point = calibration.CalPoint(
        range_m=calibration.slant_range(ground_m, alt_m),
        p_dbm=statistics.median(powers),
        p_std_db=statistics.stdev(powers),
        n_samples=len(powers),
        t=statistics.median(t for t, _ in kept),
    )
    return band, point


def _model_dict(model: LogDistanceModel) -> dict[str, float]:
    return {"p0_dbm": model.p0_dbm, "n": model.n, "d0_m": model.d0_m, "sigma_db": model.sigma_db}


def _fit_labels(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        bands = data["bands"]
        return {str(b): str(e.get("fit", "")) for b, e in bands.items() if isinstance(e, dict)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def calibration_summary(path: Path) -> dict[str, Any]:
    """What GET /api/calibration returns: per band, the model in use, its origin and its points."""
    models = calibration.load(path)
    points = calibration.load_points(path)
    labels = _fit_labels(path)
    bands: dict[str, Any] = {}
    for band in sorted(set(models) | set(points)):
        model = models.get(band, DEFAULT_MODELS.get(band))
        if model is None:
            continue
        # Calibrated = the file has this band with points or a fit label; a fitted model that happens to equal
        # the default is still calibrated (review #18). Model comparison only as a fallback (hand-written entry).
        calibrated = band in labels and (
            bool(points.get(band)) or labels[band] not in ("", "default") or model != DEFAULT_MODELS.get(band)
        )
        bands[band] = {
            "model": {
                **_model_dict(model),
                "source": "calibrated" if calibrated else "default",
                "fit": labels.get(band, "default"),
            },
            "points": [asdict(p) for p in points.get(band, [])],
        }
    return {"path": str(path), "bands": bands}


def _apply(request: Request, path: Path) -> None:
    engine = request.app.state.engine
    set_models = getattr(engine, "set_models", None)
    if set_models is not None:
        set_models(calibration.load(path))


class PointRequest(BaseModel):
    ground_m: float = Field(ge=0.0)
    alt_m: float = Field(ge=0.0)
    seconds: float = Field(default=15.0, ge=0.0, le=MAX_SECONDS)
    # Also count messages received up to this many seconds before the request (0 = collect only
    # from now on). Lets a point be taken from what has just been seen, and keeps tests short.
    lookback_s: float = Field(default=0.0, ge=0.0, le=60.0)


class ResetRequest(BaseModel):
    band: str | None = None


def make_router(cal_path: Path) -> APIRouter:
    """Router with GET /api/calibration, POST /api/calibration/point and POST /api/calibration/reset.

    Expects `app.state.engine` (with optional `set_models`) and `app.state.recent_rsa`
    (deque of (t_rx, RsaMsg)) as provided by `pf.ui.server.create_app`.
    """
    cal_path = Path(cal_path)
    router = APIRouter()
    lock = asyncio.Lock()  # file write + engine reload only (never held while a collection waits)
    collecting = {"busy": False}  # one collection at a time; a second one gets 409 at once (review #15.3)

    @router.get("/api/calibration")
    async def get_calibration() -> JSONResponse:
        return JSONResponse(calibration_summary(cal_path))

    @router.post("/api/calibration/point")
    async def add_point(req: PointRequest, request: Request) -> JSONResponse:
        if req.ground_m <= 0.0 and req.alt_m <= 0.0:
            return JSONResponse({"error": "distance nulle"}, status_code=400)
        if collecting["busy"]:
            return JSONResponse(
                {"error": "une collecte de calibration est déjà en cours", "busy": True}, status_code=409
            )
        collecting["busy"] = True  # no await since the check: atomic on the event loop
        try:
            t_start = time.time() - req.lookback_s
            await asyncio.sleep(req.seconds)
            t_end = time.time()
            recent = list(request.app.state.recent_rsa)
        finally:
            collecting["busy"] = False
        window = [(t, m) for t, m in recent if t_start <= t <= t_end]
        try:
            band, point = point_from_messages(window, req.ground_m, req.alt_m)
        except NotEnoughSamples as e:
            return JSONResponse({"error": str(e), "count": e.count}, status_code=409)
        async with lock:
            try:
                model = calibration.add_point(cal_path, band, point)
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            except OSError as e:
                log.exception("cannot write %s", cal_path)
                return JSONResponse({"error": f"écriture impossible : {e}"}, status_code=500)
            _apply(request, cal_path)
        log.info("calibration point %s: %s -> %s", band, point, model)
        return JSONResponse(
            {
                "band": band,
                "point": asdict(point),
                "model": {**_model_dict(model), "fit": _fit_labels(cal_path).get(band, "")},
                "n_points": len(calibration.load_points(cal_path).get(band, [])),
            }
        )

    @router.post("/api/calibration/reset")
    async def reset(request: Request) -> JSONResponse:
        band: str | None = None
        body = await request.body()
        if body.strip():
            try:
                band = ResetRequest.model_validate_json(body).band
            except ValueError:
                return JSONResponse({"error": "corps invalide"}, status_code=400)
        if band is not None and band not in DEFAULT_MODELS:
            return JSONResponse({"error": f"bande inconnue : {band}"}, status_code=400)
        async with lock:
            try:
                calibration.reset(cal_path, band)
            except OSError as e:
                return JSONResponse({"error": f"écriture impossible : {e}"}, status_code=500)
            _apply(request, cal_path)
        return JSONResponse({"ok": True, "band": band})

    return router
