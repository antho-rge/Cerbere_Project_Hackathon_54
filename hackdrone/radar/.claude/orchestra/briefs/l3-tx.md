You are worker `l3-tx`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l3-tx`, based on `main`. Other workers are changing other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (règles de la nuit) et `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_interfaces.md` (signatures inter-lots).**

## Overall goal
Implémenter la chaîne radar de `docs/SPEC.md` (radar CW 2 tons HackRF TX + RTL-SDR RX sur Pi, traitement numpy, sortie UDP JSON vers la fusion). Le socle L0 (`config.py`, `types.py`, `iqformat.py`, `cli.py`) est déjà sur `main` : utilise-le, ne le réécris pas.

## Your piece : lot L3 « Émission » (spec §5.2, §6.8, §8 L3)
Fichiers : `src/radar/txgen.py`, `src/radar/hackrf_tx.py`, `tools/fake_hackrf_transfer.py` (exécutable, shebang `#!/usr/bin/env python3`, chmod +x), `tests/test_txgen.py`, `tests/test_hackrf_tx.py`.
- Exactement §5.2 et §6.8. `tx_buffer_length` : plus petit `N = 131072·m` avec `N·o_k/fs` entier pour chaque ton (calcul exact en entiers : arrondir o_k au Hz), `ValueError` si `m > 125` ou si un décalage n'est pas multiple de 1 kHz. Amplitude `floor(120/K)`. Fichier par défaut `~/.cache/radar/tones_<empreinte>.cs8` (empreinte = hash des offsets/fs/amplitude) ; **dans les tests, toujours un chemin tmp_path** (ne pas écrire dans le vrai `~/.cache`, utilise monkeypatch de HOME ou un paramètre).
- `build_command` : exactement `hackrf_transfer -t <fichier> -R -f <centre_tx entier> -s 2000000 -b 1750000 -a 0 -x 30` ; binaire = `$RADAR_HACKRF_BIN` ou `hackrf_transfer`. `-a 1` seulement si `cfg.tx_amp_enable` et `allow_amp=True`, sinon `ValueError` explicite.
- `HackrfTx` : start/is_alive/stop/stderr_tail (§6.8) ; lecture de stderr dans un thread (deque). Message clair en français si « No HackRF boards found » ou binaire introuvable.
- `radar txgen --out f.cs8` (affiche durée et commande) et `radar tx` (affiche fréquences, gain, rappel « émission RF : accord des organisateurs requis », émet jusqu'à Ctrl-C). `main` dans `txgen.py`, `main` dans `hackrf_tx.py`. Options communes via `add_common_args` de `config.py`.
- `tools/fake_hackrf_transfer.py` : accepte les mêmes options, vérifie que le fichier `-t` existe (sinon code 1), écrit ses arguments (JSON, une ligne) dans `$FAKE_HACKRF_LOG` si défini, imprime sur stderr quelque chose de réaliste, puis attend SIGINT et sort en 0.
- **JAMAIS** lancer le vrai `hackrf_transfer` : dans les tests, `RADAR_HACKRF_BIN` pointe toujours sur le faux binaire (absolu).

## Done when
Tests §8 L3 : longueur multiple de 131 072 et nombre entier de périodes pour `wide`, `legal`, `cw` ; `max|échantillon| ≤ 127` ; raccord : tampon répété 3 fois ⇒ tout hors des tons sous −40 dBc ; décalage non multiple de 1 kHz ⇒ `ValueError` ; `build_command` exact ; `HackrfTx` démarre et s'arrête avec le faux binaire (et le log contient les bons arguments) ; `-a 1` refusé sans `allow_amp`. Tout le dépôt vert.

## When finished
Commits petits et fréquents pendant le travail. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.
