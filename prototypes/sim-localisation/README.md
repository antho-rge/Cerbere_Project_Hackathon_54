# sim-localisation

Simulateur Monte-Carlo qui répond à la question : « avec les amplitudes de plusieurs nœuds, peut-on localiser un drone ? ».
Il compare, sur les mêmes tirages, RSS seul, relèvements d'antenne directive seuls, fusion RSS + relèvements, et TDOA avec trois niveaux de synchronisation.
`fusion.py` est l'algorithme réutilisable que le serveur doit porter (voir `ALGORITHME.md`).

## Lancer

```sh
uv venv --python 3.12 && uv pip install -r pyproject.toml
.venv/bin/python -m pytest -q test_fusion.py     # 6 tests, < 1 s
.venv/bin/python simulation.py                   # environ 5 min, écrit sorties/resultats.json
.venv/bin/python tableaux.py                     # sorties/tableaux.md
.venv/bin/python figures.py                      # PNG dans sorties/
.venv/bin/python svg_inline.py                   # SVG légers pour la feuille 01
```

## Ce qu'on doit voir

- `sorties/tableaux.md` : erreur médiane, 90e centile, couverture du CEP90 annoncé et taux d'échec, par méthode, nombre de nœuds (3, 4, 5) et taille de zone (100 m, 300 m, 1 km), pour un émetteur en vol et un émetteur au sol (le pilote).
- `sorties/heatmaps_exemple.png` : un tirage où un relèvement est faux de 72°. La fusion le rattrape.
- `sorties/erreur_vs_zone.png`, `erreur_vs_noeuds.png`, `sensibilites.png`.
- La ligne « Sans mesure (centre) » est la référence : répondre « le centre de la zone » sans rien mesurer. Une méthode qui n'en est pas loin n'apporte rien.

## Hypothèses du modèle (modifiables dans `simulation.py`)

| Paramètre | En vol | Au sol |
|---|---|---|
| Exposant réel / supposé | 1,9 à 2,4 / 2,1 | 2,6 à 3,4 / 3,0 |
| Ombrage log-normal | 4 dB | 7 dB |
| Hauteur émetteur | 30 à 120 m (inconnue, marginalisée) | 1 à 2 m |
| Évanouissement rapide | Rice K = 10, 20 paquets moyennés | Rayleigh, 20 paquets |
| Retard multitrajet (TDOA) | 10 ns | 80 ns |

Communs : calibration par dongle 3 dB, corps de l'opérateur 2 dB, GPS 4 m, relèvement 10° avec 10 % de relèvements aberrants, puissance 14 dBm (25 mW, limite CE Crossfire), sensibilité −105 dBm, nœuds tirés au hasard dans la zone à au moins un quart de zone l'un de l'autre, émetteur uniforme dans la zone.

## Ce qui reste à faire

- Recaler `sigmaDb`, l'exposant et l'erreur de relèvement avec les mesures de demain (voir feuille 01, « À mesurer demain »).
- Ombrage corrélé spatialement (deux nœuds proches voient le même obstacle) : non modélisé, rend le RSS encore un peu moins bon.
- Émetteur mobile : non modélisé. Le serveur doit ne fusionner que des mesures prises dans la même fenêtre de 1 à 2 s.
- Filtre temporel (suivi) : non fait. Un filtre particulaire sur les grilles successives est l'étape suivante.
