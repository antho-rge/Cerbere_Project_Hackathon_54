You are worker `l7-pipeline`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l7-pipeline`, based on `main`. Other workers are changing other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (règles de la nuit) et `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_interfaces.md` (signatures inter-lots).**

## Overall goal
Implémenter la chaîne radar de `docs/SPEC.md` (radar CW 2 tons HackRF TX + RTL-SDR RX sur Pi, traitement numpy, sortie UDP JSON vers la fusion). Sont déjà sur `main` : socle (config, types, iqformat, cli) et les lots déjà mergés (regarde `git log`). Utilise-les, ne les réécris pas.

## Your piece : lot L7 « Chaîne temps réel, enregistrement, rejeu » (spec §6.9 pipeline/recorder, §8 L7) — c'est le MVP-3
Fichiers : `src/radar/pipeline.py`, `src/radar/recorder.py`, `tests/test_pipeline.py`.
Sur main : `messages.py` (L1), `channelizer.py` (L4), `doppler.py` (L5), `sources.py` (L6, fabrique `make_source` / `add_source_args`), `hackrf_tx.py` (L3) si mergé — regarde ce qui est là.
- `run_pipeline(cfg, source, sinks, recorder=None, max_seconds=None, t0=None) -> dict` exactement §6.9 : `Channelizer.process` → tampon glissant `(K, ·)` + tampon `locked` → une trame toutes les `hop` → `DopplerProcessor.process_frame(z, t, locked=all(locked trame), clip_fraction=max des blocs de la trame, direct_dbfs, freq_offset_hz)` → chaque puits. `t = t0 + (indice global du centre de trame)/slow_rate` (centre = premier indice + frame_len/2). `t0` : `time.time()` à la réception du premier bloc moins la durée de ce bloc ; pour un rejeu, `t0` des métadonnées sinon l'heure courante. Stats rendues : trames, détections, blocs, secondes traitées, erreurs UDP, durée réelle, ratio temps réel.
  Sépare l'étage « trames à partir du temps lent » (`Framer` ou fonction) pour que le rejeu d'un `slow_*.npz` réutilise exactement le même code sans channelizer.
- Puits : `UdpSink(cfg, mirrors=())` (via `messages.detection_to_message` + `UdpSender`) et `ConsoleSink` (une ligne lisible par trame, §6.9 : heure, `DET`/`---`, SNR, Doppler, vitesse, distance ± sigma, source du signe, niveau direct, écart de fréquence ; en français ; `--quiet` ⇒ seulement les détections, ou une ligne de résumé par seconde — décide).
- `recorder.py` : `Recorder(base_dir="runs", cfg, record_iq_s=0)` crée `runs/<AAAAMMJJ-HHMMSS>/` avec `config.json` (cfg.to_dict() + version), `detections.jsonl` (Detection complète, champs debug compris, `dataclasses.asdict`), `slow_000.npz`, `slow_001.npz`… (un par minute : `z (K,N) complex64`, `t0`, `slow_rate`, `locked`), `iq.cu8` + `iq.cu8.json` si demandé (plafond 120 s). Écriture robuste (flush régulier ; fermeture propre).
- CLI : `main(argv)` = `radar run` avec `--source {rtl,sim,file}` (défaut rtl), `--scenario`, `--file`, `--tx` (lance `HackrfTx` avant la source, l'arrête à la fin ; si `hackrf_tx` absent, erreur claire), `--record`, `--record-iq S`, `--mirror HOST:PORT` (répétable), `--quiet`, `--max-seconds`, + options communes (`add_common_args`). `main_replay(argv)` = `radar replay CHEMIN` (`.cu8` via `FileSource`, ou `slow_*.npz` / dossier `runs/…` ⇒ framer direct), `--no-realtime` par défaut, `--realtime` optionnel, mêmes puits.
- Ctrl-C (SIGINT) : arrêt propre (fermer source, émetteur, enregistreur), code 0, en < 3 s.
- Tests : utilise une source factice définie dans le test (deux tons + écho en numpy, ou `IQSimulator` de `sim.py` qui est sur main). **Port de démo réservé : 5602** ; les tests utilisent des ports éphémères. Pour le test SIGINT, lance `python -m radar run --source sim …` en sous-processus (avec `RADAR_HACKRF_BIN` pointant sur `tools/fake_hackrf_transfer.py` si tu testes `--tx`).
- Performance : la boucle doit tenir ≥ 2× le temps réel sur PC (cible Pi : < 50 % d'un cœur).

## Done when
Tests §8 L7 : source factice de 6 s ⇒ ~43 trames, `t` croissant au pas de 0,128 s ; datagrammes reçus sur socket locale tous valides (`messages.validate`) ; `--record` crée `config.json`, `detections.jsonl`, `slow_000.npz` ; `radar replay` de ce `slow_000.npz` redonne les mêmes détections (mêmes `detected`, Doppler à ±0,1 Hz) ; SIGINT sur le sous-processus ⇒ fin < 3 s, code 0. Démo manuelle : `uv run radar run --source sim --scenario approach --max-seconds 10 --port 5602` affiche des lignes `DET` avec Doppler ≈ +29 Hz et une distance décroissante. Tout le dépôt vert.

## When finished
Commits petits et fréquents pendant le travail. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.

## Note de l'orchestrateur (ordre de travail)
`sources.py` (L6 : `SimSource`, `FileSource`, `RtlSdrSource`, `make_source`, `add_source_args`) est en cours d'écriture par un autre worker et sera mergé sur `main` dans ~30 min. Commence par `run_pipeline`, le framer, les puits, `recorder.py` et leurs tests (source factice dans le test ou `IQSimulator` de `radar.sim`, déjà sur main). Pour la CLI, importe `radar.sources` paresseusement ; quand je te le dirai (ou si tu vois `src/radar/sources.py` sur `main` : `git log main`), fais `git rebase main` et branche la CLI dessus. Ne réécris pas sources.py toi-même.
Ne pas oublier : `L` est compté une seule fois — le simulateur fait direct `−2π f_k L/c`, écho `−2π f_k·2R/c` ; `doppler.py` le gère déjà.
