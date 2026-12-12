Tu es le worker `pf-l10-fusion-cli`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l10-fusion-cli`, partie de `main` (les lots dont tu dépends y sont déjà fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot : L10 — `pf-fusion`, API de calibration, `pf-calibrate` (niveau P0/P3)
Spec : §7.13 (routes de calibration, `ServerConfig`, `create_app`, `serve`), §7.14 (options de `pf-fusion` et `pf-calibrate`), §7.10 (calibration), §10.6 (usage terrain), critères **L10** au §9.3.
Fichiers exclusifs : `src/pf/cli/fusion.py`, `src/pf/cli/calibrate.py`, `src/pf/ui/calibration_api.py`, `tests/test_cli_fusion.py`, `tests/test_calibration_api.py`. Lis `src/pf/ui/server.py`, `src/pf/fusion/tracker.py`, `src/pf/calibration.py` déjà sur `main` et ne les modifie pas (si un manque bloque, note-le dans `NOTES.md` et contourne dans tes fichiers).

Points d'attention :
- `pf-fusion` : `main(argv=None) -> int`, construit `FusionEngine(FusionConfig(radar_v_sign=...), models=calibration.load(cal))`, `ServerConfig` depuis les options, `create_app(..., state_to_dict=state_to_dict, extra_routers=[calibration router])`, et sert. Affiche l'URL du tableau de bord au démarrage et une ligne d'état par seconde sur la console (verdict, distance ± σ, vitesse, âge des sources). `--no-http` : UDP + console seulement. Arrêt propre sur SIGINT. Recharge `--cal` à chaud si sa date de modification change (appelle `engine.set_models`).
- `calibration_api.py` : un `APIRouter` (fabrique `make_router(cal_path)` ou équivalent) avec `GET /api/calibration`, `POST /api/calibration/point` (`{"ground_m","alt_m","seconds"}` : collecte pendant `seconds` les `p_dbm` des messages `rsa` détectés de `app.state.recent_rsa`, la bande vient de `band_key(f_center_hz)` majoritaire ; médiane, écart-type, `slant_range` ; `add_point` ; `engine.set_models(load(cal))` ; 409 s'il y a moins de 5 messages détectés), `POST /api/calibration/reset`. Pour les tests, permets une durée courte (`seconds` petit) et/ou une collecte sur les messages déjà présents dans la fenêtre.
- `pf-calibrate` : client HTTP en `urllib` (bibliothèque standard), sous-commandes `add`, `show`, `reset`, `fit-log` (`fit-log` lit un journal `runs/msgs-*.jsonl` du serveur, garde les `rsa` détectés entre `--from` et `--to` (temps `t_rx`), et ajoute le point directement dans le fichier `--cal` sans serveur). Codes de sortie 0/1 clairs, messages en français.
- Tests : ports éphémères uniquement (HTTP et UDP), jamais 5005/5006/8000. Utilise `fastapi.testclient.TestClient` quand c'est possible ; un seul test qui lance le vrai serveur (uvicorn dans un fil ou un sous-processus sur port libre) pour `pf-calibrate show/add`.

## Terminé quand
- `uv run pytest tests/test_cli_fusion.py tests/test_calibration_api.py` passe, couvrant toute la liste **L10** du §9.3.
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité.
