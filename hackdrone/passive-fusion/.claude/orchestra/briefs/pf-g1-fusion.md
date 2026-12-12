Tu es le worker `pf-g1-fusion`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-g1-fusion`, partie de `main` (toute la spec, les bonus, les correctifs de la première revue, F1, I1, T1 y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Contexte : correctifs de la revue adversariale FINALE
`/home/nathan/hackdrone/passive-fusion/.claude/orchestra/review-final.md` (15 constats numérotés, par l'agent agy). L'orchestrateur a vérifié dans le code les constats 1 à 5. **Lis les constats qui te sont attribués.** Pour chacun : test qui reproduit d'abord (doit échouer), correctif, test vert. Si un constat est faux ou si le correctif proposé est mauvais, ne le fais pas : explique pourquoi en une ligne en fin de `NOTES.md` et dans ton résumé. Ne casse aucun test existant ; ne relâche aucune tolérance ; la suite complète doit rester < 60 s (tes nouveaux tests < 3 s au total). Commite après chaque constat. Demain matin le vrai matériel est branché : privilégie la robustesse et les messages clairs.

## Ton lot G1 — fusion
Fichiers exclusifs : `src/pf/fusion/*.py`, `src/pf/cli/fusion.py`, `src/pf/ui/server.py`, `tests/test_tracker.py`, `tests/test_kalman.py`, `tests/test_e2e_engine.py`, `tests/test_radar_compat.py`, nouveau `tests/test_fusion_options.py` (pour les options CLI : **ne touche pas** `tests/test_cli_fusion.py`, un autre worker le modifie).
Constats : **#1** (contrainte F1 : ne l'activer que si le radar a accroché cette piste récemment, par ex. dernière mise à jour radar acceptée ≤ 10 s ; la relâcher dès que `r + 2σr > radar_max_range_m` ou que la distance passive la contredit nettement ; remettre `_blind=False` et `_last_blind_t` dans `_new_track()` ; ajouter à `pf-fusion` `--radar-max-range M` (0 = F1 désactivé) et `--radar-min-speed V`, documentés dans `--help` ; reproduire le scénario « radar qui perd la cible à 15 m en éloignement à 5 m/s » et le cas « radar muet qui n'a jamais détecté »), **#3** (une détection radar non confirmée ne met à jour ni la distance, ni la vitesse, ni `_last_radar_range` / `_last_radar_accept_t`, même si une piste existe ; elle ne compte que pour la présence en attente de confirmation ; vérifier que le stationnaire du `flyby` (`tests/test_radar_compat.py`) et les e2e restent verts), **#14 point 2** (`--use-msg-time` : évaluer l'état à `max(maintenant, dernier t de message)` ou équivalent pour qu'un Pi légèrement en avance ne casse pas la présence radar ni le recalage P0 ; test).
Contrainte forte : `tests/test_e2e_engine.py` vert sur les 5 graines sans seuil relâché, `tests/test_radar_compat.py` vert ; donne les métriques a–f de `demo` (pire graine) avant/après.

## Terminé quand
- Chaque constat attribué corrigé avec test ou rejeté avec justification ; `uv run pytest` et `uv run ruff check src tests` verts. Tout est commité.
