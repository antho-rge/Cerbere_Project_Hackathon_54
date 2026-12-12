Tu es le worker `pf-l3-fusion`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l3-fusion`, partie de `main` (le socle L0 y est déjà fusionné). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.

## Ton lot : L3 — Fusion : Kalman, recaleur P0, moteur (niveau P0, prioritaire, cœur mathématique)
Spec : §7.12 en entier (signatures, 11 règles), §3 (décisions : temps d'arrivée, signe de la vitesse), §5.2 (lecture tolérante), critères **L3** au §9.3.
Fichiers exclusifs : `src/pf/fusion/kalman.py`, `src/pf/fusion/p0.py`, `src/pf/fusion/tracker.py`, `tests/test_kalman.py`, `tests/test_p0.py`, `tests/test_tracker.py`.

Points d'attention :
- `RangeKalman` : modèle à vitesse constante, Q du §7.12, mise à jour forme de Joseph, porte sur l'innovation normalisée (`|ν|/sqrt(S) > gate` → rejet sans rien modifier), distance bornée ≥ 0,5 m, `peek` sans effet de bord.
- `P0Recalibrator` : Kalman scalaire sur le décalage, avec dérive (`Q = drift² · dt`, utilise `t` pour le dt), R du §7.12.
- `FusionEngine` : implémente les 11 règles telles quelles. `state(t)` est une lecture pure (deux appels → même résultat). `t` absent d'un message → heure d'arrivée. `radar_v_sign` multiplie la vitesse radar. Un message `detected:false` ne porte aucune mesure (règle 3, piège principal). Seaux passifs de `passive_bucket_s` (moyenne en dB) ; la distance passive est recalculée dans la fusion avec le modèle de la bande corrigé par le recaleur de cette bande. Recalage P0 avant la mise à jour de distance (règle 5). Plancher d'incertitude (règle 9). Santé par source (règle 11) : âge, débit sur 5 s, écart d'horloge médian `t_msg − t_arrivée`, erreurs (`on_error(src)`).
- `state_to_dict(state)` : fonction de module, `json.dumps`-able (dataclasses imbriquées → dicts, None → null). Le serveur (L8) l'utilisera.
- Ne simule pas avec `pf.sim_msgs` (lot L2 en parallèle, pas encore sur main) : fabrique tes messages de test à la main dans tes tests. Le réglage de bout en bout sera fait par le lot L11 ensuite : vise des valeurs par défaut conformes à la spec, sans sur-régler.

## Terminé quand
- `uv run pytest tests/test_kalman.py tests/test_p0.py tests/test_tracker.py` passe, couvrant toute la liste **L3** du §9.3.
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité.
