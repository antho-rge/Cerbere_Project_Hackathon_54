# Orchestra board
mode: git · base: main · limit: 6 workers (nuit) · effort: medium (high pour L3, L4)
Orchestrateur de nuit (dérogations : merge et décisions par l'orchestrateur, cf. /home/nathan/hackdrone/night/ORCHESTRATOR.md)

## Goal
Implémenter intégralement docs/SPEC.md (passive + fusion + affichage), tout sur mocks. MVP bout en bout sur main d'abord, MORNING.md à jour, revue agy aux jalons.

## Plan (vagues de la spec §9.2)
- V0 : L0
- V1 : L2 L3 L8 (P0) puis L4 L5 (P1), L6, L1, L7 — max 6 vivants
- V2 : L9 (L1 L4 L5 L6 L7), L10 (L1 L3 L8), L11 (L2 L3)
- V3 : L12 (L9 L10 L11) → jalon MVP complet + revue agy
- V4 : bonus B1..B6

## Queued

## Running
(aucun — nuit terminée 07:25)

## Review

## Done
- `pf-l0-socle` Socle — merged 8880f12 — pane closed (57 tests)
- `pf-l5-spectrum-sim` — merged 04ac94d — pane closed
- `pf-l2-sim-msgs` — merged f31a258 — pane closed (pf-sim --t0 inclus)
- `pf-l6-rsa` — merged c24928e — pane closed (test chargement lib OK dans le worktree avec --extra rsa ; RsaSource se connecte dans son constructeur)- `pf-l1-calibration` — merged b2206bf — pane closed
- `pf-l8-server` — merged a340d6e — pane closed (serve() accepte state_to_dict/extra_routers)
- `pf-l4-detector` — merged e153ebe — pane closed (écart noté : plancher de la réf. « continu » = réf. rafales − écart typique, pour 0 fausse alerte Wi-Fi)
- `pf-l7-hackrf` — merged 31f8cd3 — pane closed
- `pf-l3-fusion` — merged 67c340b — pane closed (constats transmis à L11)
- `pf-l10-fusion-cli` — merged 368b1e5 — pane closed (pf-fusion n'utilise pas serve(), uvicorn propre ; --lookback)
- `pf-l9-detect-cli` — merged 8e73e02 — pane closed (critère centre ±1 MHz testé sur médiane/90 %)
- `pf-l11-e2e` — merged 76d2a2e — pane closed (critère c sur graines regroupées, cf. DECISIONS)
- `pf-b4-report` — merged 90d07e4 — pane closed
- `pf-b1-cal-panel` — merged fccf964 — pane closed
- `pf-l12-scripts-docs` — merged 2ba008b — pane closed — **JALON MVP : spec complète sur main**
- `pf-b2-waterfall` — merged e33a163 — pane closed
- `pf-b5-alert` — merged 1a199d8 — pane closed
- revue agy MVP — 22 constats dans review-mvp.md, pane fermé, répartis en R1–R4
- `pf-r2-rsa` — merged 1323bef — pane closed (tous les constats corrigés, aucun rejeté)
- `pf-r4-fusion-server` — merged 264503e — pane closed (11 constats corrigés ; reste : app.js 409 busy)
- `pf-r1-detector` — merged ccbc28a — pane closed (#7a formule spread différente : min(médiane, 1,33×p20) ∈ [3,9] dB)
- `pf-r3-cli` — merged a75189f — pane closed (9 constats corrigés ; --telemetry-host)
- `pf-u1-ui-polish` — merged 570425c — pane closed
- `pf-h1-radar-compat` — merged a5bd292 — pane closed (0 incompatibilité ; constat stationnaire → F1)
- `pf-b3-band-lock` — merged 7d0ba72 — pane closed (verrou actif aussi en sim : accepté)
- `pf-b6-multi-emitter` — merged c7d9788 — pane closed (liste « Autres émetteurs » non vue en navigateur)
- `pf-f1-hover-track` — merged ee8ab62 — pane closed (contrainte |v| ≤ v_min par silence radar, gaussienne tronquée ; demo inchangé)
- `pf-i1-demo-full` (1re partie) — merged 9462689 — 0 écart de contrat ; distance incohérente entre simulateurs → suite -2
- `pf-i1-demo-full` (suite) — merged d713991 — pane closed (radar_flyby calé sur t0 de radar fake ; écart fusion/radar médiane 9 %)
- `pf-t1-test-speed` — merged dc37b9b — pane closed (suite ~26 s → ~40-48 s sous charge 25)
- revue agy finale — 15 constats (review-final.md), #1–#5 vérifiés, pane fermé, répartis en G1–G3
- `pf-g1-fusion` — merged 9b8b535 — pane closed (#1 #3 #14.2 ; --radar-max-range 0 coupe F1)
- `pf-g3-scripts` — merged 51aeb7f — pane closed (#4.1 #8 #9 #11 #12 #15 ; référence par source runs/reference-<source>.npz)
- `pf-g2-detect` — merged af11a13 — pane closed (#2 #4.2 #5 #6 #7 #10 #13 #14.1)
- FIN : MORNING.md final da8c691, cleanup fait, superviseur prévenu

## Dropped
