Tu es le worker `pf-g3-scripts`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-g3-scripts`, partie de `main` (toute la spec, les bonus, les correctifs de la première revue, F1, I1, T1 y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Contexte : correctifs de la revue adversariale FINALE
`/home/nathan/hackdrone/passive-fusion/.claude/orchestra/review-final.md` (15 constats numérotés, par l'agent agy). L'orchestrateur a vérifié dans le code les constats 1 à 5. **Lis les constats qui te sont attribués.** Pour chacun : test qui reproduit d'abord (doit échouer), correctif, test vert. Si un constat est faux ou si le correctif proposé est mauvais, ne le fais pas : explique pourquoi en une ligne en fin de `NOTES.md` et dans ton résumé. Ne casse aucun test existant ; ne relâche aucune tolérance ; la suite complète doit rester < 60 s (tes nouveaux tests < 3 s au total). Commite après chaque constat. Demain matin le vrai matériel est branché : privilégie la robustesse et les messages clairs.

## Ton lot G3 — scripts, calibration CLI, tests fragiles
Fichiers exclusifs : `scripts/*.sh`, `src/pf/cli/calibrate.py`, `tests/test_cli_detect.py`, `tests/test_cli_fusion.py`, `tests/test_smoke_processes.py`, `tests/test_calibrate_fit_log.py`, `tests/test_integration_radar.py`, `docs/RUNBOOK.md`, `README.md`.
Constats : **#4 point 1** (`run_live.sh` et `demo_tmux.sh live` : `uv sync -q --extra rsa` si `.venv` manque **ou** si `import rsa_api` échoue dans le `.venv`), **#8** (les démos simulées `demo_sim.sh`, `demo_full.sh`, `demo_tmux.sh sim` n'utilisent jamais `runs/calibration.json` du vol réel : fichier de calibration temporaire/isolé, dit dans le runbook), **#9** (`run_live.sh` : horodatage `%Y%m%d-%H%M%S` des enregistrements, `--new-ref` reconnu à n'importe quelle position, référence séparée par source `runs/reference-${SOURCE}.npz`, runbook mis à jour), **#11** (`demo_full.sh` : l'apprentissage de la référence sur `none` ne doit rien envoyer sur les ports de démo — utilise un port libre/éphémère ou un puits ; retirer aussi `UV_PROJECT_ENVIRONMENT` de l'environnement de `radar fake`), **#12** (tests en recouvrement : `--max-seconds` porté à 120 là où un processus de module peut s'arrêter trop tôt, ne plus supposer < 60 s écoulées pour l'assertion du `.npz`, garder le socket UDP ouvert jusqu'au nettoyage pour éviter la course TOCTOU), **#15** (`pf-calibrate add` : `--seconds` fini dans [0, 120], `--lookback` fini dans [0, 60], messages en français).
Vérifications manuelles uniquement sur les ports 5198/5199/8198 ; `bash -n scripts/*.sh`.

## Terminé quand
- Chaque constat attribué corrigé avec test ou rejeté avec justification ; `uv run pytest`, `bash -n scripts/*.sh` et `uv run ruff check src tests` verts ; `scripts/demo_sim.sh` relancé une fois sur 5198/5199/8198 et arrêté proprement. Tout est commité.
