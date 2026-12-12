Tu es le worker `pf-l5-spectrum-sim`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l5-spectrum-sim`, partie de `main` (le socle L0 y est déjà fusionné). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.

## Ton lot : L5 — Spectres synthétiques, enregistrement, rejeu (niveau P1)
Spec : §7.7 en entier, §7.5 (`SpectrumFrame`, `SpectrumSource`), §7.3 (modèle), §7.4 (scénarios), critères **L5** au §9.3.
Fichiers exclusifs : `src/pf/spectrum/sim.py`, `src/pf/spectrum/replay.py`, `tests/test_spectrum_sim.py`, `tests/test_replay.py`.

Points d'attention :
- `SimSource` : grille de 200 kHz sur `BANDS_HZ` (centres de cases, croissante, constante), bruit exponentiel en linéaire autour de `noise_dbm`, Wi-Fi en rafales (§7.7), drone plat sur `scenario.bw_hz` avec puissance **totale** = `true_model.power_at(distance)` + masquage AR(1) (σ = `shadow_sigma_db`, τ = 3 s), répartie sur les cases (donc par case : total − 10·log10(nb de cases)), fluctuation exponentielle par case, actif avec probabilité `drone_duty`. `true_model` par défaut = modèle par défaut de la bande avec P0 − 4 dB. `rbw_hz = bin_hz`, `calibrated=True`.
- Temps virtuel (`realtime=False`) : `t = t0 + k / sweep_rate_hz`, sans sleep. `realtime=True` : dort jusqu'à l'échéance. `loop=True` reboucle le scénario. Fin de scénario → fin de l'itérateur (sauf loop). Graine → trames identiques.
- Cohérence avec le détecteur (lot L4, en parallèle) : `p_dbm` intégré du détecteur = `10·log10(Σ moyenne_lin × bin_hz/rbw_hz)` ; avec `rbw_hz = bin_hz` la somme des puissances linéaires des cases du drone doit valoir la puissance totale injectée (c'est ce que teste le critère `hover`).
- `FrameRecorder` (tampon, écriture toutes les 60 s et à `close()`, écriture atomique, format `.npz` du §7.7) et `ReplaySource` (`realtime` respecte les écarts de `t`, `loop`).

## Terminé quand
- `uv run pytest tests/test_spectrum_sim.py tests/test_replay.py` passe, couvrant toute la liste **L5** du §9.3.
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité.
