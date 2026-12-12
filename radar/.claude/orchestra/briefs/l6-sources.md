You are worker `l6-sources`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l6-sources`, based on `main`. Other workers are changing other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (règles de la nuit) et `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_interfaces.md` (signatures inter-lots).**

## Overall goal
Implémenter la chaîne radar de `docs/SPEC.md` (radar CW 2 tons HackRF TX + RTL-SDR RX sur Pi, traitement numpy, sortie UDP JSON vers la fusion). Sont déjà sur `main` : socle (config, types, iqformat, cli) et les lots déjà mergés (regarde `git log`). Utilise-les, ne les réécris pas.

## Your piece : lot L6 « Sources IQ » (spec §6.9 partie sources, §8 L6)
Fichiers : `src/radar/sources.py`, `tools/fake_rtl_sdr.py` (exécutable, shebang `#!/usr/bin/env python3`, chmod +x), `tests/test_sources.py`.
- `SimSource(cfg, scenario="approach", seed=0, realtime=False, params=None, targets=None)` : enveloppe `radar.sim.IQSimulator` (L2, sur main) ; `realtime=True` cadence la lecture (horloge monotone, sleep jusqu'à l'échéance de chaque bloc) ; rend `None` après la durée du scénario si `stop_at_end=True` (défaut False : infini). Attribut `t0 = None`.
- `FileSource(path, realtime=False)` : `.cu8` (octets I,Q) ; lit le `.json` voisin s'il existe (expose `meta` : dict, `t0` si présent, `sample_rate`) ; rend `None` en fin de fichier (un dernier bloc partiel est tronqué au multiple de 2 400 inférieur, ou `None` s'il est vide).
- `RtlSdrSource(cfg, settle_s=0.5)` : commande `rtl_sdr -f <centre_rx entier> -s 2400000 -g <gain> -p <ppm> -` (binaire `$RADAR_RTL_SDR_BIN` ou `rtl_sdr`) ; lit exactement 2n octets par appel (boucle sur lectures partielles) ; jette `settle_s` secondes au démarrage ; stderr lue dans un thread (deque) ; processus mort ou binaire absent ⇒ `RuntimeError` en français avec la fin de stderr. `close()` : SIGINT puis kill après 2 s. Lancement paresseux au premier `read` ou explicite `start()`. Expose `clip_fraction` du dernier bloc (via `iqformat.clip_fraction` sur les octets) — optionnel.
- `tools/fake_rtl_sdr.py` : mêmes options que `rtl_sdr` (`-f -s -g -p` et sortie `-`), écrit sur stdout le cu8 d'un `IQSimulator` (profil déduit du centre `-f` si possible, sinon `wide` ; scénario `$FAKE_RTL_SCENARIO`, défaut `approach` ; durée infinie : le scénario boucle ou la cible reste à sa dernière position, décide), cadencé en temps réel sauf si `$FAKE_RTL_FAST=1`. Imprime sur stderr des lignes réalistes (« Found 1 device(s) … RTL-SDR Blog V4 Detected »). Sort proprement sur SIGINT/SIGPIPE/EPIPE. Il doit importer `radar` : ajoute `src/` du dépôt au `sys.path` à partir de son propre chemin.
- Ajoute dans `sources.py` une fabrique `make_source(cfg, args) -> IQSource` pour `--source {rtl,sim,file}`, `--scenario`, `--file`, `--seed` (L7 l'utilisera) et une fonction `add_source_args(parser)`.

## Done when
Tests §8 L6 : `FileSource` relit un fichier écrit par `radar sim` (ou par `IQSimulator` + `complex_to_cu8`) et rend `None` en fin ; `RtlSdrSource` avec `RADAR_RTL_SDR_BIN=<abs>/tools/fake_rtl_sdr.py` et `FAKE_RTL_FAST=1` rend des blocs de la bonne taille, et `build_command()` est exacte ; binaire absent ⇒ `RuntimeError` au message clair ; `SimSource(realtime=True)` met 1 s ± 0,2 à fournir 1 s. Tout le dépôt vert.

## When finished
Commits petits et fréquents pendant le travail. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.
