You are worker `fix-misc`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-fix-misc`, based on `main`. Other workers are fixing other files in parallel: stay inside this worktree and inside YOUR file list.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
La chaîne radar de `docs/SPEC.md` est entièrement implémentée sur `main` (lis README.md et docs/DECISIONS.md). Une revue adversariale a trouvé des défauts : `/home/nathan/hackdrone/radar/.claude/orchestra/review-mvp.md` (lis les constats cités ci-dessous ; l'orchestrateur a vérifié #1 dans le source de rtl_sdr.c). **Vérifie chaque constat toi-même** avant de corriger (la revue peut se tromper ; si un constat est faux, dis-le dans ton rapport). Pour chaque correction : un test qui échouait avant et passe après, et un commit.

## Your piece : Doppler/distance, contrat UDP, configuration, petits outils
Fichiers : `src/radar/doppler.py`, `src/radar/messages.py`, `src/radar/config.py`, `src/radar/txgen.py`, `src/radar/iqformat.py`, `src/radar/fake_udp.py`, `src/radar/listen.py` et leurs tests (`tests/test_doppler.py`, `test_messages.py`, `test_config.py`, `test_txgen.py`, `test_iqformat.py`, `test_fake_udp.py`).
Constats : **#9** (pas d'IndexError ; si `f_min < 4 Hz`, décide et documente le comportement de la règle anti-fouillis), **#10** (porte de publication appliquée **après** `baseline_m/2 + range_offset_m` : `0 < range_m ≤ max_range` sinon null ; pour l'inversion de signe sous gros biais négatif, ne change pas l'algorithme mais documente la limite dans DECISIONS ; optionnel si simple et sûr : appliquer `range_offset_m` sur ρ avant le repli), **#11** (non détecté ⇒ `range_m`/`range_sigma_m` null dans `detection_to_message` ; sigma négatif impossible ; `validate` refuse `detected:false` avec distance non nulle et `range_m < 0` ; NB : contrat gelé, ces règles découlent du §4/§5.6, aucune clé ajoutée), **#13** (tons dupliqués refusés par `validate()` ; `--profile` explicite + `--config` complet : le profil CLI fixe les fréquences sauf si le fichier ou la CLI les donnent explicitement — décide une règle simple et documente ; décalages RX multiples de `rx_sample_rate // slow_rate`… vérifie la cohérence avec le channelizer, sinon multiples de 1 kHz suffisent pour les défauts), **#19**, **#21**, **#24**, **#25** points 5 et 6 (tests `--loop` et priorité de config réellement probants).
Constat du lot docs : `radar listen | grep -m1 …` ⇒ `BrokenPipeError` : sortie propre.

## Constraints
- Ne modifie QUE les fichiers listés (et leurs tests, + lignes en fin de `docs/DECISIONS.md`). Si une correction exige un autre fichier, décris-la dans ton SUMMARY au lieu de la faire.
- Les tests de performance sont sensibles à la charge (la machine est très chargée cette nuit) : ne crée pas de nouveau test de débit strict.

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par STATUS / SUMMARY / FILES / TESTS (avec la liste des constats corrigés / rejetés).
