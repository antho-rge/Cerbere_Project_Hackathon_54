Tu es le worker `pf-t1-test-speed`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-t1-test-speed`, partie de `main` (toute la spec, les bonus B1–B6 et les correctifs de revue y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot T1 — vitesse de la suite de tests
La spec (§8.1) exige une suite complète < 60 s. Elle est à 45–58 s quand la machine est chargée (plusieurs agents tournent), ~30 s au repos. Objectif : ramener `uv run pytest` sous ~25 s sur machine chargée, **sans supprimer de test, sans `skip`, sans relâcher une seule assertion ni tolérance** (§8.1).
Fichiers exclusifs (et seulement ceux-là) : `tests/test_smoke_processes.py`, `tests/test_cli_fusion.py`, `tests/test_replay_cli.py`, `tests/test_sim_msgs.py`, `tests/test_cli_detect.py`, `tests/test_detector.py`, `tests/test_multi_emitter.py`, `tests/test_band_lock.py`, `tests/test_calibration_api.py`, `tests/test_server.py`. D'autres workers modifient en parallèle `tests/conftest.py`, `tests/test_tracker.py`, `tests/test_kalman.py`, `tests/test_e2e_engine.py`, `tests/test_radar_compat.py`, `tests/test_integration_radar.py` : n'y touche pas. Pas de nouvelle dépendance (`pyproject.toml` figé : pas de pytest-xdist).

Méthode : `uv run pytest -o addopts="" --durations=30` ; pour chaque test lent, cherche la vraie cause (sous-processus qui attend un `sleep` fixe au lieu d'une condition, `uv run` au lieu de `.venv/bin/...` ou de `sys.executable -m`, scénario trop long alors qu'un plus court prouve la même chose, fixtures coûteuses recalculées → `scope="module"`, temps réel au lieu de temps virtuel, attente de timeouts). Garde au moins un vrai test multi-processus (§9.3 L12). Mesure avant/après (3 passes chacune) et donne les chiffres.

## Terminé quand
- Suite complète nettement plus rapide (chiffres avant/après), aucun test supprimé ou affaibli (le nombre de tests ne baisse pas) ; `uv run pytest` et `uv run ruff check src tests` verts. Tout est commité.
