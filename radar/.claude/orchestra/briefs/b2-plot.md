You are worker `b2-plot`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-b2-plot`, based on `main`. Other workers are changing other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
Chaîne radar de `docs/SPEC.md`, déjà fonctionnelle sur main (`radar run`, enregistrement `runs/<date>/` par `recorder.py`). Ton lot est le bonus B2 (spec §8 Bonus) : des figures pour la présentation de demain.

## Your piece : B2 « Figures » — `radar plot`
Fichiers : `src/radar/plot.py`, `tests/test_plot.py` (+ une ligne `docs/DECISIONS.md`). `cli.py` route déjà `plot` vers `radar.plot:main`.
- `radar plot runs/<dossier> [--out DIR]` produit des PNG : (1) spectrogramme Doppler (temps × fréquence 0–200 Hz) calculé à partir des `slow_*.npz` (enveloppe |z_k| comme `doppler.py` : normalisée, détrend, Hann, combinaison des tons) avec les détections superposées (points `doppler_hz` depuis `detections.jsonl`) ; (2) distance en fonction du temps (points `range_m` ± `range_sigma_m`) ; (3) SNR et niveau direct par ton en fonction du temps. Titres et axes en français. Lit le format de `recorder.py` sur main (lis-le). Accepte aussi un `.cu8` (le passe dans le pipeline sans réseau, en mémoire) si simple ; sinon seulement les dossiers `runs/`.
- matplotlib est un extra optionnel (`plot`) : import paresseux ; s'il manque, message clair « uv sync --extra plot » et code 2. Backend `Agg`.
- Tests : génère un petit run avec `run_pipeline` + `Recorder` (source sim, 3 s, sans réseau ou port éphémère) dans tmp_path, puis `radar plot` crée les PNG non vides. `pytest.importorskip("matplotlib")`. Lance les tests avec `uv run --extra plot pytest -q tests/test_plot.py` et aussi `uv run pytest -q` (sans extra : skip propre).
- Ajoute à la fin une démo : `uv run --extra plot radar run --source sim --scenario flyby --max-seconds 25 --no-realtime --record --port 5606 --quiet` puis `radar plot` sur le dossier créé ; copie les PNG produits dans `docs/figures/` (committés, < 300 Ko chacun) pour la présentation.

## Done when
`radar plot` marche sur un run réel du simulateur, PNG dans `docs/figures/`, tests verts (avec et sans extra), tout le dépôt vert.

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert, commit, puis termine par STATUS / SUMMARY / FILES / TESTS.
