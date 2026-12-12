Tu es le worker `pf-l7-hackrf`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l7-hackrf`, partie de `main` (le socle L0 y est déjà fusionné). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.

## Ton lot : L7 — Backend de repli `hackrf_sweep` (niveau P4)
Spec : §7.9 en entier, §7.5, critères **L7** au §9.3.
Fichiers exclusifs : `src/pf/spectrum/hackrf.py`, `tests/test_hackrf.py`, `tests/fixtures/hackrf_sweep_sample.csv`.

**Ne lance jamais `hackrf_sweep`** (ni aucun binaire hackrf) : aucun HackRF n'est branché et un autre agent pourrait en avoir besoin. Les tests injectent des lignes (`lines=`) ; la fixture CSV est fabriquée (3 balayages, lignes dans le désordre, une ligne tronquée, une valeur `-inf`), au format `date, time, hz_low, hz_high, hz_bin_width, num_samples, dB, dB, ...`.

Points d'attention : fin de balayage = on revoit un `hz_low` déjà vu ; tri par fréquence ; ne garder que les cases dans `bands_hz` ; `-inf`/absurdes → −150 ; `calibrated=False`, `rbw_hz = bin_hz`. `sweep_command()` renvoie la liste d'arguments (préfixe `stdbuf -oL` si `shutil.which("stdbuf")`). `HackrfSweepSource` sans `lines` lance le sous-processus paresseusement dans `frames()`, vide stderr dans un fil (garde les 20 dernières lignes pour le message d'erreur si le processus meurt), `close()` termine proprement le processus ; avec `lines`, aucun sous-processus. Expose les gains (`lna_db`, `vga_db`, `amp`) dans un attribut `meta` pour que `pf-detect` les mette dans `Reference.meta`.

## Terminé quand
- `uv run pytest tests/test_hackrf.py` passe, couvrant toute la liste **L7** du §9.3.
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité.
