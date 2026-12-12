"""Power -> range calibration: points, fit, and runs/calibration.json (SPEC §7.10)."""

from __future__ import annotations

import json
import math
import os
import tempfile
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pf.model import DEFAULT_MODELS, LogDistanceModel

FILE_VERSION = 1
N_MIN = 1.5
N_MAX = 4.0
N_SINGLE = 2.0
SIGMA_MIN_DB = 4.0
SIGMA_FEW_POINTS_DB = 6.0
DISTINCT_RATIO = 1.10  # ranges within 10 % of each other count as one distance


@dataclass(frozen=True, slots=True)
class CalPoint:
    range_m: float
    p_dbm: float
    p_std_db: float
    n_samples: int
    t: float


def slant_range(ground_m: float, alt_m: float) -> float:
    """Slant range from ground distance and altitude."""
    return math.hypot(ground_m, alt_m)


def _valid_point(p: CalPoint) -> bool:
    return math.isfinite(p.range_m) and p.range_m > 0.0 and math.isfinite(p.p_dbm)


def _fully_finite(p: CalPoint) -> bool:
    """A new point must be finite everywhere: NaN would end up as non-standard JSON (review #17)."""
    return _valid_point(p) and math.isfinite(p.p_std_db) and math.isfinite(p.t)


def _single_distance(ranges: Sequence[float]) -> bool:
    return max(ranges) <= DISTINCT_RATIO * min(ranges)


def fit(points: Sequence[CalPoint], default: LogDistanceModel) -> tuple[LogDistanceModel, str]:
    """Fit P0 (and n when possible) of the log-distance model; return (model, label)."""
    pts = [p for p in points if _valid_point(p)]
    if not pts:
        return default, "default"

    d0 = default.d0_m
    xs = [10.0 * math.log10(p.range_m / d0) for p in pts]  # p = P0 - n*x
    ys = [p.p_dbm for p in pts]
    k = len(pts)

    if _single_distance([p.range_m for p in pts]):
        n = N_SINGLE
        p0 = sum(y + n * x for x, y in zip(xs, ys, strict=True)) / k
        label = "p0"
    else:
        mx = sum(xs) / k
        my = sum(ys) / k
        sxx = sum((x - mx) ** 2 for x in xs)
        sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
        n = -sxy / sxx  # sxx > 0: at least two distinct distances
        if N_MIN <= n <= N_MAX:
            p0 = my + n * mx
            label = "p0+n"
        else:
            n = min(max(n, N_MIN), N_MAX)
            p0 = sum(y + n * x for x, y in zip(xs, ys, strict=True)) / k
            label = "p0+n(clamped)"

    if k >= 3:
        rms = math.sqrt(sum((y - (p0 - n * x)) ** 2 for x, y in zip(xs, ys, strict=True)) / k)
        sigma = max(SIGMA_MIN_DB, rms)
    else:
        sigma = SIGMA_FEW_POINTS_DB
    return LogDistanceModel(p0_dbm=p0, n=n, d0_m=d0, sigma_db=sigma), label


# --- file I/O -----------------------------------------------------------------


