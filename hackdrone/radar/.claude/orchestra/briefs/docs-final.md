You are worker `docs-final`, started by an orchestrator Claude session, as one piece of a larger task.
You run in your own git worktree on branch `worktree-docs-final`, based on `main`. Stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
La chaîne radar (`docs/SPEC.md`) est complète sur `main`, avec les corrections de la revue adversariale (`/home/nathan/hackdrone/radar/.claude/orchestra/review-mvp.md`) et les bonus B1 (`--confirm M/N`), B2 (`radar plot`), B3 (`--notch`), B4 (trois tons), B5 (brouilleur LoRa simulé, scénario `lora`). Nathan lira la doc demain matin à 8 h 30 avant de brancher le matériel : elle doit être **exacte et directement utilisable**.

## Your piece : mise à jour finale de `README.md` et `docs/RUNBOOK.md` (+ `docs/E2E_RESULTS.md` si des chiffres ont changé)
- Relis `git log` depuis le commit `0df8991` (dernière version des docs) et `docs/DECISIONS.md` : mets les deux documents à jour pour tout ce qui a changé. En particulier : `radar plot` existe maintenant ; options `--confirm`, `--notch`, trois tons, scénario `lora` ; SIGTERM/SIGHUP/kill -9 arrêtent maintenant `hackrf_transfer` (garde quand même le conseil Ctrl-C + `pgrep -a hackrf_transfer`) ; gain 0 dB envoyé en `-g 0.1` (rtl_sdr : `-g 0` = AGC) ; BLAS mono-thread par défaut dans le paquet (vérifie si l'`export OMP_NUM_THREADS=1` du runbook est encore utile, simplifie si non) ; délai d'attente de lecture rtl_sdr ; `radar run --tx` s'arrête si l'émetteur meurt ; boucle de suivi du 2e ordre.
- **Exécute à nouveau chaque commande documentée** (faux binaires `RADAR_RTL_SDR_BIN=$PWD/tools/fake_rtl_sdr.py RADAR_HACKRF_BIN=$PWD/tools/fake_hackrf_transfer.py`, `FAKE_RTL_FAST=1`, ou `--source sim`) et remplace les sorties d'exemple si elles ont changé. Port de démo réservé : **5612**. `radar_calib.json` uniquement dans un dossier temporaire.
- Ajoute au README une section « Interface avec la chaîne fusion » : contrat UDP §4, convention de signe (approche ⇒ `doppler_hz > 0`, `v_radial_mps < 0`, identique à `pf` côté fusion : `--radar-v-sign 1` par défaut est correct), et le fait que l'orchestrateur a vérifié que 176/176 messages réels de `radar run`/`radar fake` sont acceptés par le décodeur de la fusion (`pf.contract.decode`, dépôt `/home/nathan/hackdrone/passive-fusion`, en lecture seule — ne le modifie pas).
- Ajoute en tête du RUNBOOK un encadré « Si on n'a que 15 minutes » (le chemin minimal : deploy → pi_setup → tx + gain-scan --save → run --tx --host PC_IP) et une section « Que regarder dans la console » (lecture d'une ligne `DET`, sens des champs, valeurs normales et anormales du niveau direct, de l'écart de fréquence, de la source du signe).
- Ne modifie aucun code. Si une commande documentée ne marche pas, signale-le dans ton SUMMARY (et documente le contournement).

## Done when
README et RUNBOOK à jour, toutes les commandes ré-exécutées (liste + résultat dans ton rapport), tout le dépôt vert.

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert, commit, puis STATUS / SUMMARY / FILES / TESTS.
