from __future__ import annotations

import base64
import math
from dataclasses import dataclass, field
from enum import Enum

import numpy as np

EARTH_RADIUS_M = 6_371_000.0
SPEED_OF_LIGHT_M_S = 299_792_458.0
DB_PER_DECADE = 10.0
CHI2_2DOF_90 = 4.605170185988091
DEFAULT_RSSI_SIGMA_DB = 7.0
DEFAULT_HEADING_SIGMA_DEG = 12.0
DEFAULT_BEARING_OUTLIER_RATE = 0.1
DEFAULT_PATH_LOSS_EXPONENT = 2.3
DEFAULT_EMITTER_HEIGHTS_M = (1.5, 40.0, 100.0)
DEFAULT_RECEIVER_HEIGHT_M = 1.5
DEFAULT_GRID_CELLS = 101
MIN_GRID_HALF_SIZE_M = 400.0
GRID_MARGIN_FACTOR = 2.0
MIN_DISTANCE_M = 1.0
MIN_RSS_MEASUREMENTS = 3
MIN_BEARINGS = 2


@dataclass(frozen=True)
class Grid:
    x_m: np.ndarray
    y_m: np.ndarray

    @property
    def cell_m(self) -> float:
        return float(self.x_m[1] - self.x_m[0])

    @property
    def shape(self) -> tuple[int, int]:
        return (self.y_m.size, self.x_m.size)

    def cell_centers(self) -> tuple[np.ndarray, np.ndarray]:
        return np.meshgrid(self.x_m, self.y_m)

    @staticmethod
    def square(center_x_m: float, center_y_m: float, half_size_m: float, cells: int) -> Grid:
        offsets = np.linspace(-half_size_m, half_size_m, cells)
        return Grid(center_x_m + offsets, center_y_m + offsets)


@dataclass(frozen=True)
class PropagationModel:
    path_loss_exponent: float = DEFAULT_PATH_LOSS_EXPONENT
    emitter_heights_m: tuple[float, ...] = DEFAULT_EMITTER_HEIGHTS_M
    receiver_height_m: float = DEFAULT_RECEIVER_HEIGHT_M


@dataclass(frozen=True)
class Summary:
    mean_x_m: float
    mean_y_m: float
    peak_x_m: float
    peak_y_m: float
    cep50_m: float
    cep90_m: float
    ellipse_major_m: float
    ellipse_minor_m: float
    ellipse_azimuth_deg: float

    @property
    def is_multimodal(self) -> bool:
        return math.hypot(self.mean_x_m - self.peak_x_m, self.mean_y_m - self.peak_y_m) > self.cep50_m


@dataclass(frozen=True)
class LocalFrame:
    origin_lat: float
    origin_lon: float

    def to_xy(self, lat: float, lon: float) -> tuple[float, float]:
        x = math.radians(lon - self.origin_lon) * EARTH_RADIUS_M * math.cos(math.radians(self.origin_lat))
        y = math.radians(lat - self.origin_lat) * EARTH_RADIUS_M
        return x, y

    def to_latlon(self, x_m: float, y_m: float) -> tuple[float, float]:
        lat = self.origin_lat + math.degrees(y_m / EARTH_RADIUS_M)
        lon = self.origin_lon + math.degrees(x_m / (EARTH_RADIUS_M * math.cos(math.radians(self.origin_lat))))
        return lat, lon


def slant_distances(grid: Grid, nodes_xy: np.ndarray, height_difference_m: float) -> np.ndarray:
    cells_x, cells_y = grid.cell_centers()
    dx = cells_x[None, :, :] - nodes_xy[:, 0, None, None]
    dy = cells_y[None, :, :] - nodes_xy[:, 1, None, None]
    return np.maximum(np.sqrt(dx * dx + dy * dy + height_difference_m**2), MIN_DISTANCE_M)


def unknown_offset_log_likelihood(residuals: np.ndarray, sigmas: np.ndarray) -> np.ndarray:
    weights = 1.0 / np.square(sigmas)[:, None, None]
    weighted_mean = (weights * residuals).sum(axis=0) / weights.sum(axis=0)
    return -0.5 * (weights * np.square(residuals - weighted_mean)).sum(axis=0)


def log_mean_exp(stack: list[np.ndarray]) -> np.ndarray:
    stacked = np.stack(stack)
    peak = stacked.max(axis=0)
    return peak + np.log(np.exp(stacked - peak).mean(axis=0))


def rss_log_likelihood(grid: Grid, nodes_xy: np.ndarray, rss_db: np.ndarray, sigma_db: np.ndarray,
                       model: PropagationModel) -> np.ndarray:
    per_height = []
    for emitter_height in model.emitter_heights_m:
        distances = slant_distances(grid, nodes_xy, emitter_height - model.receiver_height_m)
        residuals = rss_db[:, None, None] + DB_PER_DECADE * model.path_loss_exponent * np.log10(distances)
        per_height.append(unknown_offset_log_likelihood(residuals, sigma_db))
    return log_mean_exp(per_height)


