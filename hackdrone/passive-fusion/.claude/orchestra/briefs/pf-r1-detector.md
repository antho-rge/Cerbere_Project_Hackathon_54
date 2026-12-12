Tu es le worker `pf-r1-detector`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-r1-detector`, partie de `main` (toute la spec et les bonus B1, B2, B4, B5 y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Contexte : correctifs de la revue adversariale
Une revue adversariale (agent agy) a produit `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/review-mvp.md` (22 constats numérotés). L'orchestrateur a vérifié les principaux. **Lis les constats qui te sont attribués ci-dessous.** Pour chacun : écris d'abord un test qui reproduit le défaut (il doit échouer), corrige, vérifie que le test passe. Si un constat s'avère faux ou si le correctif proposé est mauvais, ne le fais pas : explique pourquoi en une ligne en fin de `NOTES.md` et dans ton résumé. Ne casse aucun test existant (en particulier `tests/test_e2e_engine.py`, `tests/test_detector.py`) ; ne relâche aucune tolérance existante. Commite après chaque constat corrigé.

## Ton lot R1 — détecteur
Fichiers exclusifs : `src/pf/detect/detector.py`, `tests/test_detector.py`.
Constats : **#4** (partie détecteur : NaN/Inf dans les trames → `nanmedian`/`nanpercentile` ou remplacement par le plancher, `_arm` robuste), **#7** (a : `spread` du plancher anti-Wi-Fi estimé par un centile bas borné, par ex. `percentile(diff, 20)` borné à [3, 9] dB, reproduire le cas « 2,4 GHz seule avec Wi-Fi modéré » ; b : médiane « continu » sur fenêtre paire → médiane inférieure (`method="lower"`) pour qu'un émetteur ≤ 50 % ne soit pas classé continu ; ajouter un test 50 % à +20 dB avec tirage aléatoire), **#12** (partie détecteur : grille vide → erreur claire, `total == 0` dans `_measure`), **#16.1–16.2** (tests du détecteur), **#22** (`Reference.save` atomique + création du dossier parent).
Contrainte forte : le test 0 fausse alerte sur 3 graines doit rester vert ; lance aussi 20 graines en local (non commité) pour vérifier que tu n'as pas dégradé le taux de fausses alertes ni la détection, et donne le résultat.

## Terminé quand
- Chaque constat attribué est corrigé avec un test, ou rejeté avec justification. `uv run pytest` et `uv run ruff check src tests` verts. Tout est commité.
