Tu es le worker `pf-b1-cal-panel`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-b1-cal-panel`, partie de `main` (les lots L0–L8 et L10 y sont fusionnés ; L9, L11, L12 arrivent en parallèle). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot : B1 — Panneau « Calibration » dans le tableau de bord (bonus)
Spec : §9.4 (B1), §7.13 (page et routes `/api/calibration*`), §10.6 (procédure de calibration en vol : paliers 20/50/100 m au sol, altitude 10 m, 15 s), §7.10.
Fichiers exclusifs : `src/pf/ui/static/index.html`, `src/pf/ui/static/app.js`, `src/pf/ui/static/style.css`, et un nouveau test `tests/test_static_calibration.py` si utile. Ne modifie pas `server.py` ni `calibration_api.py` (lis-les : routes `GET /api/calibration`, `POST /api/calibration/point` avec `ground_m`, `alt_m`, `seconds`, option `lookback_s`, réponse 409 si < 5 messages détectés ; `POST /api/calibration/reset` avec `{"band":...}`).

Contenu : panneau repliable (ne doit pas gêner la lecture à 3 m du bandeau et de la distance) avec distance au sol, altitude, bouton « Mesurer 15 s » (désactivé et compte à rebours pendant la mesure, message clair sur 409 : « pas assez de messages passifs détectés »), tableau des points par bande (distance oblique, puissance, écart-type, résidu au modèle ajusté), modèle courant (P0, n, σ, étiquette d'ajustement), bouton « Réinitialiser la bande » avec confirmation **dans la page** (pas de `confirm()`/`alert()` navigateur). Aucune URL http(s) dans static/ (test existant). JS natif, pas de dépendance.

Vérification manuelle : serveur de dev sur HTTP **8118** et UDP **5118/5119** uniquement (`uv run pf-fusion --port 5118 --telemetry-port 5119 --http-port 8118 --log-dir <tmp> --cal <tmp>/cal.json`), alimenté par `uv run pf-sim --scenario hover --port 5118 --telemetry-port 5119`. Arrête tout avant de rendre la main.

## Terminé quand
- Le panneau marche contre le vrai serveur (mesure d'un point, affichage du modèle, reset) ; `uv run pytest` et `uv run ruff check src tests` verts. Tout est commité.
