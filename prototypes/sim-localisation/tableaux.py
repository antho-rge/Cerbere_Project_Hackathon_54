from __future__ import annotations

import json

from simulation import METHODS, NODE_COUNTS, OUTPUT_DIR, SCENARIOS, ZONES_M


def format_metres(value: float | None) -> str:
    if value is None:
        return "échec"
    return f"{value / 1000:.1f} km" if value >= 1000 else f"{value:.0f} m"


def main_table(report: dict) -> str:
    lines = []
    for scenario in SCENARIOS.values():
        lines.append(f"\n### {scenario.label}\n")
        header = "| Méthode | Nœuds | " + " | ".join(f"{z:.0f} m : médiane / P90 / couverture CEP90 / échecs" for z in ZONES_M) + " |"
        lines += [header, "|" + "---|" * (2 + len(ZONES_M))]
        for method in METHODS:
            for count in NODE_COUNTS:
                cells = []
                for zone in ZONES_M:
                    row = next(r for r in report["main"] if r["scenario"] == scenario.key and r["zoneM"] == zone
                               and r["nodes"] == count and r["method"] == method)
                    coverage = "n/a" if row["coverage90"] is None else f"{100 * row['coverage90']:.0f} %"
                    cells.append(f"{format_metres(row['median'])} / {format_metres(row['p90'])} / {coverage} / {100 * row['failRate']:.0f} %")
                lines.append(f"| {method} | {count} | " + " | ".join(cells) + " |")
        lines.append("\nBorne de Cramér-Rao RSS (RMSE médiane) : " + ", ".join(
            f"{z:.0f} m/{c} nœuds = {format_metres(next(r['rssCrbRmse'] for r in report['main'] if r['scenario'] == scenario.key and r['zoneM'] == z and r['nodes'] == c))}"
            for z in ZONES_M for c in NODE_COUNTS))
    return "\n".join(lines)


def walking_table(report: dict) -> str:
    lines = ["\n### Un seul opérateur qui marche (8 arrêts en L, même récepteur)\n",
             "| Scénario | Méthode | " + " | ".join(f"{z:.0f} m" for z in ZONES_M) + " |", "|---|---|" + "---|" * len(ZONES_M)]
    methods = sorted({r["method"] for r in report["walking"]}, key=METHODS.index)
    for scenario in SCENARIOS.values():
        for method in methods:
            cells = [next(r for r in report["walking"] if r["scenario"] == scenario.key and r["zoneM"] == z and r["method"] == method)
                     for z in ZONES_M]
            lines.append(f"| {scenario.key} | {method} | " + " | ".join(
                f"{format_metres(c['median'])} / {format_metres(c['p90'])}" for c in cells) + " |")
    return "\n".join(lines)


def sweep_table(report: dict) -> str:
    lines = ["\n### Sensibilités (zone 300 m, 4 nœuds, erreur médiane)\n"]
    for key, rows in report["sweeps"].items():
        lines.append(f"\n{key} :")
        for row in rows:
            values = ", ".join(f"{k.split('|')[0]} {format_metres(v)}" for k, v in row.items() if k.endswith("|median"))
            lines.append(f"- {row['scenario']} x={row['x']:g} : {values}")
    return "\n".join(lines)


def main() -> None:
    report = json.loads((OUTPUT_DIR / "resultats.json").read_text())
    text = "# Résultats Monte-Carlo\n" + main_table(report) + walking_table(report) + sweep_table(report) + "\n"
    (OUTPUT_DIR / "tableaux.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
