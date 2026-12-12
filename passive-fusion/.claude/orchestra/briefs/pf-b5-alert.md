Tu es le worker `pf-b5-alert`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-b5-alert`, partie de `main` (toute la spec et les bonus B1, B2, B4 y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot : B5 — Alerte sonore et plein écran clignotant à la première détection confirmée, désactivable (bonus)
Spec : §9.4 (B5), §7.13 (bandeau d'état, verdicts), §7.12 (`verdict` ∈ none/passive/radar_only/confirmed : s'appuyer sur `verdict`, pas sur `status`).
Fichiers exclusifs : `src/pf/ui/static/index.html`, `src/pf/ui/static/app.js`, `src/pf/ui/static/style.css`, `tests/test_static_alert.py` si utile. Préserve le panneau de calibration (B1) et la chute d'eau (B2), déjà fusionnés.

Contenu : à la **transition** vers `confirmed` (pas à chaque état reçu ; nouvelle alerte seulement après un retour à `none` pendant ≥ 10 s), bandeau plein écran rouge clignotant ~5 s (puis bandeau normal) + bip généré en WebAudio (oscillateur, aucun fichier audio, aucune URL). Optionnel plus discret (un bip court, pas de plein écran) à la première détection `passive`. Bouton « Alerte : activée / coupée » visible, mémorisé dans `localStorage` (protégé par try/catch). Le navigateur bloque l'audio sans geste : le bouton sert aussi à débloquer l'`AudioContext` ; afficher « cliquer pour activer le son » si bloqué. Clignotement respectant `prefers-reduced-motion` (couleur fixe dans ce cas). Aucun `alert()`/`confirm()`.

Vérification manuelle : `uv run pf-fusion --port 5138 --telemetry-port 5139 --http-port 8138 --log-dir <tmp> --cal <tmp>/cal.json` + `uv run pf-sim --scenario demo --speed 3 --port 5138 --telemetry-port 5139` ; ces ports uniquement ; arrête tout avant de rendre la main.

## Terminé quand
- L'alerte se déclenche une fois au passage à `confirmed` et se coupe avec le bouton ; `uv run pytest` et `uv run ruff check src tests` verts. Tout est commité (commite avant d'écrire ton message final).