def bearing_log_likelihood(grid: Grid, nodes_xy: np.ndarray, bearing_deg: np.ndarray, sigma_deg: np.ndarray,
                           outlier_rate: float = DEFAULT_BEARING_OUTLIER_RATE) -> np.ndarray:
    cells_x, cells_y = grid.cell_centers()
    total = np.zeros(grid.shape)
    for (node_x, node_y), measured, sigma in zip(nodes_xy, bearing_deg, sigma_deg):
        predicted = np.degrees(np.arctan2(cells_x - node_x, cells_y - node_y))
        error_rad = np.radians((measured - predicted + 180.0) % 360.0 - 180.0)
        sigma_rad = math.radians(sigma)
        inlier = np.exp(-0.5 * np.square(error_rad / sigma_rad)) / (math.sqrt(2 * math.pi) * sigma_rad)
        total += np.log((1.0 - outlier_rate) * inlier + outlier_rate / (2 * math.pi))
    return total


def tdoa_log_likelihood(grid: Grid, nodes_xy: np.ndarray, arrival_s: np.ndarray, sigma_s: np.ndarray,
                        model: PropagationModel) -> np.ndarray:
    per_height = []
    for emitter_height in model.emitter_heights_m:
        distances = slant_distances(grid, nodes_xy, emitter_height - model.receiver_height_m)
        residuals = arrival_s[:, None, None] - distances / SPEED_OF_LIGHT_M_S
        per_height.append(unknown_offset_log_likelihood(residuals, sigma_s))
    return log_mean_exp(per_height)


def normalize(log_likelihood: np.ndarray) -> np.ndarray:
    weights = np.exp(log_likelihood - log_likelihood.max())
    return weights / weights.sum()


def summarize(grid: Grid, posterior: np.ndarray) -> Summary:
    cells_x, cells_y = grid.cell_centers()
    mean_x = float((posterior * cells_x).sum())
    mean_y = float((posterior * cells_y).sum())
    peak_row, peak_col = np.unravel_index(np.argmax(posterior), posterior.shape)
    radii = np.hypot(cells_x - mean_x, cells_y - mean_y).ravel()
    order = np.argsort(radii)
    cumulative = np.cumsum(posterior.ravel()[order])
    sorted_radii = radii[order]
    cep50 = float(sorted_radii[np.searchsorted(cumulative, 0.5)]) + grid.cell_m / 2
    cep90 = float(sorted_radii[min(np.searchsorted(cumulative, 0.9), cumulative.size - 1)]) + grid.cell_m / 2
    major, minor, azimuth = confidence_ellipse(cells_x - mean_x, cells_y - mean_y, posterior)
    return Summary(mean_x, mean_y, float(grid.x_m[peak_col]), float(grid.y_m[peak_row]),
                   cep50, cep90, major, minor, azimuth)


def confidence_ellipse(dx: np.ndarray, dy: np.ndarray, posterior: np.ndarray) -> tuple[float, float, float]:
    covariance = np.array([[(posterior * dx * dx).sum(), (posterior * dx * dy).sum()],
                           [(posterior * dx * dy).sum(), (posterior * dy * dy).sum()]])
    eigenvalues, eigenvectors = np.linalg.eigh(covariance)
    scale = math.sqrt(CHI2_2DOF_90)
    major_vector = eigenvectors[:, 1]
    azimuth = math.degrees(math.atan2(major_vector[0], major_vector[1])) % 180.0
    return (scale * math.sqrt(max(eigenvalues[1], 0.0)), scale * math.sqrt(max(eigenvalues[0], 0.0)), azimuth)


class Render(Enum):
    BEARINGS = "faisceaux"
    ZONE = "zone"
    ELLIPSE = "ellipse"
    POINT = "point"


POINT_MAX_CEP90_M = 30.0
ELLIPSE_MAX_CEP90_M = 150.0
MIN_BEARINGS_FOR_POINT = 3


def choose_render(summary: Summary, rss_count: int, bearing_count: int) -> Render:
    if rss_count < MIN_RSS_MEASUREMENTS and bearing_count < MIN_BEARINGS:
        return Render.BEARINGS
    if summary.is_multimodal or summary.cep90_m > ELLIPSE_MAX_CEP90_M:
        return Render.ZONE
    if summary.cep90_m <= POINT_MAX_CEP90_M and bearing_count >= MIN_BEARINGS_FOR_POINT:
        return Render.POINT
    return Render.ELLIPSE


@dataclass
class Measurement:
    lat: float
    lon: float
    rssi_db: float | None = None
    sigma_db: float = DEFAULT_RSSI_SIGMA_DB
    heading_deg: float | None = None
    heading_sigma_deg: float = DEFAULT_HEADING_SIGMA_DEG

    @staticmethod
    def from_json(raw: dict) -> Measurement:
        return Measurement(
            lat=float(raw["lat"]),
            lon=float(raw["lon"]),
            rssi_db=raw.get("rssiDb"),
            sigma_db=float(raw.get("sigmaDb", raw.get("sigma", DEFAULT_RSSI_SIGMA_DB))),
            heading_deg=raw.get("headingDeg"),
            heading_sigma_deg=float(raw.get("headingSigmaDeg", DEFAULT_HEADING_SIGMA_DEG)),
        )


