# radar

Radar à onde continue deux tons autour de 869 MHz : HackRF One en émission, RTL-SDR Blog V4 en
réception, traitement numpy, sortie UDP JSON vers la chaîne de fusion. Spécification complète :
`docs/SPEC.md`.

## Installation (développement)

```sh
uv sync
uv run pytest -q
uv run radar --help
```

Sur la Raspberry Pi, sans uv : `PYTHONPATH=src python3 -m radar --help` (seule dépendance : numpy).

## Sous-commandes

`fake`, `listen`, `budget`, `sim`, `txgen`, `tx`, `run`, `replay`, `gain-scan`, `check`,
`calibrate`, `plot` — voir `radar --help`.

> Émission RF : accord des organisateurs requis.
