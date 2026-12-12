# MORNING — chaîne passive + fusion

> Dernière mise à jour : 04:25 — **toute la spec (L0 à L12) et les 6 bonus (B1–B6) sont fusionnés sur `main`**, ainsi que les correctifs des 22 constats de la revue adversariale agy (R1–R4), la compatibilité avec la vraie chaîne radar (H1, I1 : **0 écart de contrat**) et le correctif « drone en stationnaire près du radar » (F1). `uv run pytest` : 536 réussis, 1 sauté. En cours : accélération de la suite de tests, démo complète cohérente en distance avec le vrai simulateur radar ; puis revue finale.

## En 30 secondes
```bash
cd /home/nathan/hackdrone/passive-fusion
uv sync --extra rsa && uv run pytest     # < 60 s, sans matériel
bash scripts/demo_sim.sh                 # puis http://localhost:8000 ; Ctrl-C arrête tout
```
La démo raconte en 130 s : RAS → drone détecté en passif vers 200 m (t ≈ 10 s) → approche → radar accroché sous 25 m (t ≈ 63–78 s, verdict « confirmé », ± 1–2 m, P0 recalé) → éloignement suivi en passif seul, plus précis qu'à l'aller → extinction (115 s) → RAS.
**Démo complète avec le vrai simulateur radar** (dépôt `../radar`, ou `PF_RADAR_DIR`) : `bash scripts/demo_full.sh` — `pf-fusion` + `pf-detect --source sim` + `radar fake --scenario flyby --loop` de l'équipe radar. Un seul drone vu par les deux chaînes : le scénario passif `radar_flyby` est calé sur l'instant 0 de `radar fake flyby` et la référence est apprise sans drone. Mesuré cette nuit (60 s) : « confirmé » dès 3,6 s, distance fusionnée à 9 % du radar en médiane (1,7 % de la vérité simulée), stationnaire à 6 m tenu, 0 erreur de contrat, P0 à −6,3 dB à 60 s (proche de −4 dB après 1–2 min : ombrage lent du simulateur passif), arrêt propre. Test automatique : `tests/test_integration_radar.py` (sauté si le dépôt radar manque).
Ports occupés : `PF_PORT=5205 PF_TELEMETRY_PORT=5206 PF_HTTP_PORT=8205 bash scripts/demo_sim.sh`. En boucle : `--loop`. En volets tmux : `bash scripts/demo_tmux.sh` (arrêt : `tmux kill-session -t pf-demo`).

## Ce qui marche (testé sur simulateurs et mocks)
| Brique | Commande |
|---|---|
| Fusion + tableau de bord (Kalman distance/vitesse, recalage P0 par le radar, verdicts RAS / passif / radar seul / confirmé, journal `runs/msgs-*.jsonl`) | `uv run pf-fusion` → http://localhost:8000 |
| Détection passive : RSA306B, repli HackRF, simulateur, rejeu | `uv run pf-detect --source rsa\|hackrf\|sim\|replay …` |
| Diagnostic du RSA306B | `uv run pf-rsa-check` (sans matériel : `--fake`) |
| Calibration en vol (CLI ou panneau « Calibration » de la page) | `uv run pf-calibrate add --ground 20 --alt 10 --seconds 15` ; `show` ; `reset --band 5g8` |
| Messages simulés pour tester l'autre chaîne | `uv run pf-sim --only radar --scenario demo` (ou `--only rsa`) |
| Rejeu d'un vol enregistré (démo de secours) | `uv run pf-replay runs/msgs-XXXX.jsonl` |
| Verrouillage de bande RSA (balaie seulement les segments du drone, 1 balayage complet sur 5 ; ~2× plus de mesures/s) | actif par défaut ; `pf-detect --no-band-lock` pour le couper |
| Plusieurs émetteurs (liste « Autres émetteurs » sous le spectre ; le plus fort part dans le contrat) | automatique |
| Rapport Markdown d'un vol | `uv run pf-report runs/msgs-XXXX.jsonl` |
| Chaîne réelle en une commande | `bash scripts/run_live.sh` (référence de 30 s sans drone si `runs/reference.npz` manque ; `--new-ref` ; `PF_SOURCE=hackrf`) |

## Procédure de démo
1. `bash scripts/demo_sim.sh` sur l'écran de démo : c'est le plan B, toujours disponible.
2. Chaîne réelle : `docs/RUNBOOK.md` §4 (terminal A `uv run pf-fusion --cal runs/calibration.json`, terminal B `pf-detect --source rsa …`, **aucun drone allumé pendant les 30 s de référence**).
3. Le radar envoie sur `<IP du PC>:5005` ; la pastille « Radar » passe au vert. Vitesse de signe inversé → `pf-fusion --radar-v-sign -1`.
4. Ordre de repli : vol réel → `pf-replay` d'un vol réel → `scripts/demo_sim.sh`.

