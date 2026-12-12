Tu es le worker `pf-l2-sim-msgs`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l2-sim-msgs`, partie de `main` (le socle L0 y est déjà fusionné). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.

## Ton lot : L2 — Simulateur de messages + `pf-sim` (niveau P0, prioritaire)
Spec : §7.11 (tout), §7.4 (scénarios), §5.2–5.3 (contrat, canal annexe `truth`), critères **L2** au §9.3.
Fichiers exclusifs : `src/pf/sim_msgs.py`, `src/pf/cli/sim.py`, `tests/test_sim_msgs.py`.

Points d'attention :
- `generate(...)` est pur et déterministe : un `numpy.random.Generator` créé depuis `seed`, temps virtuel, sortie triée par temps strictement croissant (si deux événements tombent au même instant, décale le second d'1 µs ou ordonne les flux de façon stable). Pas de `time.time()` ni de `sleep` dedans.
- Messages `rsa` : `p_dbm` = modèle par défaut de la bande (`DEFAULT_MODELS[band_key(f)]`) `.power_at(vérité)` + `p0_error_db` + masquage AR(1) (σ, τ) + bruit rapide ; `range_m`/`range_sigma_m` via le modèle **par défaut** (faux de 4 dB exprès). Détection passive : `detected` suit la présence avec un retard `rsa_latency_s` à l'allumage et à l'extinction, et seulement si `p_dbm >= rsa_floor_dbm`. Sans détection : forme du contrat avec `null`. Pertes `drop_prob`.
- Messages `radar` : détecté si présent, `|v| >= radar_min_speed_mps`, et tirage de probabilité (1 sous 25 m, linéaire à 0 à 30 m). Forme « non détecté » exacte du §7.11 (`doppler_hz=0.0`, `v_radial_mps=0.0`, `snr_db` dans [0,6], `range_*` null). Aberrations `radar_outlier_prob`.
- `Truth` émis à `truth_rate_hz`. `only="rsa"|"radar"` filtre les messages (la vérité reste émise).
- CLI `pf-sim` (§7.11) : `main(argv=None) -> int`, expose aussi une fonction `run(args, sink=...)` testable sans UDP. Envoie les messages du contrat sur `--port` via `UdpSender.send` et la vérité sur `--telemetry-port` via `send_raw` (`{"src":"truth","t":...,"present":...,"range_m":...,"v_radial_mps":...}`, sauf `--no-truth`). Temps réel divisé par `--speed`, `t` = heure réelle d'envoi. `--max-seconds` borne la durée réelle. `--loop` reboucle le scénario. Ajoute un paramètre `--t0` (origine de temps Unix du scénario, défaut : maintenant) dès maintenant : il servira à `scripts/demo_sim.sh` (L12) ; note-le dans `NOTES.md`.

## Terminé quand
- `uv run pytest tests/test_sim_msgs.py` passe, couvrant toute la liste **L2** du §9.3 (y compris le test UDP réel sur port éphémère avec `--speed 20 --max-seconds 2`).
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité.
