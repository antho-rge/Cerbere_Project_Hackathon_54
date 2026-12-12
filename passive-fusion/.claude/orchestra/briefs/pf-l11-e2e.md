Tu es le worker `pf-l11-e2e`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l11-e2e`, partie de `main` (les lots dont tu dépends y sont déjà fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot : L11 — Bout en bout en temps virtuel + réglage de la fusion (niveau P0, critique pour la démo)
Spec : critères **L11** au §9.3 (a à f + scénarios none/far/hover), §7.12 (moteur), §7.11 (simulateur), §8.1 (cibles assouplissables de 30 % au plus, avec une ligne dans `NOTES.md` ; jamais de skip ni de suppression).
Fichiers : `tests/test_e2e_engine.py` (nouveau) ; tu peux ajuster les **valeurs par défaut** et corriger des bugs dans `src/pf/fusion/*.py` (tu es le seul lot de la vague 2 à y toucher). Ne change pas les signatures publiques. Ne touche pas `src/pf/sim_msgs.py` sauf bug avéré (note-le alors dans `NOTES.md`).

Méthode : alimente `FusionEngine` avec `generate(SCENARIOS[...], seed=s)` pour s de 0 à 4, temps virtuel (`on_message(msg, t)` avec `t` = temps virtuel du générateur ; ignore les `Truth` pour le moteur mais garde-les pour comparer), état échantillonné à 5 Hz via `state(t)`. Écris d'abord un petit script de diagnostic (non commité, ou dans `tests/` comme utilitaire privé) qui affiche par seed les métriques a–f, pour voir où on en est avant de régler.

Pistes si un critère échoue (vérifie avant de régler) : porte trop étroite ou trop large pour les aberrations radar (critère f), plancher d'incertitude (règle 9) vs couverture 3σ (critère c / hover), `drift_db_per_sqrt_s`, `sigma_meas_db` et `p0_max_radar_age_s` pour le recalage P0 (d), `coast_s`/`drop_s` pour (e), `radar_confirm` pour (b). Le moteur doit rester conforme aux 11 règles du §7.12 : règle d'abord, réglage ensuite.

## Terminé quand
- `uv run pytest tests/test_e2e_engine.py` passe pour les 5 graines (temps total de ce fichier < 20 s).
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité. Ton résumé final donne, pour `demo`, les valeurs mesurées de chaque critère (pire graine).

## Constats du lot L3 à traiter (détails en fin de `NOTES.md`)
- Avec des seaux passifs d'1 s, 5 rejets passifs en 3 s sont impossibles : une piste passive fausse n'est remplacée qu'après `drop_s`. Décide (par ex. compter les rejets sur une fenêtre plus longue pour la source passive) et note-le.
- Rejeu manuel de la démo par L3 : après la perte du radar, en éloignement à 4 m/s, la distance passive seule reste en retard de 20–35 m alors que le σ affiché n'est que de 6–8 m : plancher de la règle 9 trop optimiste et/ou filtre trop lent sur le passif. C'est exactement ce que testent (c), (d) et hover : corrige-le.
- `status` ne décrit que la piste ; le bandeau s'appuie sur `verdict`.