## Reste à valider avec le matériel (runbook : `docs/RUNBOOK.md`)
1. **RSA306B** (budget : 1 h). `lsusb -d 0699:` puis `uv sync --extra rsa && uv run pf-rsa-check`. Bibliothèques Tektronix 1.0.0014 déjà en place dans `/home/nathan/hackdrone/vendor/tekrsa/`, chargement vérifié cette nuit. Les appels du wrapper n'ont **jamais** tourné contre l'appareil. Tout correctif se fait **uniquement** dans `TekRsaDevice` (`src/pf/spectrum/rsa.py`). `traceLength` effectif relu après configuration ; bits « référence déverrouillée » / « données perdues » signalés par un avertissement. Il faut ≥ 3 balayages/s, sinon `--window 2`.
2. **Fausses alertes sur le vrai Wi-Fi** : 5 min sans drone, aucune alerte. Sinon : reprendre la référence, `--margin 8`, `--ignore 2400:2480`.
3. **Forme et bande réelles des liaisons des drones** : regarder le spectre (et la chute d'eau) au premier vol ; demander au télépilote de figer la bande.
4. **Calibration en vol** : 20 / 50 / 100 m au sol, 10 m d'altitude, `pf-calibrate add` à chaque palier. n attendu entre 1,8 et 3.
5. **Radar réel** : cadence, signe de la vitesse, `health.radar` / écart d'horloge dans le pied de page.

## État au moment de la coupure (limite d'usage, ~04:50)
- Revue agy finale (15 constats, `.claude/orchestra/review-final.md`) en cours de correction. Fusionné : `run_live.sh`/`demo_tmux.sh live` installent `--extra rsa` si `rsa_api` manque (#4.1), tests plus robustes sous charge (#12), validation de `pf-calibrate add` (#15).
- **Pas encore fusionné** : G1 (fusion : contrainte F1 relâchée hors portée + options `--radar-max-range`/`--radar-min-speed`, détection radar isolée ignorée, `--use-msg-time`) et G2 (détecteur : faux drone si `--ref` couvre plus de bandes que `--bands`, erreur RSA fatale sans 5 tentatives, alerte cadence lente…). Leurs branches `worktree-pf-g1-fusion` / `worktree-pf-g2-detect` contiennent le travail commité.
- **En attendant, précautions terrain** : faire `uv sync --extra rsa` avant tout ; après un changement de `--bands`, reprendre la référence (`--new-ref` / `--save-ref`) ; si la distance fusionnée reste collée vers 15 m alors que le passif dit loin, `POST /api/track/reset` (bouton) ; ne pas lancer les démos simulées avec un `runs/calibration.json` de vol réel présent (le renommer avant).

## Problèmes connus et écarts (détail : `NOTES.md`, `docs/DECISIONS.md`)
- **Détecteur** : l'algorithme du §7.6 tel quel donnait des dizaines de fausses alertes sur le Wi-Fi simulé en rafales. Un plancher a été ajouté (la référence « continu » ne descend pas sous la référence « rafales » moins l'écart typique) : 0 fausse alerte sur 23 graines. À revérifier sur le vrai Wi-Fi.
- **Fusion (réglée par L11)** : σ passif ×2 dans le filtre (masquage corrélé), bruit du recaleur P0 à 5 dB, rejets passifs comptés sur 6 s. Le critère « passif à un facteur 3 » est tenu sur l'ensemble des 5 graines (91 %) mais pas sur une graine défavorable (54 %, masquage ≈ 3σ). L'incertitude affichée reste honnête (vérité dans ± 3σ : 96 à 100 %).
- Canal annexe (spectre) : `pf-detect`/`pf-sim` l'envoient à `127.0.0.1` par défaut (`--telemetry-host` sinon) : `pf-fusion` ne l'écoute qu'en local.
- Une détection radar isolée (non confirmée) ne crée plus de piste : il faut `radar_confirm` = 2 détections en 1 s.
- `scripts/demo_sim.sh` utilise `--baseline 8`, car le drone simulé s'allume à 10 s. En réel, garder 30 s **sans drone**.
- Le Doppler radar ne voit pas un drone immobile : un stationnaire reste « passif », jamais « confirmé ». Si le drone s'arrête **dans la portée du radar** (< 25 m), la fusion en déduit |v| ≤ 2 m/s et tient la distance (correctif F1) au lieu d'extrapoler l'ancienne vitesse.
- Écarts mineurs côté radar, sans effet chez nous (lecture tolérante) : `range_m`, `range_sigma_m`, `doppler_hz` arrondis à 2 décimales (le contrat en écriture en demande 1) ; `radar fake` sort en code −15 sur SIGTERM. Rien d'obligatoire à changer.
- Suite de tests : ~40–65 s selon la charge de la machine (limite de la spec : 60 s) ; accélération en cours.

## Décisions de la nuit
`docs/DECISIONS.md` (orchestrateur) et `NOTES.md` (écarts lot par lot).
