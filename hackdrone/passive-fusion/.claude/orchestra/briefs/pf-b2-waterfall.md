Tu es le worker `pf-b2-waterfall`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-b2-waterfall`, partie de `main` (tous les lots sauf L12 y sont fusionnés, dont le panneau de calibration B1). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot : B2 — Chute d'eau (spectrogramme défilant) sous le spectre (bonus)
Spec : §9.4 (B2), §7.13 (zone 4 « Spectre »), §5.3 (messages `rsa_spectrum` : `f_hz`, `p_dbm`, `ref_dbm`, ≤ 512 points, ≤ 2/s ; ils ressortent dans `/api/state` et le WebSocket sous `spectrum`).
Fichiers exclusifs : `src/pf/ui/static/index.html`, `src/pf/ui/static/app.js`, `src/pf/ui/static/style.css`, `tests/test_static_waterfall.py` si utile. Ne touche ni au serveur ni au panneau de calibration (B1, déjà fusionné : préserve-le).

Contenu : canvas sous le spectre, une ligne par nouveau spectre reçu (ne pas redessiner deux fois le même `t`), ~2 min d'historique visibles, échelle de couleur fixe et lisible en thème sombre (par ex. −110 à −50 dBm, ou relative au bruit si `calibrated=false`), axe fréquences aligné sur le spectre, trous entre les bandes 2,4/5,8 GHz rendus clairement, bande détectée marquée. Réinitialisation propre si la grille de fréquences change. Performance : `ImageData`/décalage du canvas, pas de redessin complet. Aucune URL http(s) dans static/.

Vérification manuelle : `uv run pf-fusion --port 5128 --telemetry-port 5129 --http-port 8128 --log-dir <tmp> --cal <tmp>/cal.json` et `uv run pf-detect --source sim --scenario demo --port 5128 --telemetry-port 5129 --baseline 8` ; ces ports uniquement ; arrête tout avant de rendre la main.

## Terminé quand
- La chute d'eau s'affiche et défile avec `pf-detect --source sim` ; `uv run pytest` et `uv run ruff check src tests` verts. Tout est commité.
