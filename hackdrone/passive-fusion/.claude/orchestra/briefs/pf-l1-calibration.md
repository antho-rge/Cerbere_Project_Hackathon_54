Tu es le worker `pf-l1-calibration`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l1-calibration`, partie de `main` (le socle L0 y est déjà fusionné). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.

## Ton lot : L1 — Calibration puissance → distance (niveau P3)
Spec : §7.10 en entier (format `runs/calibration.json`, signatures, règles d'ajustement), §7.3 (modèle), critères **L1** au §9.3.
Fichiers exclusifs : `src/pf/calibration.py`, `tests/test_calibration.py`.

Points d'attention : `fit` suit le tableau du §7.10 (0 point → défaut ; une seule distance distincte à 10 % près → n = 2 fixé, étiquette `"p0"` ; sinon moindres carrés, borne n dans [1,5 ; 4,0] puis réajuste P0 seul, `"p0+n(clamped)"`) ; `sigma_db` = max(4 ; RMS des résidus) avec ≥ 3 points, sinon 6. `load(None)` et fichier absent/corrompu → `DEFAULT_MODELS` sans exception. `add_point` écrit de façon atomique (fichier temporaire dans le même dossier + `os.replace`), crée le dossier si besoin, met à jour `updated` (ISO 8601 avec fuseau) et `fit`. `reset(path, band=None)` efface une bande ou tout. Utilise `tmp_path` dans les tests.

## Terminé quand
- `uv run pytest tests/test_calibration.py` passe, couvrant toute la liste **L1** du §9.3.
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité.
