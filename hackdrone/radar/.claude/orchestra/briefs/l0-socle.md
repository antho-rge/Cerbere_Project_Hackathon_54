You are worker `l0-socle`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l0-socle`, based on `main`. Stay inside this worktree.

**Lis d'abord les règles communes : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (obligatoire).**

## Overall goal
Implémenter la chaîne radar décrite dans `docs/SPEC.md` (radar CW 2 tons HackRF TX + RTL-SDR RX, traitement numpy, sortie UDP JSON). Ton lot est le socle sur lequel 6 workers vont démarrer en parallèle juste après toi : il doit être **rapide (viser 20 min) et stable**.

## Your piece : lot L0 « Socle » (spec §6.1–6.5, §8 L0)
Fichiers : `pyproject.toml`, `.python-version` ("3.12"), `.gitignore` (ajouter `runs/`, `bundle/`, `dist/`, `*.npz` ; `uv.lock` est COMMITTÉ), `README.md` (squelette court en français), `src/radar/{__init__,__main__,cli,config,types,iqformat}.py`, `tests/test_config.py`, `tests/test_iqformat.py`, `tests/test_cli.py`, `docs/DECISIONS.md` (créer, avec un en-tête et tes lignes).

Points clés :
- `pyproject.toml` exactement selon §6.2 (hatchling, `src/radar`, extra `plot`, groupe dev pytest, script `radar`, pytest `testpaths=["tests"]` + marqueur `slow`). Committe `uv.lock`.
- `cli.py` : table **complète et figée** des 12 sous-commandes (§6.3), import paresseux `module:fonction`, chaque module expose `main(argv: list[str]) -> int` (ou la fonction nommée). Si le module ou la fonction n'existe pas encore (ImportError/AttributeError du module visé lui-même) : afficher « sous-commande pas encore implémentée » sur stderr, code 2. Attention : ne masque pas une ImportError interne à un module existant (ne capture que `ModuleNotFoundError` dont `.name` est le module visé, et l'AttributeError sur la fonction). `radar --help` / `radar` sans argument liste les 12 sous-commandes avec une description. `main(argv=None) -> int`, et `__main__.py` fait `sys.exit(main())`.
- `config.py` : dataclass `RadarConfig` exactement §6.4, propriétés (`n_tones`, `wavelength_m`, `delta_f_hz`, `unambiguous_range_m`, `rx_offsets_hz`, `tx_offsets_hz`, `doppler_band_hz`, `chunk_samples`, et ajoute `effective_max_range_m` = max_range_m ou R_u/2), `from_profile` (3 profils du §5.1), `validate()` (contraintes §5.1 : offsets multiples de 1 kHz côté TX et RX, |offset TX| ≤ 875 kHz, 50 kHz ≤ |offset RX| ≤ 1 MHz, rapports de décimation entiers rx_rate/stage1_rate et stage1_rate/slow_rate, `hop ≤ frame_len ≤ nfft`, tones non vides, 0 ≤ tx_vga_gain ≤ 47), `add_common_args(parser)`, `config_from_args(args)` avec l'ordre de priorité profil < `--config` JSON < `radar_calib.json` du cwd (seulement `range_offset_m`, `baseline_m`, `rx_gain_db`) < options CLI. Les options CLI non fournies doivent valoir `None` (default=None) pour ne pas écraser. Tolérance multiple de 1 kHz : utilise un arrondi robuste (ex. `abs(o/1000 - round(o/1000)) < 1e-6`) car 868.95e6 − 869.45e6 n'est pas exact en flottant.
  `config_from_args` doit aussi pouvoir accepter un argparse Namespace ne contenant qu'une partie des options (utilise `getattr(args, name, None)`) : d'autres lots ajouteront leurs propres options.
  `--allow-amp` met `tx_amp_enable=True`. Ajoute un helper `cfg.to_dict()` / `RadarConfig.from_dict(d)` (JSON-sérialisable, tuples ↔ listes) : il servira à l'enregistreur et aux métadonnées.
- `types.py` : `Detection` et `IQSource` exactement §6.5.
- `iqformat.py` : §6.5 (`cu8_to_complex`, `complex_to_cu8`, `complex_to_cs8(x, scale)` = clip(round(x·scale), −127, 127) en int8 I/Q entrelacés, `clip_fraction`). Vectorisé numpy, complex64.

## Done when
- `uv sync && uv run pytest -q` vert ; `uv run radar --help` liste les 12 sous-commandes ; `uv run radar run` rend 2 avec « pas encore implémentée ».
- Tests : les 3 profils valident ; `wide` → `delta_f_hz == 1e6`, `unambiguous_range_m ≈ 149.9`, bande Doppler ≈ (11.6, 174) Hz ; un ton à 300 Hz d'un multiple de 1 kHz est refusé ; aller-retour cu8 exact à ±1 pas ; priorité config (calib json dans un tmp cwd via monkeypatch.chdir) ; cli code 2.
- Commits faits.

## Constraints
Voir `_common.md`. Pas de port réseau nécessaire.

## When finished
Commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.
