Tu es le worker `pf-l4-detector`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l4-detector`, partie de `main` (le socle L0 y est déjà fusionné). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.

## Ton lot : L4 — Cœur du détecteur (niveau P1, cœur DSP)
Spec : §7.6 en entier (algorithme en 9 étapes à implémenter tel quel), §7.5 (`SpectrumFrame`), critères **L4** au §9.3, §8.1 (cibles assouplissables de 30 % max avec une ligne dans `NOTES.md`, jamais de skip).
Fichiers exclusifs : `src/pf/detect/detector.py`, `tests/test_detector.py`.

Points d'attention :
- Le détecteur est indépendant du récepteur et pur (temps = `frame.t`). Fenêtre glissante, médiane (« continu ») et 95e centile (« rafales ») en dB par case, ≥ 3 trames sinon rien. Une `Detection` toutes les `period_s` (aussi pendant `baseline`, `detected=False`).
- Apprentissage par maximum, puis `armed`. Regroupement avec `max_gap_hz`, coupure aux sauts entre bandes (un écart de fréquence entre cases voisines bien supérieur à `bin_hz`), largeur `≥ min_bw_hz`. Mesure : barycentre pondéré linéaire, `p_dbm` intégré `10·log10(Σ moyenne_lin × bin_hz/rbw_hz)`, `excess_db` max. Hystérésis confirm/release (pendant le délai de relâchement : `detected=True`, mesures `None`). Interpolation sur la grille de référence si la grille change, avec un seul `warnings.warn`.
- `Reference.save/load` en `.npz` avec `meta` en JSON.
- `last_stats()` pour l'affichage.
- Le simulateur de spectres (lot L5) est développé en parallèle et n'est pas sur main : **fabrique tes trames de test dans `tests/test_detector.py`** (petit générateur local : bruit −105 dBm par case avec fluctuation exponentielle, Wi-Fi 20 MHz en rafales p = 0,3 sur 2412/2437/2462/5745 MHz à −80 dBm par case, émetteur plat paramétrable), grille de 200 kHz sur `BANDS_HZ`, ~8 trames/s en temps virtuel.
- Performance : 300 s simulées × 3 graines doivent tenir dans la limite de 60 s de la suite complète (vise < 10 s pour tes tests) : vectorise avec numpy (np.median / np.percentile sur l'axe des trames).

## Terminé quand
- `uv run pytest tests/test_detector.py` passe, couvrant toute la liste **L4** du §9.3 (fausses alertes = 0 sur 3 graines, détection < 2 s, kind, centre ±0,5 MHz, largeur ±2 MHz, p_dbm ±1,5 dB, 1 MHz non détecté, bursty, fort sur canal Wi-Fi détecté, release exact, ignore_hz, save/load, interpolation + avertissement unique).
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité.
