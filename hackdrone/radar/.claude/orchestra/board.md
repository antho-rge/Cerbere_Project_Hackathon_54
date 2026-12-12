# Orchestra board
mode: git · base: main · limit: 6 workers (nuit) · effort: medium (high pour L4, L5)
Nuit du 12/12 : dérogations ORCHESTRATOR.md (je merge et tranche seul). Interfaces : briefs/_interfaces.md. Règles : briefs/_common.md.
Merge : rebase moi-même la branche du worker sur main si besoin (union sur docs/DECISIONS.md via .gitattributes), tests, puis ff-only.
Ports de démo : l1 5601, l7 5602, l10 5603, l9 5604.

## Goal
Implémenter docs/SPEC.md (chaîne radar) par lots ; MVP de bout en bout sur main d'abord ; MORNING.md à jour ; revue agy aux jalons.

## Queued

## Running

## Review

## Done
- `fix2-pi` merged 6bd1e94 · `fix2-code` merged 6e7d3f5 (F1–F11 corrigés, 0 rejeté) · docs wide3 + MORNING final 88b4409
- FIN 04:50 : 476 tests verts (slow compris), aucun worker, supervisor prévenu
- revue agy finale : .claude/orchestra/review-final.md (25 corrections vérifiées ; 12 nouveaux constats F1–F12) — pane fermé
- `docs-final` (merge en cours) README/RUNBOOK/E2E_RESULTS finaux
- `b1-tracker` merged 2c42473 · `b5-lora` merged e82e225 · `b34-doppler` merged 0c200fe (408 tests verts)
- contrôle croisé : 176/176 messages radar réels acceptés par pf.contract.decode (fusion) ; même convention de signe
- `fix-misc` merged 775fce5 · `fix-tx-run` merged 0adc655 · `fix-rx` merged 05d7f6d · `fix-chan` merged b64dc58 (25 constats agy corrigés, 0 rejeté)
- `l10-e2e` merged 1c85bf1 (E2E_RESULTS.md, py3.11/numpy1.24 ok)
- revue agy MVP : .claude/orchestra/review-mvp.md (25 constats ; #1 vérifié dans rtl_sdr.c) — pane fermé
- `b2-plot` merged 1a80b76 (docs/figures/)
- `l11-docs` merged 0df8991
- `l6-sources` merged 8d7f9a8
- `l7-pipeline` merged c5ec7ab (MVP-3 : radar run/replay)
- `l9-diag` merged 64e6c2b
- `l3-tx` merged 2bc552e
- `l1-udp` merged 56427ae (MVP-1)
- `l8-scripts` merged ac072c5 (bundle/ rempli dans le worktree, à relancer sur main)
- `l2-sim` merged b69c458
- `l5-doppler` merged 0219f2c
- `l4-chan` merged ad0937e (CIC-3 étage 1)
- `l0-socle` L0 socle — merged d20e358 (+ e2ba03a .gitattributes) — pane closed

## Dropped
