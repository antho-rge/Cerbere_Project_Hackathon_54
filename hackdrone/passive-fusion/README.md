# passive-fusion

Y a-t-il un drone, et à quelle distance ? Détection passive (Tektronix RSA306B, 2,4 / 5,8 GHz) fusionnée avec la distance d'un radar Doppler (autre chaîne, Raspberry Pi), affichée sur un tableau de bord web local en français.

Spécification : `docs/SPEC.md`. Mode d'emploi du jour J : `docs/RUNBOOK.md`. Écarts à la spec et état : `NOTES.md`.

## Installation (3 commandes)

```bash
cd /home/nathan/hackdrone/passive-fusion
uv sync --extra rsa        # Python 3.12, dépendances, wrapper RSA (l'API Tektronix elle-même : docs/INSTALL.md)
uv run pytest              # suite complète, < 60 s, sans matériel
```

## Démo simulée

```bash
bash scripts/demo_sim.sh             # puis ouvrir http://localhost:8000 ; Ctrl-C arrête tout
bash scripts/demo_sim.sh --loop      # en boucle
bash scripts/demo_tmux.sh            # la même chose dans des volets tmux (arrêt : tmux kill-session -t pf-demo)
```

L'histoire (130 s) : RAS → drone détecté en passif vers 200 m → approche → le radar l'accroche sous 25 m (verdict « confirmé », distance au mètre, recalage de la puissance d'émission P0) → éloignement suivi en passif seul, plus précis qu'à l'aller → extinction, retour à RAS. Ports changeables : `PF_PORT`, `PF_TELEMETRY_PORT`, `PF_HTTP_PORT`.

## Démo complète avec le vrai simulateur radar

```bash
bash scripts/demo_full.sh            # pf-fusion + pf-detect --source sim + « radar fake » du dépôt radar
```

Le vrai simulateur de la chaîne radar (`radar fake --scenario flyby --loop`, lancé depuis `PF_RADAR_DIR`, défaut `../radar`, avec `uv run --no-sync` : le dépôt radar n'est jamais modifié) et le passif simulé sur **le même drone** : scénario `radar_flyby` (45 m → 6 m à 5 m/s, 3 s immobile à 6 m, retour à 45 m ; 18,6 s, en boucle), calé sur l'instant 0 du radar. La référence du détecteur est apprise sans drone avant le lancement. Quand le radar voit (~8 s par tour), le verdict passe à « confirmé », la distance fusionnée suit le radar (écart médian 9 %, plus proche de la vérité que le radar seul) et P0 se recale. Pendant le stationnaire à 6 m, où le radar Doppler est aveugle, la piste tient. Mêmes ports que `demo_sim.sh` ; code 2 si le dépôt radar ou son `.venv` manque. Chiffres et détails : `docs/RUNBOOK.md` §1.

Chaîne réelle : `bash scripts/run_live.sh` (voir `docs/RUNBOOK.md`). Rejeu d'un vol enregistré : `uv run pf-replay runs/msgs-XXXX.jsonl`.

## Architecture

- `pf-detect` : récepteur (`--source rsa | hackrf | sim | replay`) → détecteur (nouvel émetteur large absent du spectre de référence) → modèle puissance → distance → message `{"src":"rsa",…}` toutes les 0,5 s sur UDP 5005, spectre sur UDP 5006.
- Radar (autre équipe) ou `pf-sim --only radar` : messages `{"src":"radar",…}` sur UDP 5005 (contrat gelé : `src/pf/contract.py`).
- `pf-fusion` : Kalman 2 états (distance, vitesse radiale) sur l'heure d'arrivée, recaleur P0 quand le radar voit la cible, verdict `none / passive / radar_only / confirmed`, journal `runs/msgs-*.jsonl`.
- Tableau de bord : `http://localhost:8000` (React, compilé dans `src/pf/ui/static/`, aucune ressource externe ; sources et `npm run build` dans `web/`, voir `web/README.md`), API `/api/state`, WebSocket ; une ligne d'état par seconde sur la console en secours.
- Outils : `pf-calibrate` (points de calibration en vol), `pf-rsa-check` (diagnostic du RSA), `pf-replay` (rejeu d'un journal), `pf-sim` (messages simulés).

## Limites connues

- **« Drone » = nouvel émetteur large absent de la référence.** Un nouveau point d'accès Wi-Fi, un téléphone en partage de connexion ou tout émetteur large allumé après la référence déclenche comme un drone. Parades : référence prise sur place, `--margin`, `--ignore 2400:2480`.
- **« Vidéo DJI » = une forme, pas un décodage.** Le détecteur reconnaît le plateau OFDM plat d'une liaison vidéo DJI (canaux 10/20/40/60 MHz, émission continue) et l'annonce en priorité, à sa vraie largeur. Un émetteur OFDM de 20 ou 40 MHz qui émet presque sans arrêt (Wi-Fi saturé, autre vidéo numérique) a la même forme et reçoit la même étiquette ; un Wi-Fi ordinaire (par salves) ne la reçoit jamais. Une vidéo faible (< 12 dB au-dessus de la référence), coupée par un bord de bande ou en train de démarrer reste un émetteur ordinaire. Désactivable : `DetectorConfig(dji_video=False)`.
- **Le radar Doppler est aveugle à une cible immobile** (sous ~2 m/s) : un drone en stationnaire n'est vu qu'en passif (verdict « passif », jamais « confirmé »).
- **P0 (puissance d'émission du drone) est inconnue avant calibration** : la distance passive est grossière (facteur ~2, incertitude affichée large) tant qu'on n'a ni calibré en vol (`pf-calibrate`) ni eu de recalage par le radar.
- Une seule cible suivie (la plus forte). Spectre de référence statique (un drone allumé pendant la référence devient invisible).
- Rien n'a encore tourné contre un vrai RSA306B : les appels de l'API Tektronix sont isolés dans `TekRsaDevice` (`src/pf/spectrum/rsa.py`) ; diagnostic par `uv run pf-rsa-check`.
