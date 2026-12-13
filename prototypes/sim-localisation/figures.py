from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from fusion import summarize
from simulation import METHODS, NO_INFORMATION, OUTPUT_DIR, SCENARIOS, ZONES_M, build_example

METHOD_COLORS = {
    NO_INFORMATION: "#9a9a8a", "RSS": "#b06a3a", "Relèvements": "#2f6f96", "RSS + relèvements": "#c2127a",
    "TDOA 1 ms": "#cfdcb4", "TDOA 10 µs": "#8fa86a", "TDOA 100 ns": "#3c6e3a",
}
DPI = 130


def load_report() -> dict:
    return json.loads((OUTPUT_DIR / "resultats.json").read_text())


def plot_example_heatmaps() -> None:
    example = build_example()
    extent = [example.grid.x_m[0], example.grid.x_m[-1], example.grid.y_m[0], example.grid.y_m[-1]]
    figure, axes = plt.subplots(1, len(example.posteriors), figsize=(16, 4.4))
    for axis, (method, posterior) in zip(axes, example.posteriors.items()):
        summary = summarize(example.grid, posterior)
        axis.imshow(posterior, origin="lower", extent=extent, cmap="magma_r")
        axis.scatter(*example.trial.nodes_true.T, marker="^", c="#2f6f96", s=60, label="nœuds")
        axis.scatter(*example.trial.emitter, marker="x", c="#1d2a1f", s=80, label="émetteur réel")
        axis.add_patch(plt.Circle((summary.mean_x_m, summary.mean_y_m), summary.cep90_m, fill=False, ec="#c2127a", lw=1.5))
        axis.scatter(summary.mean_x_m, summary.mean_y_m, marker="o", facecolors="none", edgecolors="#c2127a", s=50)
        miss = np.hypot(summary.mean_x_m - example.trial.emitter[0], summary.mean_y_m - example.trial.emitter[1])
        axis.set_title(f"{method}\nerreur {miss:.0f} m, CEP90 {summary.cep90_m:.0f} m", fontsize=10)
        axis.set_xlim(extent[0], extent[1])
        axis.set_ylim(extent[2], extent[3])
        axis.set_aspect("equal")
        axis.set_xlabel("m")
    axes[0].legend(loc="lower left", fontsize=8)
    figure.suptitle("Un tirage : zone 300 m, 4 nœuds, émetteur en vol, un relèvement aberrant (72°)")
    figure.tight_layout()
    figure.savefig(OUTPUT_DIR / "heatmaps_exemple.png", dpi=DPI)
    plt.close(figure)


def plot_error_versus_zone(report: dict, count: int = 4) -> None:
    figure, axes = plt.subplots(1, 2, figsize=(12, 4.5), sharey=True)
    for axis, scenario in zip(axes, SCENARIOS.values()):
        for method in METHODS:
            rows = [r for r in report["main"] if r["scenario"] == scenario.key and r["nodes"] == count and r["method"] == method]
            axis.plot([r["zoneM"] for r in rows], [r["median"] for r in rows], "o-", color=METHOD_COLORS[method], label=method)
        axis.set_xscale("log")
        axis.set_yscale("log")
        axis.set_xticks(ZONES_M, [f"{z:.0f} m" for z in ZONES_M])
        axis.set_title(f"{scenario.label}, {count} nœuds")
        axis.set_xlabel("taille de la zone")
        axis.grid(alpha=0.3, which="both")
    axes[0].set_ylabel("erreur médiane (m)")
    axes[1].legend(fontsize=8)
    figure.tight_layout()
    figure.savefig(OUTPUT_DIR / "erreur_vs_zone.png", dpi=DPI)
    plt.close(figure)


def plot_error_versus_nodes(report: dict, zone_m: float = 300.0) -> None:
    figure, axes = plt.subplots(1, 2, figsize=(12, 4.5), sharey=True)
    for axis, scenario in zip(axes, SCENARIOS.values()):
        for method in METHODS:
            rows = [r for r in report["main"] if r["scenario"] == scenario.key and r["zoneM"] == zone_m and r["method"] == method]
            axis.plot([r["nodes"] for r in rows], [r["median"] for r in rows], "o-", color=METHOD_COLORS[method], label=method)
        axis.set_title(f"{scenario.label}, zone {zone_m:.0f} m")
        axis.set_xlabel("nombre de nœuds")
        axis.set_xticks([3, 4, 5])
        axis.grid(alpha=0.3)
    axes[0].set_ylabel("erreur médiane (m)")
    axes[1].legend(fontsize=8)
    figure.tight_layout()
    figure.savefig(OUTPUT_DIR / "erreur_vs_noeuds.png", dpi=DPI)
    plt.close(figure)


def plot_sweeps(report: dict) -> None:
    sweeps = report["sweeps"]
    figure, axes = plt.subplots(2, 2, figsize=(12, 8.5))
    panels = [
        (axes[0, 0], "shadowing", ["RSS", "RSS + relèvements"], "écart-type d'ombrage (dB)", False),
        (axes[0, 1], "bearing", ["Relèvements", "RSS + relèvements"], "erreur de relèvement σ (°)", False),
        (axes[1, 0], "sync", ["TDOA balayage"], "erreur de synchronisation σ (s)", True),
        (axes[1, 1], "packets", ["RSS"], "paquets moyennés par mesure", False),
    ]
    for axis, key, methods, label, is_log in panels:
        for scenario_key in sorted({row["scenario"] for row in sweeps[key]}):
            rows = [row for row in sweeps[key] if row["scenario"] == scenario_key]
            for method in methods:
                axis.plot([r["x"] for r in rows], [r[f"{method}|median"] for r in rows], "o-",
                          color=METHOD_COLORS.get(method, "#3c6e3a"), alpha=1.0 if scenario_key == "vol" else 0.5,
                          label=f"{method} ({scenario_key})")
        if is_log:
            axis.set_xscale("log")
            axis.set_yscale("log")
        axis.set_xlabel(label)
        axis.set_ylabel("erreur médiane (m)")
        axis.grid(alpha=0.3, which="both")
        axis.legend(fontsize=8)
    figure.suptitle("Sensibilités, zone 300 m, 4 nœuds")
    figure.tight_layout()
    figure.savefig(OUTPUT_DIR / "sensibilites.png", dpi=DPI)
    plt.close(figure)


def main() -> None:
    report = load_report()
    plot_example_heatmaps()
    plot_error_versus_zone(report)
    plot_error_versus_nodes(report)
    plot_sweeps(report)
    print("figures écrites dans", OUTPUT_DIR)


if __name__ == "__main__":
    main()