def _read_raw(path: Path) -> dict[str, Any] | None:
    """Parsed file content, or None when missing / unreadable / malformed."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("bands"), dict):
        return None
    return data


def _model_from_entry(entry: Any, default: LogDistanceModel | None) -> LogDistanceModel | None:
    if not isinstance(entry, dict):
        return None
    try:
        p0 = float(entry["p0_dbm"])
        n = float(entry.get("n", default.n if default else 2.0))
        d0 = float(entry.get("d0_m", default.d0_m if default else 1.0))
        sigma = float(entry.get("sigma_db", default.sigma_db if default else SIGMA_FEW_POINTS_DB))
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (p0, n, d0, sigma)) or n <= 0 or d0 <= 0 or sigma <= 0:
        return None
    return LogDistanceModel(p0_dbm=p0, n=n, d0_m=d0, sigma_db=sigma)


def _points_from_entry(entry: Any) -> list[CalPoint]:
    if not isinstance(entry, dict) or not isinstance(entry.get("points"), list):
        return []
    out: list[CalPoint] = []
    for raw in entry["points"]:
        try:
            pt = CalPoint(
                range_m=float(raw["range_m"]),
                p_dbm=float(raw["p_dbm"]),
                p_std_db=float(raw.get("p_std_db") or 0.0),  # null (sanitised legacy NaN) -> 0
                n_samples=int(raw.get("n_samples") or 0),
                t=float(raw.get("t") or 0.0),
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if _valid_point(pt):
            # Legacy files may hold NaN metadata (written before allow_nan=False): keep the measurement.
            std = pt.p_std_db if math.isfinite(pt.p_std_db) else 0.0
            t = pt.t if math.isfinite(pt.t) else 0.0
            out.append(CalPoint(pt.range_m, pt.p_dbm, std, pt.n_samples, t))
    return out


def load(path: Path | None) -> dict[str, LogDistanceModel]:
    """Default models overridden by the file's bands; never raises on a bad file."""
    models = dict(DEFAULT_MODELS)
    if path is None:
        return models
    data = _read_raw(Path(path))
    if data is None:
        return models
    for band, entry in data["bands"].items():
        model = _model_from_entry(entry, DEFAULT_MODELS.get(band))
        if model is not None:
            models[str(band)] = model
    return models


def load_points(path: Path) -> dict[str, list[CalPoint]]:
    """Calibration points per band ({} when the file is missing or unreadable)."""
    data = _read_raw(Path(path))
    if data is None:
        return {}
    return {str(band): _points_from_entry(entry) for band, entry in data["bands"].items()}


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _strict_json(obj: Any) -> Any:
    """Non-finite floats (only possible from a legacy file read back) -> null, so allow_nan=False never raises."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _strict_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_strict_json(v) for v in obj]
    return obj


def _write_atomic(path: Path, data: dict[str, Any]) -> None:
    data = _strict_json(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, allow_nan=False)  # strict JSON: the dashboard uses JSON.parse
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _band_entry(model: LogDistanceModel, label: str, points: Sequence[CalPoint]) -> dict[str, Any]:
    return {
        "p0_dbm": model.p0_dbm,
        "n": model.n,
        "d0_m": model.d0_m,
        "sigma_db": model.sigma_db,
        "fit": label,
        "points": [asdict(p) for p in points],
    }


def _load_for_update(path: Path) -> dict[str, Any]:
    data = _read_raw(path)
    if data is None:
        if path.exists():
            # Keep a corrupt file aside rather than silently destroying it.
            try:
                os.replace(path, path.with_name(path.name + ".corrupt"))
            except OSError:
                pass
        data = {"version": FILE_VERSION, "bands": {}}
    return data


def add_point(path: Path, band: str, point: CalPoint) -> LogDistanceModel:
    """Add a point to a band, refit it, write the file atomically; return the new model."""
    if band not in DEFAULT_MODELS:
        raise ValueError(f"unknown band {band!r}")
    if not _fully_finite(point):
        raise ValueError(f"invalid calibration point {point!r}")
    path = Path(path)
    data = _load_for_update(path)
    points = _points_from_entry(data["bands"].get(band)) + [point]
    model, label = fit(points, DEFAULT_MODELS[band])
    data["version"] = FILE_VERSION
    data["updated"] = _now_iso()
    data["bands"][band] = _band_entry(model, label, points)
    _write_atomic(path, data)
    return model


def reset(path: Path, band: str | None = None) -> None:
    """Forget one band's calibration, or all of them when band is None."""
    path = Path(path)
    if band is None:
        if not path.exists():
            return
        data: dict[str, Any] = {"version": FILE_VERSION, "bands": {}}
    else:
        existing = _read_raw(path)
        if existing is None or band not in existing["bands"]:
            return
        data = existing
        del data["bands"][band]
    data["version"] = FILE_VERSION
    data["updated"] = _now_iso()
    _write_atomic(path, data)
