from __future__ import annotations

import json
import math
from dataclasses import dataclass

import numpy as np

from fusion import summarize
from simulation import NO_INFORMATION, OUTPUT_DIR, build_example

SVG_DIR = OUTPUT_DIR / "svg"
HEATMAP_CELLS = 30
PANEL_PX = 240
PANEL_GAP_PX = 24
OPACITY_STEPS = 8
RAY_LENGTH_M = 2000.0

METHOD_STYLES = {
    NO_INFORMATION: ("var(--encre-2)", "2 4"),
    "RSS": ("var(--courbe)", ""),
    "Relèvements": ("var(--hydro)", ""),
    "RSS + relèvements": ("var(--magenta)", ""),
    "TDOA 10 µs": ("var(--encre-2)", "6 3"),
    "TDOA 100 ns": ("var(--ok)", ""),
}


@dataclass(frozen=True)
class Axis:
    low: float
    high: float
    pixel_low: float
    pixel_high: float
    is_log: bool

    def __call__(self, value: float) -> float:
        transform = math.log10 if self.is_log else (lambda v: v)
        ratio = (transform(value) - transform(self.low)) / (transform(self.high) - transform(self.low))
        return self.pixel_low + ratio * (self.pixel_high - self.pixel_low)


def heatmap_panel(posterior: np.ndarray, example, method: str, offset_x: float) -> str:
    grid = example.grid
    rows, cols = posterior.shape
    block = rows // HEATMAP_CELLS
    pooled = posterior[: block * HEATMAP_CELLS, : block * HEATMAP_CELLS].reshape(
        HEATMAP_CELLS, block, HEATMAP_CELLS, block).sum(axis=(1, 3))
    levels = np.round(OPACITY_STEPS * pooled / pooled.max()).astype(int)
    cell_px = PANEL_PX / HEATMAP_CELLS
    span = grid.x_m[-1] - grid.x_m[0]

    def to_px(x_m: float, y_m: float) -> tuple[float, float]:
        return (offset_x + (x_m - grid.x_m[0]) / span * PANEL_PX, PANEL_PX - (y_m - grid.y_m[0]) / span * PANEL_PX)

    parts = [f'<rect x="{offset_x}" y="0" width="{PANEL_PX}" height="{PANEL_PX}" fill="var(--papier)" stroke="var(--encre)"/>']
    for row in range(HEATMAP_CELLS):
        for col in range(HEATMAP_CELLS):
            if levels[row, col] == 0:
                continue
            parts.append(f'<rect x="{offset_x + col * cell_px:.0f}" y="{PANEL_PX - (row + 1) * cell_px:.0f}" '
                         f'width="{cell_px:.0f}" height="{cell_px:.0f}" fill="var(--magenta)" '
                         f'fill-opacity="{levels[row, col] / OPACITY_STEPS:.2f}"/>')
    parts.append(f'<clipPath id="clip-{offset_x:.0f}"><rect x="{offset_x}" y="0" width="{PANEL_PX}" height="{PANEL_PX}"/></clipPath>')
    if method != "RSS":
        for (node_x, node_y), bearing in zip(example.trial.nodes_reported, example.trial.bearings_deg):
            end_x = node_x + RAY_LENGTH_M * math.sin(math.radians(bearing))
            end_y = node_y + RAY_LENGTH_M * math.cos(math.radians(bearing))
            (x1, y1), (x2, y2) = to_px(node_x, node_y), to_px(end_x, end_y)
            parts.append(f'<line x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2:.0f}" y2="{y2:.0f}" stroke="var(--hydro)" '
                         f'stroke-width="1" stroke-dasharray="4 3" clip-path="url(#clip-{offset_x:.0f})"/>')
    summary = summarize(grid, posterior)
    center_x, center_y = to_px(summary.mean_x_m, summary.mean_y_m)
    radius = summary.cep90_m / span * PANEL_PX
    parts.append(f'<circle cx="{center_x:.0f}" cy="{center_y:.0f}" r="{radius:.0f}" fill="none" stroke="var(--encre)" '
                 f'stroke-width="1.5" stroke-dasharray="5 3" clip-path="url(#clip-{offset_x:.0f})"/>')
    for node_x, node_y in example.trial.nodes_reported:
        px, py = to_px(node_x, node_y)
        parts.append(f'<path d="M{px:.0f} {py - 7:.0f}l6 11h-12z" fill="var(--hydro)"/>')
    true_x, true_y = to_px(*example.trial.emitter)
    parts.append(f'<path d="M{true_x - 6:.0f} {true_y - 6:.0f}l12 12m0 -12l-12 12" stroke="var(--encre)" stroke-width="2.5"/>')
    miss = math.hypot(summary.mean_x_m - example.trial.emitter[0], summary.mean_y_m - example.trial.emitter[1])
    parts.append(f'<text x="{offset_x}" y="{PANEL_PX + 20}" font-size="14" font-weight="700" fill="var(--encre)">{method}</text>')
    parts.append(f'<text x="{offset_x}" y="{PANEL_PX + 38}" font-size="12" fill="var(--encre-2)">'
                 f'erreur {miss:.0f} m · CEP90 {summary.cep90_m:.0f} m</text>')
    return "".join(parts)


def example_heatmaps_svg() -> str:
    example = build_example()
    methods = ["RSS", "Relèvements", "RSS + relèvements"]
    width = len(methods) * PANEL_PX + (len(methods) - 1) * PANEL_GAP_PX
    panels = "".join(heatmap_panel(example.posteriors[m], example, m, i * (PANEL_PX + PANEL_GAP_PX))
                     for i, m in enumerate(methods))
    return (f'<svg viewBox="0 0 {width} {PANEL_PX + 44}" role="img" font-family="B612 Mono, monospace" '
            f'aria-label="Cartes de probabilité pour RSS, relèvements et fusion sur un même tirage">{panels}</svg>')


