# MORNING — synthèse de la nuit (superviseur, 12/12 07:25)

Les deux chaînes sont **terminées**, sur `main`, tests vérifiés par le superviseur. Rien n'a encore tourné sur le vrai matériel.

## Radar — `radar/MORNING.md`, runbook `radar/docs/RUNBOOK.md`
- Spec complète + bonus B1–B5, **476 tests verts**, deux revues adversariales agy (25 + 12 constats) corrigées.
- Émission par défaut : profil `wide` (868,95 + 869,95 MHz). **Sans accord des organisateurs : `--profile legal`.**
- Simulateur : `cd radar && uv run radar fake --scenario flyby --loop --port 5005`

## Passive + fusion — `passive-fusion/MORNING.md`, runbook `passive-fusion/docs/RUNBOOK.md`
- Spec L0–L12 + bonus B1–B6, **599 tests verts (~30 s)**, deux revues agy (22 + 15 constats) corrigées.
- Démo simulée (plan B toujours dispo) : `cd passive-fusion && bash scripts/demo_sim.sh` → http://localhost:8000
- Démo deux chaînes (fusion + vrai `radar fake`) : `bash scripts/demo_full.sh` — 0 écart de contrat.
- Chaîne réelle : `bash scripts/run_live.sh` (30 s de référence **sans drone**).
- API Tektronix 1.0.0014 dans `vendor/tekrsa/`, droits USB faits. Le backend RSA réel n'a jamais touché l'appareil : correctifs éventuels dans `TekRsaDevice` (`src/pf/spectrum/rsa.py`).

## Ce matin, dans l'ordre
1. `lsusb -d 0699:` puis `cd passive-fusion && uv sync --extra rsa && uv run pf-rsa-check` (RSA306B en USB 3).
2. Pi : flasher la carte SD (`radar/docs/RUNBOOK.md`), `hackrf_info`, `rtl_test -t`.
3. Demander aux organisateurs l'autorisation d'émettre à 868–870 MHz, et aux télépilotes la bande des drones.
4. Calibrations en vol (20 / 50 / 100 m) puis fusion en réel.

## Datasets
`scripts/download_data.sh` : RFUAV, DroneRF, drone_vs_bird OK ; Seraphim en cours (5,3 Go / ~9 Go à 07:20), log `data/download.log`.

## Incident de la nuit
Limite d'usage à 05:00 : le watchdog (`night/watchdog.sh`) n'a pas détecté le message et n'a relancé personne ; reprise manuelle à 06:58 (≈ 2 h perdues côté passive-fusion, qui avait déjà fini l'essentiel).
