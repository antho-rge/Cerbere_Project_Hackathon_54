Tu es le worker `pf-u1-ui-polish`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-u1-ui-polish`, partie de `main` (toute la spec, les bonus B1 B2 B4 B5 et les correctifs de revue R1 R2 R4 y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot U1 — finitions du tableau de bord
Fichiers exclusifs : `src/pf/ui/static/index.html`, `src/pf/ui/static/app.js`, `src/pf/ui/static/style.css`, `tests/test_static_*.py`.

1. **Calibration (B1)** : `POST /api/calibration/point` renvoie maintenant aussi un 409 avec `"busy": true` quand une collecte est déjà en cours (voir `src/pf/ui/calibration_api.py`). Le panneau affiche aujourd'hui « pas assez de messages passifs » pour tout 409 : distinguer les deux cas (« une mesure est déjà en cours »).
2. **RAS avec une distance** : pendant les quelques secondes où la piste se termine (`status` = `coasting`/`tracking` mais `verdict` = `none`), la page affiche un bandeau vert « RAS » avec une grosse distance. Le bandeau doit rester piloté par `verdict` (§7.12, règle 2), mais la distance doit alors être visiblement « dernière estimation » (grisée, petite, libellé explicite) ou masquée : choisis le plus lisible à 3 m et note-le dans `NOTES.md`.
3. **Relecture rapide** de la page complète (bandeau, distance, courbe, spectre, chute d'eau, pied de page, alerte, panneau calibration) sur la démo simulée : corrige les défauts visibles évidents (chevauchements, textes coupés, valeurs `null` affichées « null »/« NaN », unités manquantes). Pas de refonte.

Vérification : `PF_PORT=5158 PF_TELEMETRY_PORT=5159 PF_HTTP_PORT=8158 bash scripts/demo_sim.sh` (ces ports uniquement), regarde la page sur toute l'histoire (130 s), arrête tout (Ctrl-C / SIGTERM) avant de rendre la main ; vérifie `pgrep -f "pf-(fusion|detect|sim)"` vide (attention : d'autres agents peuvent avoir leurs propres processus pf-, ne tue que les tiens).
Aucune URL http(s) dans static/ ; pas d'`alert()`/`confirm()`.

## Terminé quand
- Les points 1 et 2 sont faits (avec un test statique si raisonnable), le point 3 relu ; `uv run pytest` et `uv run ruff check src tests` verts. Tout est commité.
