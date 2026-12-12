# MORNING — chaîne passive + fusion

> Dernière mise à jour : 02:58 — **toute la spec (lots L0 à L12) est fusionnée sur `main`**, plus les bonus B1 (panneau de calibration) et B4 (`pf-report`). `uv run pytest` : 339 réussis, 1 sauté (test de chargement de la bibliothèque Tektronix, qui ne tourne qu'avec `--extra rsa`). La démo simulée a été lancée et vérifiée pour de vrai. En cours : revue adversariale (agy), bonus B2 (chute d'eau), puis B3, B5, B6.

## En 30 secondes
```bash
cd /home/nathan/hackdrone/passive-fusion
uv sync --extra rsa && uv run pytest     # < 60 s, sans matériel
bash scripts/demo_sim.sh                 # puis http://localhost:8000 ; Ctrl-C arrête tout
```
La démo raconte en 130 s : RAS → drone détecté en passif vers 200 m (t ≈ 10 s) → approche → radar accroché sous 25 m (t ≈ 63–78 s, verdict « confirmé », ± 1–2 m, P0 recalé) → éloignement suivi en passif seul, plus précis qu'à l'aller → extinction (115 s) → RAS.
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
| Rapport Markdown d'un vol | `uv run pf-report runs/msgs-XXXX.jsonl` |
| Chaîne réelle en une commande | `bash scripts/run_live.sh` (référence de 30 s sans drone si `runs/reference.npz` manque ; `--new-ref` ; `PF_SOURCE=hackrf`) |

## Procédure de démo
1. `bash scripts/demo_sim.sh` sur l'écran de démo : c'est le plan B, toujours disponible.
2. Chaîne réelle : `docs/RUNBOOK.md` §4 (terminal A `uv run pf-fusion --cal runs/calibration.json`, terminal B `pf-detect --source rsa …`, **aucun drone allumé pendant les 30 s de référence**).
3. Le radar envoie sur `<IP du PC>:5005` ; la pastille « Radar » passe au vert. Vitesse de signe inversé → `pf-fusion --radar-v-sign -1`.
4. Ordre de repli : vol réel → `pf-replay` d'un vol réel → `scripts/demo_sim.sh`.

## Reste à valider avec le matériel (runbook : `docs/RUNBOOK.md`)
1. **RSA306B** (budget : 1 h). `lsusb -d 0699:` puis `uv sync --extra rsa && uv run pf-rsa-check`. Bibliothèques Tektronix 1.0.0014 déjà en place dans `/home/nathan/hackdrone/vendor/tekrsa/`, chargement vérifié cette nuit. Les appels du wrapper n'ont **jamais** tourné contre l'appareil. Tout correctif se fait **uniquement** dans `TekRsaDevice` (`src/pf/spectrum/rsa.py`). Point fragile probable : `acquire` refuse une trace si `n_valid != trace_points`. Il faut ≥ 3 balayages/s, sinon `--window 2`.
2. **Fausses alertes sur le vrai Wi-Fi** : 5 min sans drone, aucune alerte. Sinon : reprendre la référence, `--margin 8`, `--ignore 2400:2480`.
3. **Forme et bande réelles des liaisons des drones** : regarder le spectre (et la chute d'eau) au premier vol ; demander au télépilote de figer la bande.
4. **Calibration en vol** : 20 / 50 / 100 m au sol, 10 m d'altitude, `pf-calibrate add` à chaque palier. n attendu entre 1,8 et 3.
5. **Radar réel** : cadence, signe de la vitesse, `health.radar` / écart d'horloge dans le pied de page.

## Problèmes connus et écarts (détail : `NOTES.md`, `docs/DECISIONS.md`)
- **Détecteur** : l'algorithme du §7.6 tel quel donnait des dizaines de fausses alertes sur le Wi-Fi simulé en rafales. Un plancher a été ajouté (la référence « continu » ne descend pas sous la référence « rafales » moins l'écart typique) : 0 fausse alerte sur 23 graines. À revérifier sur le vrai Wi-Fi.
- **Fusion (réglée par L11)** : σ passif ×2 dans le filtre (masquage corrélé), bruit du recaleur P0 à 5 dB, rejets passifs comptés sur 6 s. Le critère « passif à un facteur 3 » est tenu sur l'ensemble des 5 graines (91 %) mais pas sur une graine défavorable (54 %, masquage ≈ 3σ). L'incertitude affichée reste honnête (vérité dans ± 3σ : 96 à 100 %).
- `scripts/demo_sim.sh` utilise `--baseline 8`, car le drone simulé s'allume à 10 s. En réel, garder 30 s **sans drone**.
- Le Doppler radar ne voit pas un drone immobile : un stationnaire reste « passif », jamais « confirmé ».

## Décisions de la nuit
`docs/DECISIONS.md` (orchestrateur) et `NOTES.md` (écarts lot par lot).
