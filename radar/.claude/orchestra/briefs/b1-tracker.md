You are worker `b1-tracker`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-b1-tracker`, based on `main`. Other workers are changing other files in parallel: stay inside this worktree and inside YOUR file list.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
La chaîne radar de `docs/SPEC.md` est entièrement implémentée, testée de bout en bout et revue sur `main` (lis README.md, docs/DECISIONS.md, docs/E2E_RESULTS.md). Tu fais un **bonus** du §8 « Bonus ». Rien ne doit changer par défaut : la fonction est désactivée tant que l'option n'est pas donnée, et tous les tests existants restent verts sans modification de leurs seuils.

## Your piece : B1 « Confirmation M-sur-N »
Fichiers : `src/radar/tracker.py` (nouveau), `src/radar/pipeline.py` (option `--confirm M/N` dans `radar run` et `radar replay` ; insertion du filtre entre `DopplerProcessor` et les puits), `tests/test_tracker.py`, + ajout de cas dans `tests/test_pipeline.py` si utile.
- Une détection n'est publiée (`detected:true`) que si M des N dernières trames (incluse la courante) ont un pic détecté à ±15 Hz du même Doppler (|doppler_hz| ou doppler signé ? — décide : compare `doppler_hz` signé, et accepte aussi l'égalité en valeur absolue si l'une des deux a `sign_source` ∈ {prev, default} ; documente). Sinon la trame sort `detected:false` avec `reason="unconfirmed"` (champ debug, jamais sur le port 5005), Doppler/vitesse à 0.0 et distance null, `snr_db` inchangé.
- Désactivé par défaut. `--confirm 3/5` recommandé dans l'aide. Validation du format (M ≤ N, entiers ≥ 1), message français sinon.
- Tests : séquences synthétiques de `Detection` (fausse alarme isolée supprimée ; cible stable confirmée dès la M-ième trame ; saut de Doppler > 15 Hz non confirmé) ; bout en bout `run_pipeline` sur sim `approach` avec `--confirm 3/5` : le taux de détection reste ≥ 85 % hors 2 premières secondes ; `empty` : 0 détection.
- Ne touche pas aux autres options ni au format des messages.

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par STATUS / SUMMARY / FILES / TESTS.
