# Résultats de bout en bout (L10)

Chaîne complète `IQSimulator → Channelizer → DopplerProcessor → messages` à 2,4 MS/s, via
`run_pipeline` (puits en mémoire), tests dans `tests/test_e2e.py`. Vérité : `IQSimulator.truth(t)`
au centre de trame ; Doppler vrai = −2v/λ. « Hors 1re s » = trames entièrement après t = 1 s.
Mesuré le 12/12 (simulateur seul, aucun matériel) ; **remesuré le 12/12 à 4 h** après les
corrections de la revue (boucle de suivi du 2e ordre, simulateur complex64) et les bonus B1–B5.

## Critères du §8 L10

| Scénario | Critère | Graine 0 (tests) | Graines 1–4 |
|---|---|---|---|
| `approach`, −60 dBc | ≥ 90 % détectées | 100 % (43/43) | 100 % |
| | erreur médiane Doppler ≤ 2 Hz | 0,04 Hz | 0,02–0,03 Hz |
| | erreur médiane distance ≤ 2 m | 0,85 m (biais −0,24 m) | 0,69–1,00 m |
| | signe correct ≥ 95 % | 100 % (`mt` partout) | 100 % |
| `weak`, −70 dBc | ≥ 80 % détectées | 100 % (28/28) | 93–100 % |
| | erreur médiane distance ≤ 4 m | 2,16 m | 1,70–3,04 m |
| `recede`, −60 dBc | `doppler_hz < 0` ≥ 95 % | 100 % (39/39) | 100 % |
| `approach` profil `legal`, −60 dBc | erreur médiane distance ≤ 6 m | 4,27 m | 2,89–4,15 m |
| `empty`, 30 s | 0 détection | 0 / 231 trames (transitoire compris) | 0 |
| `hover` | 0 détection | 0 / 75 | 0 |
| `walker` | ≤ 2 % de trames | 0 / 28 hors 1re s (`slow_clutter`) | 0 |

Aucun seuil n'a dû être relâché. Marges les plus faibles : `weak` (3,04 m pour 4 m, graine 4 ;
26/28 détectées, graine 1) et `legal` (4,27 m pour 6 m, graine 0) ; les tests utilisent la graine 0
(déterministe).

Bonus mesurés par leurs propres tests (voir `docs/DECISIONS.md`) : `--confirm 3/5` (B1), `--notch`
(B3), profil `wide3` (B4), brouilleur LoRa simulé (B5 : `approach` −60 dBc 43/43 trames détectées,
0 détection sur `empty`, en `wide` comme en `legal`).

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
| Python 3.12, numpy 2.5.5 (`.venv` par défaut) | 414 passés, 4 ignorés (`test_plot.py` sans matplotlib), 3 min 13 |
| Python 3.11, numpy 1.24.4 (`UV_PROJECT_ENVIRONMENT=.venv311 uv run --python 3.11 --with 'numpy==1.24.*' pytest -q`) | 414 passés, 4 ignorés, 3 min 32 |
| Python 3.12 + extra `plot` (`uv run --extra plot pytest -q tests/test_plot.py`) | 6 passés |

(Remesuré à 4 h après les bonus ; machine chargée par d'autres workers. En L10 : 260 tests, y
compris Python 3.11 + numpy 2.4.6.)

`.python-version` fixe 3.12 : un venv séparé (`.venv311`) évite d'écraser `.venv`.

## Charge de calcul (indicateur pour la Pi)

PC de développement (x86, 16 cœurs, très chargé par les autres workers pendant la mesure) :

| Commande | Ratio temps réel | CPU pour 20 s de signal |
|---|---|---|
| `radar run --source file` (traitement seul + lecture cu8) | ×39–41 | 0,55 s (≈ 3 % d'un cœur) |
| idem **avant** la correction BLAS (mesure de L10) | ×4,5–8 | 25–28 s (tous les cœurs) |
| `radar run --source sim --no-realtime` (simulateur + traitement) | ×7,2 | 2,8 s (le simulateur domine) |
| `radar run --source sim` (défaut, cadencé) | ×1,0 par construction | — |

(Remesuré à 4 h, scénario `flyby`, 20 s, charge moyenne de la machine ≈ 12.)

Répartition du traitement (un cœur) : conversion cu8 ≈ 3 %, channelizer ≈ 6 %, Doppler ≈ 0,3 %.
Estimation non mesurée pour une Pi 4 (cœur 5 à 8× plus lent) : 15 à 35 % d'un cœur (la
répartition ci-dessus date de L10).

Correction faite en L10 : OpenBLAS multi-thread faisait tourner tous les cœurs sur le petit
produit matriciel du CIC (voir `docs/DECISIONS.md`) ; `radar/__init__.py` le limite à un thread.
