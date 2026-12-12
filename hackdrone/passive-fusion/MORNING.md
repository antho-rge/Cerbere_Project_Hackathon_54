# MORNING — chaîne passive + fusion

> État final de la nuit (07:20). **Toute la spec (L0 à L12) et les 6 bonus (B1 à B6) sont sur `main`**, ainsi que les correctifs de **deux revues adversariales** (agy : 22 + 15 constats), la compatibilité vérifiée avec la vraie chaîne radar (**0 écart de contrat**) et une démo complète avec le vrai simulateur radar. `uv run pytest` : 599 réussis, 1 sauté (le test de chargement de la bibliothèque Tektronix, qui ne tourne qu'avec `--extra rsa`) (~30 s, sans matériel). Rien n'a encore tourné contre le vrai RSA306B ni le vrai radar.

## En 30 secondes
```bash
cd /home/nathan/hackdrone/passive-fusion
uv sync --extra rsa && uv run pytest     # ~30 s, sans matériel
bash scripts/demo_sim.sh                 # puis http://localhost:8000 ; Ctrl-C arrête tout
```
**Démo simulée** (`demo_sim.sh`, 130 s) : RAS → drone détecté en passif vers 200 m (t ≈ 10 s) → approche → radar accroché sous 25 m (t ≈ 63–78 s, verdict « confirmé », ± 1–2 m, P0 recalé) → éloignement suivi en passif seul, plus précis qu'à l'aller → extinction (115 s) → RAS. Alerte sonore et plein écran au passage à « confirmé » (bouton pour la couper).

**Démo complète avec le vrai simulateur radar** (`bash scripts/demo_full.sh`, dépôt radar à côté ou `PF_RADAR_DIR`) : `pf-fusion` + `pf-detect --source sim` (scénario `radar_flyby`, calé sur l'instant 0 de `radar fake`) + `radar fake --scenario flyby --loop` de l'équipe radar. Mesuré cette nuit : « confirmé » dès 3,6 s, distance fusionnée à 9 % du radar en médiane, stationnaire à 6 m tenu, 0 erreur de contrat. Test automatique : `tests/test_integration_radar.py` (sauté si le dépôt radar manque).

Les démos simulées utilisent une calibration temporaire : elles ne touchent jamais `runs/calibration.json` du vol réel. Ports occupés : `PF_PORT=5205 PF_TELEMETRY_PORT=5206 PF_HTTP_PORT=8205 bash scripts/demo_sim.sh`. En boucle : `--loop`. En volets tmux : `bash scripts/demo_tmux.sh` (arrêt : `tmux kill-session -t pf-demo`).

## Ce qui marche (testé sur simulateurs et mocks)
| Brique | Commande |
|---|---|
| Fusion + tableau de bord (Kalman distance/vitesse, recalage P0 par le radar, verdicts RAS / passif / radar seul / confirmé, journal `runs/msgs-*.jsonl`) | `uv run pf-fusion` → http://localhost:8000 |
| Détection passive : RSA306B, repli HackRF, simulateur, rejeu | `uv run pf-detect --source rsa\|hackrf\|sim\|replay …` |
| Diagnostic du RSA306B | `uv run pf-rsa-check` (sans matériel : `--fake`) |
| Chaîne réelle en une commande | `bash scripts/run_live.sh` (installe l'extra `rsa` si besoin ; référence de 30 s **sans drone** si `runs/reference-rsa.npz` manque ; `--new-ref` pour la reprendre ; `PF_SOURCE=hackrf` pour le repli, avec sa propre référence) |
| Calibration en vol (CLI ou panneau « Calibration » de la page) | `uv run pf-calibrate add --ground 20 --alt 10 --seconds 15` ; `show` ; `reset --band 5g8` |
| Messages simulés pour tester l'autre chaîne | `uv run pf-sim --only radar --scenario demo` (ou `--only rsa`) |
| Rejeu d'un vol enregistré (démo de secours) | `uv run pf-replay runs/msgs-XXXX.jsonl` |
| Rapport Markdown d'un vol | `uv run pf-report runs/msgs-XXXX.jsonl` |
| Verrouillage de bande RSA (balaie seulement les segments du drone, 1 balayage complet sur 5 ; ~2× plus de mesures/s) | actif par défaut ; `pf-detect --no-band-lock` pour le couper |
| Plusieurs émetteurs (liste « Autres émetteurs » sous le spectre ; le plus fort part dans le contrat) | automatique |
| Chute d'eau (spectrogramme) sous le spectre | automatique |

## Procédure de démo
1. `bash scripts/demo_sim.sh` sur l'écran de démo : c'est le plan B, toujours disponible.
2. Chaîne réelle (`docs/RUNBOOK.md` §4) : `bash scripts/run_live.sh`, ou à la main terminal A `uv run pf-fusion --cal runs/calibration.json`, terminal B `uv run pf-detect --source rsa …`. **Aucun drone ni radiocommande allumé pendant les 30 s de référence.**
3. Le radar envoie sur `<IP du PC>:5005` ; le voyant RADAR passe au vert. Vitesse de signe inversé → `pf-fusion --radar-v-sign -1` (pas nécessaire avec leur simulateur). Si le vrai radar porte moins de 25 m : `pf-fusion --radar-max-range <portée mesurée>` ; en cas de doute sur la contrainte « drone immobile près du radar », `--radar-max-range 0` la coupe.
4. Ordre de repli : vol réel → `pf-replay` d'un vol réel → `scripts/demo_sim.sh` (ou `demo_full.sh`).

## Reste à valider avec le matériel (runbook : `docs/RUNBOOK.md`)
1. **RSA306B** (budget : 1 h). `lsusb -d 0699:` puis `uv sync --extra rsa && uv run pf-rsa-check`. Bibliothèques Tektronix 1.0.0014 en place dans `/home/nathan/hackdrone/vendor/tekrsa/`, chargement vérifié cette nuit. Les appels du wrapper n'ont **jamais** tourné contre l'appareil : tout correctif se fait **uniquement** dans `TekRsaDevice` (`src/pf/spectrum/rsa.py`). Il faut ≥ 3 balayages/s pour la fenêtre de 1 s, sinon `--window 2` ou `--bands 5725:5885`. Si le RSA est lent, `pf-detect` élargit seul sa fenêtre à 3 balayages (message « fenêtre élargie ») et prévient si aucune évaluation n'a lieu ; une bibliothèque ou un module `rsa_api` manquant donne tout de suite un message clair (code 2) au lieu de 5 tentatives.
2. **Fausses alertes sur le vrai Wi-Fi** : 5 min sans drone, aucune alerte. Sinon : reprendre la référence (`run_live.sh --new-ref`), `--margin 8`, `--ignore 2400:2480`.
3. **Forme et bande réelles des liaisons des drones** : regarder le spectre et la chute d'eau au premier vol ; demander au télépilote de figer la bande. Après un changement de `--bands`, reprendre la référence.
4. **Calibration en vol** : 20 / 50 / 100 m au sol, 10 m d'altitude, `pf-calibrate add` à chaque palier. n attendu entre 1,8 et 3.
5. **Radar réel** : cadence, signe de la vitesse, portée (→ `--radar-max-range`), `health.radar` et écart d'horloge dans le panneau DIAG (touche D).

## Problèmes connus et écarts (détail : `NOTES.md`, `docs/DECISIONS.md`)
- Si on relance `pf-detect --ref` avec d'autres `--bands` que la référence, les bandes non couvertes sont marquées « NON SURVEILLÉ » (plus de faux drone), mais mieux vaut reprendre la référence.
- Pendant le verrouillage de bande, un émetteur hors de la bande verrouillée doit dépasser la référence de 8 dB (au lieu de 5) pour être listé : c'est le prix pour 0 fausse alerte Wi-Fi.
- En 2,4 GHz seule avec un Wi-Fi qui monte fortement après la référence, 2 graines sur 20 donnent encore des fausses alertes en simulation : préférer 5,8 GHz, ou `--ignore 2400:2480`.
- Un test multi-processus a échoué une fois sur `main` à 07:17 puis la suite est passée 4 fois de suite : probablement un minutage sensible à la charge machine. Si `uv run pytest` montre un échec isolé dans `test_smoke_processes.py` / `test_cli_*`, relancer.
- **Détecteur** : l'algorithme du §7.6 tel quel donnait des dizaines de fausses alertes sur le Wi-Fi simulé en rafales. Un plancher a été ajouté : 0 fausse alerte en simulation, à revérifier sur le vrai Wi-Fi.
- **Fusion** : σ passif ×2 dans le filtre (masquage corrélé), bruit du recaleur P0 à 5 dB. Le critère « passif à un facteur 3 avant recalage » est tenu sur l'ensemble des 5 graines (91 %) mais pas sur une graine défavorable (54 %). L'incertitude affichée reste honnête (vérité dans ± 3σ : 96 à 100 %).
- Une détection radar isolée (non confirmée) ne crée ni ne déplace une piste : il faut 2 détections en 1 s.
- Le Doppler radar ne voit pas un drone immobile : un stationnaire reste « passif », jamais « confirmé ». Si le drone s'arrête juste après avoir été vu par le radar, dans sa portée, la fusion contraint |v| ≤ 2 m/s et tient la distance ; la contrainte se relâche en sortie de portée, après 10 s ou si le passif la contredit.
- Canal annexe (spectre) : `pf-detect`/`pf-sim` l'envoient à `127.0.0.1` par défaut (`--telemetry-host` sinon).
- `scripts/demo_sim.sh` utilise `--baseline 8`, car le drone simulé s'allume à 10 s. En réel, garder 30 s **sans drone**.
- Écarts mineurs côté radar, sans effet chez nous : `range_m`, `range_sigma_m`, `doppler_hz` arrondis à 2 décimales (le contrat en écriture en demande 1) ; `radar fake` sort en code −15 sur SIGTERM. Rien d'obligatoire à changer.
- Une ancienne `runs/reference.npz` (nom d'avant cette nuit) est ignorée par `run_live.sh` : il affiche la commande `mv` pour la reprendre.

## Décisions de la nuit
`docs/DECISIONS.md` (orchestrateur) et `NOTES.md` (écarts lot par lot). Revues : `.claude/orchestra/review-mvp.md`, `.claude/orchestra/review-final.md`.
