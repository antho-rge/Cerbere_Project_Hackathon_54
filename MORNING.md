# MORNING — chaîne RADAR (état au fil de la nuit)

Dernière mise à jour : 12/12 02:25 — orchestrateur `orch-radar`.

## Décisions à valider par Nathan
- (aucune pour l'instant)

## Ce qui marche (sur `main`)
- L0 socle : `uv sync && uv run pytest -q` (36 tests verts), `uv run radar --help` liste les 12 sous-commandes.

## En cours
- Vague 1 en parallèle : L1 contrat UDP (`radar fake`/`listen`), L2 simulateur IQ, L3 émission HackRF, L4 channelizer, L5 Doppler/distance, L8 scripts Pi.
- Ensuite : L6 sources, L7 `radar run`/`replay`, L10 intégration, L9 mise en route, L11 docs, bonus.

## Comment lancer
```bash
cd ~/hackdrone/radar
uv sync
uv run pytest -q
uv run radar --help
```

## Démo
(à venir après L1 / L7)

## À valider avec le matériel
Voir `docs/SPEC.md` §7 et §9 (le runbook définitif sera `docs/RUNBOOK.md`).

## Problèmes connus
- (aucun pour l'instant)

## Décisions de la nuit
Voir `docs/DECISIONS.md`.
