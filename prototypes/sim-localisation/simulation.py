from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from fusion import (
    SPEED_OF_LIGHT_M_S,
    Grid,
    PropagationModel,
    bearing_log_likelihood,
    normalize,
    rss_log_likelihood,
    summarize,
    tdoa_log_likelihood,
)

OUTPUT_DIR = Path(__file__).parent / "sorties"
FREE_SPACE_LOSS_AT_1M_868MHZ_DB = 31.2
RECEIVER_HEIGHT_M = 1.5
GRID_CELLS = 121
GRID_MARGIN = 0.25
MIN_NODE_SPACING_FRACTION = 0.25
NANOSECOND = 1e-9


@dataclass(frozen=True)
class Scenario:
    key: str
    label: str
    exponent_true: tuple[float, float]
    exponent_model: float
    shadowing_db: float
    emitter_height_m: tuple[float, float]
    model_heights_m: tuple[float, ...]
    rician_k: float
    excess_delay_ns: float


@dataclass(frozen=True)
class Errors:
    calibration_db: float = 3.0
    body_db: float = 2.0
    gps_m: float = 4.0
    bearing_deg: float = 10.0
    bearing_outlier_rate: float = 0.1
    packets_averaged: int = 20
    tdoa_bandwidth_ns: float = 50.0
    tx_dbm: float = 14.0
    sensitivity_dbm: float = -105.0


SCENARIOS = {
    "vol": Scenario("vol", "émetteur en vol (ligne de vue)", (1.9, 2.4), 2.1, 4.0, (30.0, 120.0),
                    (30.0, 75.0, 120.0), 10.0, 10.0),
    "sol": Scenario("sol", "émetteur au sol (pilote)", (2.6, 3.4), 3.0, 7.0, (1.0, 2.0),
                    (1.5,), 0.0, 80.0),
}

SYNC_LEVELS_S = {"TDOA 1 ms": 1e-3, "TDOA 10 µs": 10e-6, "TDOA 100 ns": 100e-9}
NO_INFORMATION = "Sans mesure (centre)"
METHODS = [NO_INFORMATION, "RSS", "Relèvements", "RSS + relèvements", *SYNC_LEVELS_S]


@dataclass
class Trial:
    nodes_true: np.ndarray
    nodes_reported: np.ndarray
    emitter: np.ndarray
    emitter_height: float
    exponent: float
    rss_db: np.ndarray
    bearings_deg: np.ndarray
    arrival_s: dict[str, np.ndarray]
    heard: np.ndarray
    shares_calibration: bool


def place_fixed_nodes(rng: np.random.Generator, count: int, zone_m: float) -> np.ndarray:
    min_spacing = MIN_NODE_SPACING_FRACTION * zone_m
    while True:
        nodes = rng.uniform(0, zone_m, size=(count, 2))
        gaps = np.hypot(*(nodes[:, None, :] - nodes[None, :, :]).transpose(2, 0, 1))
        if np.all(gaps[np.triu_indices(count, 1)] >= min_spacing):
            return nodes


