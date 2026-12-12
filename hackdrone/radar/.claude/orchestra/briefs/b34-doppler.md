You are worker `b34-doppler`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-b34-doppler`, based on `main`. Other workers are changing other files in parallel: stay inside this worktree and inside YOUR file list.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
La chaîne radar de `docs/SPEC.md` est entièrement implémentée, testée de bout en bout et revue sur `main` (lis README.md, docs/DECISIONS.md, docs/E2E_RESULTS.md). Tu fais un **bonus** du §8 « Bonus ». Rien ne doit changer par défaut : la fonction est désactivée tant que l'option n'est pas donnée, et tous les tests existants restent verts sans modification de leurs seuils.

## Your piece : B3 « Réjection 50/100 Hz » et B4 « Trois tons » (tous deux dans `doppler.py`)
Fichiers : `src/radar/doppler.py`, `src/radar/config.py` (option commune `--notch` et éventuel profil), `tests/test_doppler.py`, `tests/test_config.py`, + un test de bout en bout dans un **nouveau** fichier `tests/test_bonus_dsp.py` (sim → channelizer → doppler).
- **B3** : `RadarConfig.notch_hz: tuple[float, ...] = ()` ; option `--notch 50,100` ; les bins à ±3 Hz de ces fréquences sont exclus de la recherche du pic (et du calcul du bruit médian si c'est plus juste — décide et documente). Test : raie d'amplitude parasite forte à 50 Hz dans l'enveloppe + vraie cible à 29 Hz ⇒ sans `--notch` le pic est pris à 50 Hz, avec `--notch 50,100` à 29 Hz ; et bruit + raie 50 Hz seule ⇒ aucune détection avec notch.
- **B4** : K = 3 tons (ex. `--tones 868.95e6,869.45e6,869.95e6` avec des centres valides — vérifie `validate()` et le channelizer ; si le ton du milieu tombe trop près du centre RX, choisis un jeu de 3 fréquences valide et ajoute un profil `wide3` si simple). Distance = moyenne pondérée (par 1/σ²) des estimations des paires *(lo, mid)*, *(mid, hi)*, *(lo, hi)* après résolution de l'ambiguïté de la paire à grand Δf par celle à petit Δf (ou, plus simple et suffisant : moyenne pondérée des paires dont l'estimation est cohérente avec (lo,hi) à 2σ) — décide, explique en docstring et DECISIONS. `range_sigma_m` en conséquence. K=2 : comportement **strictement identique** à l'actuel (vérifie que les tests existants passent sans changement).
- Test bout en bout trois tons à −60 dBc sur `approach` : erreur médiane de distance ≤ celle de `wide` + 0,5 m.

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par STATUS / SUMMARY / FILES / TESTS.
