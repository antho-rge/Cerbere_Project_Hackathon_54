# Résultats de bout en bout (L10)

Chaîne complète `IQSimulator → Channelizer → DopplerProcessor → messages` à 2,4 MS/s, via
`run_pipeline` (puits en mémoire), tests dans `tests/test_e2e.py`. Vérité : `IQSimulator.truth(t)`
au centre de trame ; Doppler vrai = −2v/λ. « Hors 1re s » = trames entièrement après t = 1 s.
Mesuré le 12/12 (simulateur seul, aucun matériel).

## Critères du §8 L10

| Scénario | Critère | Graine 0 (tests) | Graines 1–4 |
|---|---|---|---|
| `approach`, −60 dBc | ≥ 90 % détectées | 100 % (43/43) | 100 % |
| | erreur médiane Doppler ≤ 2 Hz | 0,03 Hz | 0,02–0,03 Hz |
| | erreur médiane distance ≤ 2 m | 0,66 m (biais 0,00 m) | 0,73–1,14 m |
| | signe correct ≥ 95 % | 100 % (`mt` partout) | 100 % |
| `weak`, −70 dBc | ≥ 80 % détectées | 100 % (28/28) | 96–100 % |
| | erreur médiane distance ≤ 4 m | 2,81 m | 1,22–3,54 m |
| `recede`, −60 dBc | `doppler_hz < 0` ≥ 95 % | 100 % (39/39) | 100 % |
| `approach` profil `legal`, −60 dBc | erreur médiane distance ≤ 6 m | 3,77 m | 3,79–4,86 m |
| `empty`, 30 s | 0 détection | 0 / 231 trames (transitoire compris) | 0 |
| `hover` | 0 détection | 0 / 75 | 0 |
| `walker` | ≤ 2 % de trames | 0 / 36 (`slow_clutter` après 1 s) | 0 |

Aucun seuil n'a dû être relâché. Marges les plus faibles : `weak` (3,54 m pour 4 m, graine 1) et
`legal` (4,86 m pour 6 m, graine 4) ; les tests utilisent la graine 0 (déterministe).

Autres vérifications de bout en bout (dans les tests) :
- horodatage : cible accélérant à −2 m/s², erreur Doppler médiane < 0,3 Hz au centre de trame
  (une erreur d'un pas de trame donnerait 1,5 Hz) ; `t` des messages = heure Unix du centre de trame ;
- `flyby` (sans forçage du niveau) : 0 détection pendant les 3 s de vol stationnaire, signe juste
  pendant les segments en mouvement ;
- écart d'oscillateur de −19 kHz qui dérive de 3 Hz/s : jamais décroché, distance médiane ≤ 2 m ;
- commande complète `FAKE_RTL_FAST=1 RADAR_RTL_SDR_BIN=… RADAR_HACKRF_BIN=… uv run radar run --tx
  --max-seconds 5 --port 5603` : code 0, 36 trames, 30/30 messages valides reçus par
  `radar listen --validate` (le test refait la même chose sur un port éphémère) ;
- `scripts/radar --help` et `scripts/radar run --help` sans uv.

## Compatibilité

| Environnement | `pytest -q` (tout le dépôt, lents compris) |
|---|---|
| Python 3.12, numpy 2.x (`.venv` par défaut) | 260 passés, 2 min 00 |
| Python 3.11, numpy 2.4.6 (`UV_PROJECT_ENVIRONMENT=.venv311 uv run --python 3.11 pytest -q`) | 260 passés, 2 min 20 |
| Python 3.11, numpy 1.24.4 (`… --with 'numpy==1.24.*'`) | 260 passés, 2 min 16 |

`.python-version` fixe 3.12 : un venv séparé (`.venv311`) évite d'écraser `.venv`.

## Charge de calcul (indicateur pour la Pi)

PC de développement (x86, 16 cœurs, très chargé par les autres workers pendant la mesure) :

| Commande | Ratio temps réel | CPU pour 20 s de signal |
|---|---|---|
| `radar run --source file` (traitement seul + lecture cu8) | ×24–25 | 0,8 s (≈ 4 % d'un cœur) |
| idem **avant** la correction BLAS | ×4,5–8 | 25–28 s (tous les cœurs) |
| `radar run --source sim --no-realtime` (simulateur + traitement) | ×2,3 | 6,6 s (le simulateur domine) |
| `radar run --source sim` (défaut, cadencé) | ×1,0 par construction | — |

Répartition du traitement (un cœur) : conversion cu8 ≈ 3 %, channelizer ≈ 6 %, Doppler ≈ 0,3 %.
Estimation non mesurée pour une Pi 4 (cœur 5 à 8× plus lent) : 20 à 35 % d'un cœur.

Correction faite en L10 : OpenBLAS multi-thread faisait tourner tous les cœurs sur le petit
produit matriciel du CIC (voir `docs/DECISIONS.md`) ; `radar/__init__.py` le limite à un thread.