@dataclass
class LocateOptions:
    model: PropagationModel = field(default_factory=PropagationModel)
    cells: int = DEFAULT_GRID_CELLS
    half_size_m: float | None = None
    bearing_outlier_rate: float = DEFAULT_BEARING_OUTLIER_RATE


class NotEnoughMeasurements(ValueError):
    pass


def locate(raw_measurements: list[dict], options: LocateOptions | None = None) -> dict:
    options = options or LocateOptions()
    measurements = [Measurement.from_json(raw) for raw in raw_measurements]
    rss = [m for m in measurements if m.rssi_db is not None]
    bearings = [m for m in measurements if m.heading_deg is not None]
    if len(rss) < MIN_RSS_MEASUREMENTS and len(bearings) < MIN_BEARINGS:
        raise NotEnoughMeasurements("il faut 3 RSSI ou 2 relèvements")
    frame = LocalFrame(float(np.mean([m.lat for m in measurements])), float(np.mean([m.lon for m in measurements])))
    grid = build_grid(measurements, frame, options)
    log_likelihood = np.zeros(grid.shape)
    if len(rss) >= MIN_RSS_MEASUREMENTS:
        log_likelihood += rss_log_likelihood(
            grid, project(rss, frame), np.array([m.rssi_db for m in rss], dtype=float),
            np.array([m.sigma_db for m in rss]), options.model)
    if bearings:
        log_likelihood += bearing_log_likelihood(
            grid, project(bearings, frame), np.array([m.heading_deg for m in bearings], dtype=float),
            np.array([m.heading_sigma_deg for m in bearings]), options.bearing_outlier_rate)
    posterior = normalize(log_likelihood)
    return to_track_fields(grid, posterior, summarize(grid, posterior), frame, len(rss), len(bearings))


def project(measurements: list[Measurement], frame: LocalFrame) -> np.ndarray:
    return np.array([frame.to_xy(m.lat, m.lon) for m in measurements])


def build_grid(measurements: list[Measurement], frame: LocalFrame, options: LocateOptions) -> Grid:
    nodes = project(measurements, frame)
    spread = float(np.max(np.hypot(nodes[:, 0], nodes[:, 1]))) if len(nodes) else 0.0
    half_size = options.half_size_m or max(MIN_GRID_HALF_SIZE_M, GRID_MARGIN_FACTOR * spread)
    return Grid.square(0.0, 0.0, half_size, options.cells)


def to_track_fields(grid: Grid, posterior: np.ndarray, summary: Summary, frame: LocalFrame,
                    rss_count: int, bearing_count: int) -> dict:
    lat, lon = frame.to_latlon(summary.mean_x_m, summary.mean_y_m)
    peak_lat, peak_lon = frame.to_latlon(summary.peak_x_m, summary.peak_y_m)
    origin_lat, origin_lon = frame.to_latlon(grid.x_m[0] - grid.cell_m / 2, grid.y_m[0] - grid.cell_m / 2)
    return {
        "estimate": {
            "lat": lat, "lon": lon,
            "cep50M": round(summary.cep50_m, 1), "cep90M": round(summary.cep90_m, 1),
            "ellipse90": {"majorM": round(summary.ellipse_major_m, 1), "minorM": round(summary.ellipse_minor_m, 1),
                          "azimuthDeg": round(summary.ellipse_azimuth_deg, 1)},
            "peakLat": peak_lat, "peakLon": peak_lon,
            "multimodal": summary.is_multimodal,
            "inputs": {"rss": rss_count, "bearings": bearing_count},
        },
        "heatmap": {
            "originLat": origin_lat, "originLon": origin_lon, "cellM": round(grid.cell_m, 3),
            "cols": grid.shape[1], "rows": grid.shape[0], "valuesB64": encode_heatmap(posterior),
            "level50": highest_density_level(posterior, 0.5), "level90": highest_density_level(posterior, 0.9),
        },
        "renderHint": choose_render(summary, rss_count, bearing_count).value,
    }


def encode_heatmap(posterior: np.ndarray) -> str:
    return base64.b64encode(to_bytes(posterior).tobytes()).decode("ascii")


def to_bytes(posterior: np.ndarray) -> np.ndarray:
    return np.round(255.0 * posterior / posterior.max()).astype(np.uint8)


def highest_density_level(posterior: np.ndarray, mass: float) -> int:
    descending = np.sort(posterior.ravel())[::-1]
    cutoff = descending[min(np.searchsorted(np.cumsum(descending), mass), descending.size - 1)]
    return int(round(255.0 * cutoff / posterior.max()))
