# MORNING — chaîne RADAR (état au fil de la nuit)

Dernière mise à jour : 12/12 03:00 — orchestrateur `orch-radar`.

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

- **Chaîne temps réel (MVP-3)** : `radar run` (sources `rtl`/`sim`/`file`, `--tx`, `--record`, `--record-iq`, `--mirror`), `radar replay` (`.cu8` ou `runs/…/slow_*.npz`). Arrêt propre sur Ctrl-C.
- **Mise en route** : `radar gain-scan [--save]`, `radar check` (« isolomètre » : niveau direct, accrochage, écrêtage, plancher en dBc, portée), `radar calibrate --true-range R`.

- **Documentation** : `README.md` et `docs/RUNBOOK.md` (aide-mémoire, étapes 0–7 vérifiées avec les faux binaires, dépannage).
- **Figures** : `radar plot runs/<dossier>` (`uv sync --extra plot`) ; exemples dans `docs/figures/`.

## En cours
- L10 intégration de bout en bout (tests e2e, Python 3.11).
- Corrections de la revue adversariale (`.claude/orchestra/review-mvp.md`, 25 constats) en 4 lots : réception (`-g 0` = AGC chez rtl_sdr !), émission (arrêt sûr), channelizer (résidu continu, dérive forte, parasite), divers.
- Ensuite : bonus (confirmation M-sur-N, réjection 50/100 Hz, trois tons, brouilleur LoRa simulé).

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
Chaîne complète sur signal simulé (traitement réel, messages UDP réels) :
```bash
uv run radar listen --port 5005 --validate          # terminal 1 (si la fusion n'écoute pas déjà)
uv run radar run --source sim --scenario flyby       # terminal 2 : lignes DET, Doppler ≈ ±29 Hz, distance qui décroît puis croît
```
Avec les faux binaires (comme sur la Pi, sans matériel) :
```bash
FAKE_RTL_FAST=1 RADAR_RTL_SDR_BIN=$PWD/tools/fake_rtl_sdr.py RADAR_HACKRF_BIN=$PWD/tools/fake_hackrf_transfer.py \
  uv run radar run --tx --max-seconds 10
```

## À valider avec le matériel
Voir `docs/SPEC.md` §7 et §9 (le runbook définitif sera `docs/RUNBOOK.md`).

## Problèmes connus
- **(en cours de correction) Sécurité émission** : un `kill PID` (SIGTERM) ou une coupure SSH sur `radar tx` / `radar run --tx` peut laisser `hackrf_transfer` émettre. Arrêter avec **Ctrl-C** et vérifier `pgrep -a hackrf_transfer` ; lancer dans `tmux`.
- **(en cours de correction)** `rtl_sdr -g 0` active l'AGC : ne pas forcer `--rx-gain 0`.
- Tests de performance sensibles à la charge machine (un échec isolé de `test_speed_at_least_twice_realtime` sous forte charge n'est pas un bug).

## Décisions de la nuit
Voir `docs/DECISIONS.md`.
