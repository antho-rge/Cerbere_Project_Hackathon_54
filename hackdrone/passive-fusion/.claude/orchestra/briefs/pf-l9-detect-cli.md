Tu es le worker `pf-l9-detect-cli`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l9-detect-cli`, partie de `main` (les lots dont tu dépends y sont déjà fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot : L9 — `pf-detect` (câblage récepteur → détecteur → messages) (niveau P1)
Spec : §7.14 (options et comportement de `pf-detect`), §7.6 (détecteur), §7.7 (sim, replay, recorder), §7.8 (RSA, reconnexion : 5 tentatives, attente 2 s, sortie code 2), §7.9 (hackrf, gains dans `Reference.meta`), §7.10 (calibration), §5.2 (forme stricte des messages `rsa`, battement de cœur toutes les 0,5 s même sans détection), §5.3 (`rsa_spectrum` ≤ 2/s, ≤ 512 points par maximum par paquet, 0,1 dB), critères **L9** au §9.3.
Fichiers exclusifs : `src/pf/cli/detect.py`, `tests/test_cli_detect.py`. Tous les modules dont tu dépends sont sur `main` : lis-les, ne les modifie pas (manque bloquant → `NOTES.md` + contournement dans tes fichiers).

Points d'attention :
- `main(argv=None) -> int` + `run(args, sink=..., telemetry_sink=...)` testable sans UDP (puits = listes Python). Les messages `rsa` sont cadencés sur le temps des trames (`frame.t`), pas sur l'horloge murale : en `--no-realtime` tout va aussi vite que possible.
- `range_m`/`range_sigma_m` via le modèle de la bande (`band_key(f_center_hz)`) chargé depuis `--cal` ; relire le fichier quand sa date de modification change (le test modifie le fichier en cours de route). Sans détection : `null`.
- `--source sim` (SimSource + `--scenario`, `--seed`, `--no-realtime`, ajoute `--t0` comme `pf-sim` pour la démo synchronisée), `replay` (`--replay-file`), `rsa` (`TekRsaDevice`, ou `FakeRsaDevice` avec `--fake-rsa`, `--rsa-lib-dir`, `--ref-level`), `hackrf`. Imports paresseux des backends. `--record` via `FrameRecorder`. `--ref` / `--save-ref` / `--baseline`. `--bands`, `--margin`, `--min-bw`, `--window`, `--ignore`. `--max-seconds` (en temps de trames).
- Une ligne sur stderr à chaque changement d'état (« Référence : 12/20 s », « DRONE 5800,2 MHz, 10,4 MHz, −61,3 dBm, ≈ 85 m », « RAS »).
- `rsa_spectrum` : `backend`, `state`, `baseline_progress`, `calibrated`, `overrange`, `f_hz`, `p_dbm` (trame courante ou statistique « continu »), `ref_dbm`, `band_hz`, `kind`, `excess_db`, sous-échantillonnés à ≤ 512 points par maximum.
- Rattrape `RsaError` : attend 2 s (injectable pour les tests), reconnecte, 5 tentatives puis code 2 avec message clair.

## Terminé quand
- `uv run pytest tests/test_cli_detect.py` passe, couvrant toute la liste **L9** du §9.3 (temps de ce fichier < 20 s).
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité.

## À savoir (écarts des lots précédents, détails dans `NOTES.md` — lis-le)
- `RsaSource` appelle `connect()` + `configure()` **dans son constructeur** (infos dans `.info`) : reconnecter = fermer et recréer un `RsaSource` (et un nouveau `TekRsaDevice`/`FakeRsaDevice`).
- `Detector` : mesures à `None` tant que `detected` est faux ; `Reference.meta` contient date/durée/rbw/calibrated, ajoute `backend` (et les gains hackrf depuis `HackrfSweepSource.meta`) avec `dataclasses.replace`.
- `ReplaySource.meta` et `FrameRecorder(path, meta=...)` existent ; `HackrfSweepSource` lève `HackrfError`.
