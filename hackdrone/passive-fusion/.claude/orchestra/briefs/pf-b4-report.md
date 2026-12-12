Tu es le worker `pf-b4-report`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-b4-report`, partie de `main` (les lots L0–L8 et L10 y sont fusionnés ; L9, L11, L12 arrivent en parallèle). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot : B4 — `pf-report FICHIER.jsonl` (bonus)
Spec : §9.4 (B4), §7.13 (format du journal `runs/msgs-*.jsonl` : `{"t_rx","port","raw"}`), §7.12 (moteur).
Fichiers exclusifs : `src/pf/cli/report.py`, `tests/test_report.py`, et **une seule ligne** ajoutée dans `pyproject.toml` : `pf-report = "pf.cli.report:main"` sous `[project.scripts]` (seul cas autorisé de modification).

Contenu : rejoue le journal dans un `FusionEngine` neuf en temps virtuel (`t_rx`), état échantillonné à 5 Hz, et écrit un résumé Markdown (sortie standard, ou `--out FICHIER.md`) : durée du journal, nombre de messages par source et d'erreurs, périodes de détection (début, fin, durée, verdict dominant), temps en `confirmed`/`passive`/`radar_only`, distance minimale et à quel moment, vitesse d'approche max, décalage P0 final ± σ et nombre de recalages, écart d'horloge médian par source, et si des `truth` sont présents (port annexe) : erreur médiane de distance. Options `--cal` (modèles), `--radar-v-sign`. `main(argv=None) -> int`.
Test : fabrique un journal à partir de `pf.sim_msgs.generate(SCENARIOS["demo"])` (lignes `raw` = `encode(msg)` et `truth` en JSON sur le port 5006), vérifie que le rapport contient les sections attendues, une période de détection cohérente avec `t_on/t_off` et un décalage P0 proche de −4 dB.

## Terminé quand
- `uv run pytest tests/test_report.py`, `uv run pytest` et `uv run ruff check src tests` verts ; `uv run pf-report --help` marche. Tout est commité.
