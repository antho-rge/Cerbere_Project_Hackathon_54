You are worker `fix-tx-run`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-fix-tx-run`, based on `main`. Other workers are fixing other files in parallel: stay inside this worktree and inside YOUR file list.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
La chaîne radar de `docs/SPEC.md` est entièrement implémentée sur `main` (lis README.md et docs/DECISIONS.md). Une revue adversariale a trouvé des défauts : `/home/nathan/hackdrone/radar/.claude/orchestra/review-mvp.md` (lis les constats cités ci-dessous ; l'orchestrateur a vérifié #1 dans le source de rtl_sdr.c). **Vérifie chaque constat toi-même** avant de corriger (la revue peut se tromper ; si un constat est faux, dis-le dans ton rapport). Pour chaque correction : un test qui échouait avant et passe après, et un commit.

## Your piece : sécurité de l'émission et robustesse de `radar run` / `radar replay`
Fichiers : `src/radar/pipeline.py`, `src/radar/hackrf_tx.py`, `src/radar/recorder.py`, `src/radar/link.py`, `tests/test_pipeline.py`, `tests/test_hackrf_tx.py`, `tests/test_link.py`.
Constats de la revue : **#2** (allow_amp seulement via `--allow-amp` en CLI ; `tx.start()` protégé ⇒ message français, code 1 sans trace ; afficher fréquences, gain et le rappel « émission RF : accord des organisateurs requis » avant d'émettre, comme `radar tx`), **#3** (surveiller `tx.is_alive()` pendant `run_pipeline` — p. ex. via un callback/puits ou un contrôle à chaque bloc — ⇒ message d'erreur clair en français, fin du run avec code 1), **#7** (`replay x.cu8` et `run --source file` lisent la config de `x.cu8.json` si présente : profil, tons, centres), **#14**, **#15** (pipeline, hackrf_tx, link : `--config` absent ⇒ message, code 2), **#23**.
Constat du lot docs (**critique, sécurité RF**) : un SIGTERM (`kill PID`) ou SIGHUP (coupure SSH) sur `radar tx` ou `radar run --tx` arrête Python mais **laisse `hackrf_transfer` émettre**. Corrige : SIGTERM et SIGHUP traités comme SIGINT (arrêt propre), et en dernier recours `atexit` + `finally` qui tuent le sous-processus émetteur ; en plus, lance `hackrf_transfer` de sorte qu'il meure avec le parent si possible (Linux : `preexec_fn` avec `prctl(PR_SET_PDEATHSIG, SIGTERM)` via ctypes, protégé par try). Test : `kill -TERM` du sous-processus `radar tx` (faux binaire) ⇒ le faux hackrf_transfer disparaît en < 3 s (vérifie par son PID, écrit dans `$FAKE_HACKRF_LOG` si besoin — tu peux lire ce log mais pas modifier tools/fake_hackrf_transfer.py ; s'il ne logge pas son PID, utilise `pgrep -f` avec un chemin de fichier unique au test).
Constat docs mineur : `radar run --tx` sans HackRF ⇒ trace Python (même chose que #2).

## Constraints
- Ne modifie QUE les fichiers listés (et leurs tests, + lignes en fin de `docs/DECISIONS.md`). Si une correction exige un autre fichier, décris-la dans ton SUMMARY au lieu de la faire.
- Les tests de performance sont sensibles à la charge (la machine est très chargée cette nuit) : ne crée pas de nouveau test de débit strict.

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par STATUS / SUMMARY / FILES / TESTS (avec la liste des constats corrigés / rejetés).
