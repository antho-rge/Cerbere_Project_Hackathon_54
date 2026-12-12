You are worker `l9-diag`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l9-diag`, based on `main`. Other workers may change other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (règles de la nuit) et `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_interfaces.md` (signatures inter-lots).**

## Overall goal
Implémenter la chaîne radar de `docs/SPEC.md`. Les lots L0–L8 sont sur `main` (regarde `git log` et `docs/DECISIONS.md`). Utilise-les.

## Your piece : lot L9 « Outils de mise en route » (spec §6.10, §6.11, §8 L9)
Fichiers : `src/radar/diag.py`, `src/radar/calibrate.py`, `tests/test_diag.py`, `tests/test_calibrate.py`.
- `radar gain-scan [--source rtl|sim] [--save]` (`diag.main_gain_scan`), `radar check [--seconds 10] [--source …]` (`diag.main_check`), `radar calibrate --true-range R [--seconds 20] [--v-min 0.5] [--source sim --scenario …]` (`calibrate.main`), exactement §6.10–6.11, messages en français, codes de sortie spécifiés. Réutilise `sources.make_source`/`add_source_args`, `channelizer`, `doppler`, `pipeline.run_pipeline`, `link`.
- `gain-scan --source sim` : le simulateur doit modéliser l'effet du gain (ex. le niveau d'entrée et le bruit montent avec le gain RTL ; écrêtage au-dessus d'un certain gain) — ajoute si nécessaire un paramètre minimal dans `SimParams`/`SimSource` (additif, rétrocompatible) ; ou modélise le gain dans `diag.py` pour la source sim. Décide et note.
  Pour `rtl` : relance `rtl_sdr` à chaque gain (via `RtlSdrSource` avec cfg.rx_gain_db changé), lecture 0,3 s après settle.
- `--save` : écrit/merge `radar_calib.json` dans le cwd (clé `rx_gain_db`) sans effacer les autres clés.
- `check` : par seconde et par ton : niveau direct dBFS, écart de fréquence, accrochage ; puis écrêtage (%), plancher de détection en dBc (13 dB au-dessus du bruit médian de l'enveloppe dans la bande Doppler, ramené en dBc du niveau direct — explique la formule dans une docstring), portée correspondante pour 0,01 m² à −30/−40/−50 dB via `link.py`. Code 0 si deux tons accrochés et écrêtage < 1 %, sinon 1 + diagnostic en français.
- `calibrate` : médiane des `range_m` publiés (≥ 20 trames avec distance, sinon échec expliqué, code 1), `range_offset_m = true_range − médiane` + offset existant, écrit `radar_calib.json` (merge), affiche l'écart-type. Avec `--source sim`, ajoute une option de test `--sim-bias M` (ou passe par la config) pour simuler un biais de distance de M mètres (ex. décaler la phase de référence ou `range_offset_m` négatif dans la config de traitement) ; le test : biais 4 m retrouvé à ±1,5 m.
- **Tests dans un `tmp_path` (monkeypatch.chdir)** : ne jamais écrire `radar_calib.json` à la racine du dépôt. **Port de démo réservé : 5604.**

## Done when
§8 L9 : `uv run radar gain-scan --source sim` recommande un gain et rend 0 ; `uv run radar check --source sim --seconds 3` affiche deux tons accrochés, un plancher entre −60 et −85 dBc, rend 0 ; test calibrate biais 4 m ±1,5 m écrit dans `radar_calib.json`. Tout le dépôt vert.

## When finished
Commits petits et fréquents pendant le travail. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.

## Note de l'orchestrateur (ordre de travail)
`pipeline.py` (L7 : `run_pipeline`, framer, puits) est en cours d'écriture par un autre worker et sera mergé sur `main` sous ~30–45 min. Commence par `gain-scan` et `check` (ils n'ont besoin que de `sources`, `channelizer`, `doppler`, `link`, déjà sur main). Pour `calibrate`, si `radar.pipeline` n'est pas encore sur `main`, écris une petite boucle locale channelizer→framing→doppler ; quand `pipeline.py` sera sur main (`git log main`), `git rebase main` et réutilise `run_pipeline` si c'est simple. Ne modifie pas `pipeline.py`.
