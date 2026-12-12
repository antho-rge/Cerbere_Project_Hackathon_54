Tu es le worker `pf-r2-rsa`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-r2-rsa`, partie de `main` (toute la spec et les bonus B1, B2, B4, B5 y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Contexte : correctifs de la revue adversariale
Une revue adversariale (agent agy) a produit `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/review-mvp.md` (22 constats numérotés). L'orchestrateur a vérifié les principaux. **Lis les constats qui te sont attribués ci-dessous.** Pour chacun : écris d'abord un test qui reproduit le défaut (il doit échouer), corrige, vérifie que le test passe. Si un constat s'avère faux ou si le correctif proposé est mauvais, ne le fais pas : explique pourquoi en une ligne en fin de `NOTES.md` et dans ton résumé. Ne casse aucun test existant (en particulier `tests/test_e2e_engine.py`, `tests/test_detector.py`) ; ne relâche aucune tolérance existante. Commite après chaque constat corrigé.

## Ton lot R2 — backends RSA / sim / hackrf
Fichiers exclusifs : `src/pf/spectrum/rsa.py`, `src/pf/spectrum/sim.py`, `src/pf/spectrum/hackrf.py`, `src/pf/cli/rsa_check.py`, `tests/test_rsa_source.py`, `tests/test_spectrum_sim.py`, `tests/test_hackrf.py`.
Constats : **#4** (partie `RsaSource.sweep` : non-finis avant `log10`), **#6** (tous : `traceLength` effectif lu dans `SPECTRUM_GetSettings` et utilisé ; `DEVICE_Stop` et `DEVICE_Disconnect` dans deux `suppress` séparés ; fermeture de l'appareil si `CONFIG_Preset`/`configure`/validation échoue dans `connect()`/`RsaSource.__init__`), **#11** (bandes chevauchantes fusionnées dans `segment_plan`, fréquences dédupliquées ; pas des segments ajusté pour éviter un trou artificiel quand `actualFreqStepSize` ne divise pas `span_hz`), **#15.2** (`HackrfSweepSource.close` ferme toujours les tubes et joint le fil stderr), **#22** (`SimSource` : `max(r, 0.1)`, `make_grid` avec bandes vides → erreur claire ; `FakeRsaDevice` : `bw <= 0` refusé ; `TekRsaDevice` : signaler `acqDataStatus & 2` (référence déverrouillée) et `& 32` (données perdues) — par ex. compteur + avertissement unique, sans lever ; supprimer l'attribut mort de `_wrap`).
Rappel : la bibliothèque Tektronix est installée mais aucun appareil n'est branché ; `TekRsaDevice` se teste avec un faux module `rsa_api` (stub) comme le fait déjà `tests/test_rsa_source.py`. Ne jamais appeler `DEVICE_SearchAndConnect` réel.

## Terminé quand
- Chaque constat attribué est corrigé avec un test, ou rejeté avec justification. `uv run pytest` et `uv run ruff check src tests` verts. Tout est commité.
