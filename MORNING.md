# MORNING — chaîne RADAR (état au fil de la nuit)

Dernière mise à jour : 12/12 02:40 — orchestrateur `orch-radar`.

## Décisions à valider par Nathan
- (aucune pour l'instant)

## Ce qui marche (sur `main`)
- Socle : `uv sync && uv run pytest -q` (222 tests verts), `uv run radar --help` liste les 12 sous-commandes.
- **Contrat UDP (MVP-1)** : `radar fake` (messages simulés, scénarios approach/recede/flyby/hover/empty) et `radar listen --validate`. La chaîne fusion peut s'en servir dès maintenant.
- Simulateur IQ (`radar sim`), bilan de liaison (`radar budget`), émission (`radar txgen`, `radar tx` — jamais lancé pour de vrai), sources IQ (rtl_sdr / fichier / simulateur, faux binaires dans `tools/`).
- Traitement complet (channelizer + Doppler + distance + signe) validé hors ligne sur le simulateur (contrôle de l'orchestrateur, 12 s par scénario) :

| Scénario | Détection | Erreur Doppler médiane | Erreur distance médiane (abs) | Signe |
|---|---|---|---|---|
| approach −60 dBc, `wide` | 100 % | 0,03 Hz | 0,67 m | 100 % (`mt`) |
| weak −70 dBc, 30 m | 100 % | 0,11 Hz | 2,9 m | 97 % |
| recede −60 dBc | 100 % | 0,02 Hz | 0,82 m | 100 % |
| approach `legal` −60 dBc | 100 % | 0,02 Hz | 3,8 m | 100 % |
| approach `cw` | 100 % | 0,04 Hz | — | 82 % (pas de distance ⇒ signe par défaut) |
| empty / hover / walker | 0 fausse détection | | | |

- Scripts Pi (`scripts/radar`, `pi_setup.sh`, `pi_bundle.sh`, `deploy_pi.sh`) ; `bundle/` rempli (pilote rtl-sdr-blog + roues numpy aarch64 cp311/cp313).
- Point technique : l'étage 1 du channelizer est un CIC d'ordre 3 (pas une moyenne simple) pour supprimer une fausse raie ~20 Hz due à l'autre ton (cf. DECISIONS [L4]).

## En cours
- L7 `radar run` / `radar replay` / enregistrement ; L9 `gain-scan` / `check` / `calibrate`.
- Ensuite : L10 intégration de bout en bout, L11 docs (README, RUNBOOK), revue adversariale, bonus.

## Comment lancer
```bash
cd ~/hackdrone/radar
uv sync
uv run pytest -q
uv run radar --help
```

## Démo
```bash
# terminal 1 : écoute et valide les messages (port 5005 = celui de la fusion ; ne pas lancer si la fusion écoute déjà)
uv run radar listen --port 5005 --validate
# terminal 2 : messages radar simulés (survol aller-retour), en boucle
uv run radar fake --scenario flyby --loop --port 5005
```
(`radar run --source sim` arrive avec L7.)

## À valider avec le matériel
Voir `docs/SPEC.md` §7 et §9 (le runbook définitif sera `docs/RUNBOOK.md`).

## Problèmes connus
- (aucun pour l'instant)

## Décisions de la nuit
Voir `docs/DECISIONS.md`.