def place_walking_operator(rng: np.random.Generator, stops: int, zone_m: float) -> np.ndarray:
    leg = min(0.5 * zone_m, 300.0)
    start = rng.uniform(0, zone_m, size=2)
    heading = rng.uniform(0, 2 * math.pi)
    turn = heading + rng.choice([-1, 1]) * math.pi / 2
    first = [start + t * leg * np.array([math.cos(heading), math.sin(heading)]) for t in np.linspace(0, 1, stops // 2)]
    corner = first[-1]
    second = [corner + t * leg * np.array([math.cos(turn), math.sin(turn)])
              for t in np.linspace(0, 1, stops - stops // 2 + 1)[1:]]
    return np.array(first + second)


def averaged_fading_db(rng: np.random.Generator, count: int, rician_k: float, packets: int) -> np.ndarray:
    line_of_sight = math.sqrt(rician_k / (rician_k + 1))
    scatter = math.sqrt(1 / (2 * (rician_k + 1)))
    gains = line_of_sight + scatter * (rng.standard_normal((count, packets)) + 1j * rng.standard_normal((count, packets)))
    return 10 * np.log10(np.mean(np.abs(gains) ** 2, axis=1))


def simulate_trial(rng: np.random.Generator, scenario: Scenario, errors: Errors, nodes_true: np.ndarray,
                   zone_m: float, shares_calibration: bool) -> Trial:
    count = len(nodes_true)
    emitter = rng.uniform(0, zone_m, size=2)
    emitter_height = rng.uniform(*scenario.emitter_height_m)
    exponent = rng.uniform(*scenario.exponent_true)
    horizontal = emitter[None, :] - nodes_true
    distance = np.sqrt((horizontal**2).sum(axis=1) + (emitter_height - RECEIVER_HEIGHT_M) ** 2)
    calibration = (np.full(count, rng.normal(0, errors.calibration_db)) if shares_calibration
                   else rng.normal(0, errors.calibration_db, count))
    rss = (errors.tx_dbm - FREE_SPACE_LOSS_AT_1M_868MHZ_DB - 10 * exponent * np.log10(distance)
           + rng.normal(0, scenario.shadowing_db, count) + calibration + rng.normal(0, errors.body_db, count)
           + averaged_fading_db(rng, count, scenario.rician_k, errors.packets_averaged))
    true_bearing = np.degrees(np.arctan2(horizontal[:, 0], horizontal[:, 1]))
    is_outlier = rng.random(count) < errors.bearing_outlier_rate
    bearings = np.where(is_outlier, rng.uniform(-180, 180, count), true_bearing + rng.normal(0, errors.bearing_deg, count))
    emission_time = rng.uniform(0, 1)
    excess = rng.exponential(scenario.excess_delay_ns * NANOSECOND, count)
    bandwidth_error = rng.normal(0, errors.tdoa_bandwidth_ns * NANOSECOND, count)
    arrivals = {name: emission_time + distance / SPEED_OF_LIGHT_M_S + excess + bandwidth_error
                + rng.normal(0, sync, count) for name, sync in SYNC_LEVELS_S.items()}
    reported = nodes_true + rng.normal(0, errors.gps_m, nodes_true.shape)
    return Trial(nodes_true, reported, emitter, emitter_height, exponent, rss, bearings, arrivals,
                 rss >= errors.sensitivity_dbm, shares_calibration)


def rss_sigma(scenario: Scenario, errors: Errors, shares_calibration: bool) -> float:
    calibration = 0.0 if shares_calibration else errors.calibration_db
    fading = 5.6 / math.sqrt(errors.packets_averaged) if scenario.rician_k == 0 else 1.0
    return math.sqrt(scenario.shadowing_db**2 + calibration**2 + errors.body_db**2 + fading**2)


def tdoa_sigma(scenario: Scenario, errors: Errors, sync_s: float) -> float:
    return math.sqrt(sync_s**2 + (errors.tdoa_bandwidth_ns * NANOSECOND) ** 2 + (scenario.excess_delay_ns * NANOSECOND) ** 2)


def log_likelihood_for(method: str, grid: Grid, trial: Trial, scenario: Scenario, errors: Errors) -> np.ndarray | None:
    heard = trial.heard
    nodes = trial.nodes_reported[heard]
    count = int(heard.sum())
    model = PropagationModel(scenario.exponent_model, scenario.model_heights_m, RECEIVER_HEIGHT_M)
    sigma_rss = np.full(count, rss_sigma(scenario, errors, trial.shares_calibration))
    sigma_bearing = np.full(count, errors.bearing_deg)

    def rss() -> np.ndarray | None:
        return rss_log_likelihood(grid, nodes, trial.rss_db[heard], sigma_rss, model) if count >= 3 else None

    def bearings() -> np.ndarray | None:
        return (bearing_log_likelihood(grid, nodes, trial.bearings_deg[heard], sigma_bearing, errors.bearing_outlier_rate)
                if count >= 2 else None)

    if method == NO_INFORMATION:
        return np.zeros(grid.shape)
    if method == "RSS":
        return rss()
    if method == "Relèvements":
        return bearings()
    if method == "RSS + relèvements":
        parts = [part for part in (rss(), bearings()) if part is not None]
        return sum(parts) if parts else None
    if count < 3:
        return None
    sigma = np.full(count, tdoa_sigma(scenario, errors, SYNC_LEVELS_S[method]))
    return tdoa_log_likelihood(grid, nodes, trial.arrival_s[method][heard], sigma, model)


def zone_grid(zone_m: float) -> Grid:
    half = zone_m * (0.5 + GRID_MARGIN)
    return Grid.square(zone_m / 2, zone_m / 2, half, GRID_CELLS)


@dataclass
class Outcome:
    errors_m: list[float]
    covered90: list[bool]
    peak_errors_m: list[float] = field(default_factory=list)
    failures: int = 0

    def row(self) -> dict:
        values = np.array(self.errors_m)
        total = len(values) + self.failures
        if not len(values):
            return {"median": None, "p90": None, "coverage90": None, "failRate": 1.0}
        return {"median": float(np.median(values)), "p90": float(np.percentile(values, 90)),
                "peakMedian": float(np.median(self.peak_errors_m)), "peakP90": float(np.percentile(self.peak_errors_m, 90)),
                "coverage90": float(np.mean(self.covered90)), "failRate": self.failures / total}


def evaluate(scenario: Scenario, errors: Errors, zone_m: float, trials: int, layout, methods: list[str],
             seed: int, shares_calibration: bool = False) -> dict[str, dict]:
    rng = np.random.default_rng(seed)
    grid = zone_grid(zone_m)
    outcomes = {method: Outcome([], []) for method in methods}
    for _ in range(trials):
        trial = simulate_trial(rng, scenario, errors, layout(rng, zone_m), zone_m, shares_calibration)
        for method in methods:
            log_likelihood = log_likelihood_for(method, grid, trial, scenario, errors)
            if log_likelihood is None:
                outcomes[method].failures += 1
                continue
            summary = summarize(grid, normalize(log_likelihood))
            miss = math.hypot(summary.mean_x_m - trial.emitter[0], summary.mean_y_m - trial.emitter[1])
            outcomes[method].errors_m.append(miss)
            outcomes[method].covered90.append(miss <= summary.cep90_m)
            outcomes[method].peak_errors_m.append(
                math.hypot(summary.peak_x_m - trial.emitter[0], summary.peak_y_m - trial.emitter[1]))
    return {method: outcome.row() for method, outcome in outcomes.items()}


def rss_cramer_rao_rmse(scenario: Scenario, errors: Errors, nodes: np.ndarray, emitter: np.ndarray,
                        emitter_height: float) -> float:
    sigma = rss_sigma(scenario, errors, False)
    delta = emitter[None, :] - nodes
    squared = (delta**2).sum(axis=1) + (emitter_height - RECEIVER_HEIGHT_M) ** 2
    slope = 10 * scenario.exponent_model / math.log(10)
    gradients = np.column_stack([-slope * delta[:, 0] / squared, -slope * delta[:, 1] / squared, np.ones(len(nodes))])
    fisher = gradients.T @ gradients / sigma**2
    try:
        bound = np.linalg.inv(fisher)
    except np.linalg.LinAlgError:
        return math.inf
    return math.sqrt(max(bound[0, 0] + bound[1, 1], 0.0))


def median_cramer_rao(scenario: Scenario, errors: Errors, zone_m: float, count: int, trials: int, seed: int) -> float:
    rng = np.random.default_rng(seed)
    bounds = []
    for _ in range(trials):
        nodes = place_fixed_nodes(rng, count, zone_m)
        emitter = rng.uniform(0, zone_m, size=2)
        bounds.append(rss_cramer_rao_rmse(scenario, errors, nodes, emitter, rng.uniform(*scenario.emitter_height_m)))
    return float(np.median(bounds))


ZONES_M = (100.0, 300.0, 1000.0)
NODE_COUNTS = (3, 4, 5)
TRIALS = 300
WALK_STOPS = 8
SWEEP_ZONE_M = 300.0
SWEEP_NODES = 4
SWEEP_TRIALS = 200


def run_main_table() -> list[dict]:
    rows = []
    for scenario in SCENARIOS.values():
        for zone in ZONES_M:
            for count in NODE_COUNTS:
                results = evaluate(scenario, Errors(), zone, TRIALS,
                                   lambda rng, z, c=count: place_fixed_nodes(rng, c, z), METHODS, seed=count)
                crb = median_cramer_rao(scenario, Errors(), zone, count, TRIALS, seed=count)
                for method, stats in results.items():
                    rows.append({"scenario": scenario.key, "zoneM": zone, "nodes": count, "method": method,
                                 **stats, "rssCrbRmse": crb})
                print(f"{scenario.key} {zone:.0f} m {count} nœuds terminé", flush=True)
    return rows


def run_walking_operator() -> list[dict]:
    rows = []
    methods = ["RSS", "Relèvements", "RSS + relèvements"]
    for scenario in SCENARIOS.values():
        for zone in ZONES_M:
            results = evaluate(scenario, Errors(), zone, TRIALS,
                               lambda rng, z: place_walking_operator(rng, WALK_STOPS, z), methods,
                               seed=7, shares_calibration=True)
            for method, stats in results.items():
                rows.append({"scenario": scenario.key, "zoneM": zone, "nodes": f"1 marcheur, {WALK_STOPS} arrêts",
                             "method": method, **stats})
    return rows


def run_sweeps() -> dict[str, list[dict]]:
    layout = lambda rng, z: place_fixed_nodes(rng, SWEEP_NODES, z)
    sweeps = {"shadowing": [], "bearing": [], "sync": [], "packets": []}
    for scenario in SCENARIOS.values():
        for shadowing in (2.0, 4.0, 6.0, 8.0, 10.0):
            varied = replace(scenario, shadowing_db=shadowing)
            results = evaluate(varied, Errors(), SWEEP_ZONE_M, SWEEP_TRIALS, layout, ["RSS", "RSS + relèvements"], seed=11)
            sweeps["shadowing"].append({"scenario": scenario.key, "x": shadowing, **flatten(results)})
        for packets in (1, 4, 20):
            results = evaluate(scenario, Errors(packets_averaged=packets), SWEEP_ZONE_M, SWEEP_TRIALS, layout, ["RSS"], seed=17)
            sweeps["packets"].append({"scenario": scenario.key, "x": packets, **flatten(results)})
    scenario = SCENARIOS["vol"]
    for bearing in (3.0, 5.0, 10.0, 15.0, 20.0, 30.0):
        results = evaluate(scenario, Errors(bearing_deg=bearing), SWEEP_ZONE_M, SWEEP_TRIALS, layout,
                           ["Relèvements", "RSS + relèvements"], seed=13)
        sweeps["bearing"].append({"scenario": scenario.key, "x": bearing, **flatten(results)})
    for sync in (1e-3, 1e-4, 1e-5, 1e-6, 3e-7, 1e-7, 3e-8):
        SYNC_LEVELS_S["TDOA balayage"] = sync
        results = evaluate(scenario, Errors(), SWEEP_ZONE_M, SWEEP_TRIALS, layout, ["TDOA balayage"], seed=19)
        sweeps["sync"].append({"scenario": scenario.key, "x": sync, **flatten(results)})
    del SYNC_LEVELS_S["TDOA balayage"]
    return sweeps


EXAMPLE_SEED = 6
EXAMPLE_METHODS = ["RSS", "Relèvements", "RSS + relèvements", "TDOA 100 ns"]


@dataclass
class Example:
    grid: Grid
    trial: Trial
    posteriors: dict[str, np.ndarray]


def build_example(scenario_key: str = "vol", zone_m: float = SWEEP_ZONE_M, count: int = SWEEP_NODES) -> Example:
    rng = np.random.default_rng(EXAMPLE_SEED)
    scenario = SCENARIOS[scenario_key]
    grid = zone_grid(zone_m)
    trial = simulate_trial(rng, scenario, Errors(), place_fixed_nodes(rng, count, zone_m), zone_m, False)
    posteriors = {method: normalize(log_likelihood_for(method, grid, trial, scenario, Errors()))
                  for method in EXAMPLE_METHODS}
    return Example(grid, trial, posteriors)


def flatten(results: dict[str, dict]) -> dict:
    return {f"{method}|{key}": value for method, stats in results.items() for key, value in stats.items()}


def main() -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)
    report = {"main": run_main_table(), "walking": run_walking_operator(), "sweeps": run_sweeps()}
    (OUTPUT_DIR / "resultats.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print("résultats écrits dans", OUTPUT_DIR / "resultats.json")


if __name__ == "__main__":
    main()
