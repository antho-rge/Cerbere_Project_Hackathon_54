Reprise après la limite d'usage (il est ~07:00 ; échéance dure : tout commité avant **07:55**). Tes commits #4.1, #12, #15 sont fusionnés sur `main` : commence par `git rebase main` dans ton worktree.

Reste, dans l'ordre :
1. **#8** — `demo_sim.sh`, `demo_full.sh`, `demo_tmux.sh sim` utilisent un fichier de calibration temporaire/isolé, jamais `runs/calibration.json`.
2. **#9** — `run_live.sh` (et `demo_tmux.sh live`) : horodatage `%Y%m%d-%H%M%S` des enregistrements, `--new-ref` reconnu à n'importe quelle position, référence par source `runs/reference-${SOURCE}.npz`.
3. **#11** — `demo_full.sh` : l'apprentissage de la référence sur `none` n'envoie rien sur les ports de démo (appel en processus ou port puits) ; retirer `UV_PROJECT_ENVIRONMENT` de l'environnement de `radar fake`.
4. Mettre à jour `docs/RUNBOOK.md` (et `README.md` si une commande change) pour #8/#9 ; une ligne en fin de `NOTES.md`.
5. Vérifs : `uv run pytest` complet, `bash -n scripts/*.sh`, `scripts/demo_sim.sh` relancé une fois sur 5198/5199/8198 et arrêté proprement.
Termine par les lignes STATUS / SUMMARY / FILES / TESTS.