def line_chart(series: dict[str, list[tuple[float, float]]], x_axis: Axis, y_axis: Axis, x_ticks: list[tuple[float, str]],
               y_ticks: list[tuple[float, str]], x_label: str, label: str) -> str:
    width, height = x_axis.pixel_high + 170, y_axis.pixel_low + 44
    parts = [f'<svg viewBox="0 0 {width:.0f} {height:.0f}" role="img" font-family="B612 Mono, monospace" font-size="12" '
             f'aria-label="{label}">']
    for value, text in y_ticks:
        y = y_axis(value)
        parts.append(f'<line x1="{x_axis.pixel_low}" y1="{y:.1f}" x2="{x_axis.pixel_high}" y2="{y:.1f}" stroke="var(--trait)"/>'
                     f'<text x="{x_axis.pixel_low - 8}" y="{y + 4:.1f}" text-anchor="end" fill="var(--encre-2)">{text}</text>')
    for value, text in x_ticks:
        x = x_axis(value)
        parts.append(f'<text x="{x:.1f}" y="{y_axis.pixel_low + 18}" text-anchor="middle" fill="var(--encre-2)">{text}</text>')
    parts.append(f'<text x="{(x_axis.pixel_low + x_axis.pixel_high) / 2:.0f}" y="{y_axis.pixel_low + 38}" '
                 f'text-anchor="middle" fill="var(--encre)">{x_label}</text>')
    label_slots = []
    for name, points in series.items():
        color, dash = METHOD_STYLES.get(name, ("var(--ok)", ""))
        path = " ".join(f"{'M' if i == 0 else 'L'}{x_axis(x):.1f} {y_axis(y):.1f}" for i, (x, y) in enumerate(points))
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="2.5"{dash_attr}/>')
        parts.extend(f'<circle cx="{x_axis(x):.1f}" cy="{y_axis(y):.1f}" r="3.5" fill="{color}"/>' for x, y in points)
        label_slots.append((y_axis(points[-1][1]), name, color))
    for y, name, color in spread_labels(label_slots):
        parts.append(f'<text x="{x_axis.pixel_high + 10}" y="{y + 4:.1f}" fill="{color}" font-weight="700">{name}</text>')
    parts.append("</svg>")
    return "".join(parts)


def spread_labels(slots: list[tuple[float, str, str]], min_gap: float = 15.0) -> list[tuple[float, str, str]]:
    ordered = sorted(slots)
    placed = []
    for y, name, color in ordered:
        y = max(y, placed[-1][0] + min_gap) if placed else y
        placed.append((y, name, color))
    return placed


def error_versus_zone_svg(report: dict, scenario: str, count: int = 4) -> str:
    methods = [NO_INFORMATION, "RSS", "Relèvements", "RSS + relèvements", "TDOA 10 µs", "TDOA 100 ns"]
    series = {}
    for method in methods:
        rows = sorted((r for r in report["main"] if r["scenario"] == scenario and r["nodes"] == count and r["method"] == method),
                      key=lambda r: r["zoneM"])
        series[method] = [(r["zoneM"], r["median"]) for r in rows]
    x_axis = Axis(100, 1000, 70, 520, True)
    y_axis = Axis(5, 1000, 280, 10, True)
    return line_chart(series, x_axis, y_axis, [(100, "100 m"), (300, "300 m"), (1000, "1 km")],
                      [(v, f"{v} m") for v in (5, 10, 30, 100, 300, 1000)], "taille de la zone (4 nœuds)",
                      "Erreur médiane selon la taille de zone et la méthode")


def sync_sweep_svg(report: dict) -> str:
    rows = [r for r in report["sweeps"]["sync"]]
    series = {"TDOA 100 ns": [(r["x"], r["TDOA balayage|median"]) for r in rows]}
    baseline = [r["median"] for r in report["main"] if r["scenario"] == "vol" and r["zoneM"] == 300 and r["nodes"] == 4
                and r["method"] == NO_INFORMATION][0]
    series[NO_INFORMATION] = [(rows[0]["x"], baseline), (rows[-1]["x"], baseline)]
    x_axis = Axis(rows[-1]["x"], rows[0]["x"], 70, 520, True)
    y_axis = Axis(5, 300, 240, 10, True)
    ticks = [(3e-8, "30 ns"), (1e-7, "100 ns"), (1e-6, "1 µs"), (1e-5, "10 µs"), (1e-4, "100 µs"), (1e-3, "1 ms")]
    svg = line_chart(series, x_axis, y_axis, ticks, [(v, f"{v} m") for v in (5, 10, 30, 100, 300)],
                     "erreur de synchronisation entre nœuds (zone 300 m, 4 nœuds)", "Erreur TDOA selon la synchronisation")
    return svg.replace(">TDOA 100 ns<", ">TDOA<")


def main() -> None:
    SVG_DIR.mkdir(parents=True, exist_ok=True)
    report = json.loads((OUTPUT_DIR / "resultats.json").read_text())
    outputs = {
        "heatmaps_exemple.svg": example_heatmaps_svg(),
        "erreur_zone_vol.svg": error_versus_zone_svg(report, "vol"),
        "erreur_zone_sol.svg": error_versus_zone_svg(report, "sol"),
        "tdoa_synchro.svg": sync_sweep_svg(report),
    }
    for name, svg in outputs.items():
        (SVG_DIR / name).write_text(svg)
        print(name, len(svg), "octets")


if __name__ == "__main__":
    main()
