You are worker `l11-docs`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l11-docs`, based on `main`. Other workers may change other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (règles de la nuit) et `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_interfaces.md` (signatures inter-lots).**

## Overall goal
Implémenter la chaîne radar de `docs/SPEC.md`. Les lots L0–L8 sont sur `main` (regarde `git log` et `docs/DECISIONS.md`). Utilise-les.

## Your piece : lot L11 « Documentation » (spec §8 L11, §9)
Fichiers : `README.md`, `docs/RUNBOOK.md`.
- `docs/RUNBOOK.md` : reprend le §9 de la spec (étapes 0 à 7 + tableau « Si ça rate ») avec les commandes **réellement implémentées**, chacune **vérifiée par exécution** avec les faux binaires (`RADAR_RTL_SDR_BIN=$PWD/tools/fake_rtl_sdr.py RADAR_HACKRF_BIN=$PWD/tools/fake_hackrf_transfer.py FAKE_RTL_FAST=1`) ou `--source sim`. Ajoute en tête un « aide-mémoire 1 page » (les 6 commandes du matin) et une section « Ce qui n'a jamais été testé avec le vrai matériel » (spec §7). Sorties console d'exemple réelles (copiées d'une exécution).
- `README.md` : installation (uv sur PC ; `scripts/radar` sans uv sur la Pi), les 12 sous-commandes avec une ligne et un exemple chacune, le contrat UDP (§4, avec la convention de signe), un exemple de sortie console réel, l'arborescence, comment lancer les tests.
- En français. Ne modifie aucun code ; si une commande documentée ne marche pas, note le bug dans ton SUMMARY (l'orchestrateur le fera corriger) et documente le contournement.
- **Port de démo réservé : 5605.** N'écris jamais `radar_calib.json` à la racine du dépôt (lance les essais de calibrate dans un dossier temporaire).

## Done when
Les deux fichiers sont complets, toutes les commandes documentées ont été exécutées (liste-les avec leur résultat dans ton rapport), tout le dépôt vert.

## When finished
Commits petits et fréquents pendant le travail. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.

## Note de l'orchestrateur
L9 (`gain-scan`, `check`, `calibrate`) et L10 (intégration) tournent en parallèle et seront mergés pendant ton travail. Commence par tout le reste (README, runbook étapes 0–3, 5, 7, tableau de dépannage, contrat). Avant de finir, `git rebase main` (regarde `git log main` : si `diag.py`/`calibrate.py` sont là, exécute et documente gain-scan/check/calibrate ; sinon documente-les d'après la spec en le signalant clairement « non vérifié »). `radar plot` (bonus B2) arrive peut-être aussi.
