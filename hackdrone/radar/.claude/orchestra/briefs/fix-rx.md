You are worker `fix-rx`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-fix-rx`, based on `main`. Other workers are fixing other files in parallel: stay inside this worktree and inside YOUR file list.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
La chaîne radar de `docs/SPEC.md` est entièrement implémentée sur `main` (lis README.md et docs/DECISIONS.md). Une revue adversariale a trouvé des défauts : `/home/nathan/hackdrone/radar/.claude/orchestra/review-mvp.md` (lis les constats cités ci-dessous ; l'orchestrateur a vérifié #1 dans le source de rtl_sdr.c). **Vérifie chaque constat toi-même** avant de corriger (la revue peut se tromper ; si un constat est faux, dis-le dans ton rapport). Pour chaque correction : un test qui échouait avant et passe après, et un commit.

## Your piece : robustesse réception et outils de mise en route
Fichiers : `src/radar/sources.py`, `src/radar/diag.py`, `src/radar/calibrate.py`, `tools/fake_rtl_sdr.py`, `tests/test_sources.py`, `tests/test_diag.py`, `tests/test_calibrate.py`.
Constats : **#1** (`-g 0` = AGC dans le vrai rtl_sdr : `gain = (int)(atof(optarg)*10); if (0 == gain) auto`. Correction : pour un gain manuel < 0,05 dB passer `-g 0.1`, que nearest_gain ramène à 0 dB ; ajouter une option explicite `--rx-gain auto`? non : garder simple, documenter), **#6** (lecture avec délai d'attente : thread lecteur ou `select` avec timeout ~3 s ⇒ `RuntimeError` « rtl_sdr ne fournit plus d'échantillons (USB ?) » ; `start_new_session=True` pour que Ctrl-C n'atteigne pas rtl_sdr directement et que l'arrêt reste propre ; débit depuis `cfg.rx_sample_rate` ; `close()` remet l'état), **#15** (pour diag/calibrate : `--config` absent ⇒ message français, code 2), **#16**, **#22**.
Plus : `tools/fake_rtl_sdr.py` doit **honorer `-g`** (niveau et bruit qui montent avec le gain, écrêtage au-dessus d'un seuil, comme le modèle sim de `diag.py` ; `-g 0` ⇒ simule l'AGC en imprimant un avertissement sur stderr) pour que `test_gain_scan_rtl_fake` teste quelque chose ; et `gain-scan` doit refuser de recommander/sauver un gain nul ambigu (affiche que 0 = AGC chez rtl_sdr).

## Constraints
- Ne modifie QUE les fichiers listés (et leurs tests, + lignes en fin de `docs/DECISIONS.md`). Si une correction exige un autre fichier, décris-la dans ton SUMMARY au lieu de la faire.
- Les tests de performance sont sensibles à la charge (la machine est très chargée cette nuit) : ne crée pas de nouveau test de débit strict.

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par STATUS / SUMMARY / FILES / TESTS (avec la liste des constats corrigés / rejetés).
