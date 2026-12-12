Tu es le worker `pf-l12-scripts-docs`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l12-scripts-docs`, partie de `main` (tous les autres lots L0–L11 y sont déjà fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot : L12 — Rejeu, scripts de lancement, documentation, test de fumée multi-processus (niveau P5, jalon « MVP complet »)
Spec : critères **L12** au §9.3, §7.14 (`pf-replay`), §10 (runbook à recopier dans `docs/RUNBOOK.md` en corrigeant les commandes d'après ce qui est **réellement** implémenté : vérifie chaque option avec `--help`), §9.5 (état attendu au réveil), §1 (histoire de la démo).
Fichiers : `src/pf/cli/replay.py`, `scripts/demo_sim.sh`, `scripts/run_live.sh`, `scripts/demo_tmux.sh`, `docs/RUNBOOK.md`, `README.md`, `tests/test_replay_cli.py`, `tests/test_smoke_processes.py`, et la **tête** de `NOTES.md` (résumé de 10 lignes max du §9.5 : ce qui marche, ce qui manque, ce qui a dévié, première commande à lancer — garde toutes les lignes existantes en dessous). Ne modifie pas `MORNING.md` ni `docs/DECISIONS.md` (tenus par l'orchestrateur). Si `pf-detect` ou `pf-sim` n'a pas encore `--t0`, ajoute-le (c'est le seul écart autorisé hors de tes fichiers) et note-le.

Points d'attention :
- `pf-replay FICHIER.jsonl [--host] [--speed] [--loop]` : renvoie chaque `raw` du journal du serveur (`{"t_rx","port","raw"}`) vers son port d'origine en respectant les écarts de `t_rx`. Ajoute des options `--port` / `--telemetry-port` pour remapper 5005/5006 (indispensable pour tester sur ports éphémères). `main(argv=None) -> int`.
- `tests/test_smoke_processes.py` : `pf-fusion` puis `pf-sim --scenario approach --speed 10` en **sous-processus** sur ports libres (UDP et HTTP choisis dynamiquement, jamais 5005/5006/8000, `--log-dir` dans `tmp_path`), `/api/state` passe par `detected: true` en < 15 s, tout s'arrête proprement (terminate + wait, aucun orphelin, même si le test échoue : `try/finally`).
- Test `pf-replay` : un journal produit par le serveur, rejoué, et le moteur retrouve le même verdict final.
- `scripts/demo_sim.sh` : lance `pf-fusion`, `pf-detect --source sim --scenario demo` et `pf-sim --only radar --scenario demo` avec le **même `--t0`** (now + 3 s), affiche l'URL `http://localhost:8000`, tue tout sur Ctrl-C (trap). Ports par défaut (5005/5006/8000) mais surchargeables par variables d'environnement (`PF_PORT`, `PF_TELEMETRY_PORT`, `PF_HTTP_PORT`). `--loop` pour une démo en boucle si c'est simple. `scripts/run_live.sh` : `pf-fusion` + `pf-detect --source rsa` avec les options du runbook. `scripts/demo_tmux.sh` : idem dans des volets tmux (session nommée, `tmux kill-session` pour arrêter).
- **Vérifie la démo réellement** une fois, sur des ports **non standard** (par ex. `PF_PORT=5205 PF_TELEMETRY_PORT=5206 PF_HTTP_PORT=8205`, la chaîne radar tourne en parallèle sur la machine) : lance `scripts/demo_sim.sh` en arrière-plan ~40 s, interroge `curl -s localhost:8205/api/state`, vérifie qu'on voit `passive` puis la distance, puis arrête tout. Mets le résultat dans ton résumé.
- `README.md` : installation en 3 commandes, démo simulée, architecture en 5 lignes, limites connues (§7.6 : un émetteur large nouveau déclenche comme un drone ; Doppler radar aveugle en stationnaire ; P0 inconnu avant calibration). `docs/RUNBOOK.md` : §10 de la spec mis à jour.

## Terminé quand
- `uv run pytest && bash -n scripts/*.sh && uv run ruff check src tests` sortent en 0 ; suite complète < 60 s.
- La démo simulée a tourné réellement sur ports non standard (résultat dans ton résumé). Tout est commité.
