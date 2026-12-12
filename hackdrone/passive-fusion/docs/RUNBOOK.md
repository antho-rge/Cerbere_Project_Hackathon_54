# RUNBOOK — chaîne passive + fusion, jour de la démo

> Copie du §10 de `docs/SPEC.md`, corrigée d'après ce qui est réellement implémenté (options vérifiées avec `--help`).
> Toutes les commandes se lancent depuis `/home/nathan/hackdrone/passive-fusion`. Ports par défaut : UDP 5005 (contrat), UDP 5006 (annexe locale), HTTP 8000.

## 1. Au réveil (5 min, sans matériel)

```bash
cd /home/nathan/hackdrone/passive-fusion
head -12 NOTES.md                 # ce qui marche, ce qui manque
uv sync --extra rsa && uv run pytest
bash scripts/demo_sim.sh          # puis ouvrir http://localhost:8000 ; Ctrl-C arrête tout
```

`scripts/demo_sim.sh` lance `pf-fusion`, `pf-detect --source sim --scenario demo --baseline 8` et `pf-sim --only radar --scenario demo` avec la même origine de temps (`--t0` = maintenant + 3 s). L'histoire dure 130 s : référence (8 s), RAS, drone détecté vers 200 m (t ≈ 10 s), approche, radar accroché sous 25 m (t ≈ 63–78 s, verdict « confirmé », distance ± 1–2 m, recalage de P0), éloignement en passif seul, extinction à 115 s, retour à RAS.

- `bash scripts/demo_sim.sh --loop` : rejoue le scénario en boucle (stand, démo sans surveillance).
- `--scenario approach|hover|far|none` : autres histoires.
- Ports occupés ? `PF_PORT=5205 PF_TELEMETRY_PORT=5206 PF_HTTP_PORT=8205 bash scripts/demo_sim.sh`.
- Variante en volets tmux : `bash scripts/demo_tmux.sh` (arrêt : `tmux kill-session -t pf-demo`).
- Calibration isolée : les démos simulées (`demo_sim.sh`, `demo_full.sh`, `demo_tmux.sh sim`) utilisent un fichier de calibration temporaire (dans `$TMPDIR`, supprimé à l'arrêt sauf pour tmux), **jamais** `runs/calibration.json` : la calibration du vol réel ne fausse pas le plan B, et un point pris pendant la démo simulée ne touche pas la calibration réelle.

### Démo complète avec le vrai simulateur radar

```bash
bash scripts/demo_full.sh                                   # Ctrl-C arrête tout
PF_RADAR_DIR=/chemin/vers/radar bash scripts/demo_full.sh   # si le dépôt radar n'est pas à côté
```

Un seul drone pour les deux chaînes. Dans l'ordre :
1. référence du détecteur apprise **sans drone**, hors ligne en moins d'une seconde, sur le scénario `none` (`pf-detect --no-realtime --baseline 10 --save-ref`, appelé en processus : rien n'est envoyé sur les ports de démo ; dossier temporaire supprimé à l'arrêt, qui contient aussi la calibration isolée) ;
2. `pf-fusion` ;
3. depuis le dépôt radar, `uv run --no-sync radar fake --scenario flyby --loop --stdout --host 127.0.0.1 --port $PF_PORT` (jamais `uv sync` ni rien qui émet de la RF côté radar) ; la copie stdout ne sert qu'à lire le `t` du premier message, qui est l'instant 0 du scénario radar ;
4. `pf-detect --source sim --scenario radar_flyby --loop --t0 <ce t> --ref <référence>` : même trajectoire, même origine de temps, même bouclage (`t mod 18,6 s`).

Code 2 et message clair si le dépôt radar ou son `.venv` manque ; arrêt comme `demo_sim.sh` (TERM, 5 s, `kill -9`) ; si l'un des processus meurt, tout s'arrête avec son code. `--scenario` / `--radar-scenario` changent les histoires (la cohérence en distance n'est garantie qu'avec la paire par défaut).

Trajectoire (`radar fake flyby`, recopiée dans le scénario `radar_flyby` de `src/pf/scenario.py`) : 45 m → 6 m à 5 m/s (7,8 s), 3 s immobile à 6 m, 6 m → 45 m (7,8 s), 18,6 s par tour. Ce qu'on voit à chaque tour : « passif seul » au loin (45–26 m) → « DRONE CONFIRMÉ » quand `radar fake` détecte (< 26 m en mouvement, ~8 s par tour), distance fusionnée sur la distance radar, recalage P0 → stationnaire à 6 m : le radar Doppler est aveugle (verdict « passif »), la piste tient à 6 m (correctif F1) → éloignement confirmé → « passif seul » au loin.

Mesuré cette nuit (ports 5188/5189/8188, 60 s, `/api/state` toutes les 0,25 s, 233 relevés) :
- verdict : « passif » 117, « confirmé » 113, « rien » 3 (démarrage) ; premier « confirmé » à 3,6 s ;
- écart entre distance fusionnée et distance radar quand les deux voient : médiane 9 %, p90 30 %. Le radar lui-même est bruité (σ jusqu'à ~5 m vers 26 m) : la distance fusionnée est plus proche de la vérité que le radar (médiane 1,7 %, p90 7,5 %) ;
- stationnaire à 6 m (radar aveugle) : la piste reste entre 5,5 et 6,6 m, statut `tracking` ;
- recalage P0 : −4,3 dB après 2 mises à jour, puis entre −5,5 et −6,5 dB (−6,3 dB à 60 s, 25 mises à jour), pour −4 dB vrai. C'est l'ombrage lent du simulateur passif (σ 3 dB, τ 3 s) : rejoué hors ligne avec la même graine, la valeur revient à −4,9 dB à 110 s ; selon la graine du simulateur passif on obtient −4,9, −4,2 ou −2,5 dB après 112 s (moyenne −3,9 dB), quelle que soit la graine radar. Il faut donc 1 à 2 minutes pour s'approcher de −4 ± 1 dB ;
- 0 erreur de contrat (`health.radar.errors` = 0), voyant RADAR vert en continu (7,8 msg/s, décalage d'horloge < 1 ms), arrêt SIGTERM propre sans processus restant.

Test automatique : `tests/test_integration_radar.py` (même montage, ~7 s, sauté sans dépôt radar).

Montrer `--only radar` / `--only rsa` à l'équipe radar pour qu'elle teste sa chaîne contre l'affichage :

```bash
uv run pf-fusion                                   # terminal A
uv run pf-sim --only rsa --scenario demo           # terminal B : la chaîne passive simulée, le radar réel en face
```

## 2. Brancher le RSA306B (budget : 1 h, pas plus)

1. Port **USB 3.0** du PC (obligatoire), câble d'origine. Attendre le voyant vert.
2. `lsusb -d 0699:` doit afficher une ligne Tektronix.
3. `uv run pf-rsa-check` doit finir par un résumé (balayages/s, plancher de bruit par bande, saturation non). Options : `--lib-dir DIR` (défaut : `$PF_RSA_LIB_DIR`, sinon `/home/nathan/hackdrone/vendor/tekrsa`), `--sweeps 20`, `--ref-level -30`. `uv run pf-rsa-check --fake` vérifie l'outil sans matériel.

| Symptôme | Action |
|---|---|
| `lsusb` ne voit rien | Autre port USB 3 (bleu), autre câble, rebrancher. Pas de hub. |
| `RsaError: libRSA_API.so introuvable` | Refaire l'étape 1 de `docs/INSTALL.md` ; vérifier `ls /home/nathan/hackdrone/vendor/tekrsa/` ; ou `--rsa-lib-dir DIR` / `PF_RSA_LIB_DIR=DIR` |
| Erreur au chargement de la bibliothèque | `ldd /home/nathan/hackdrone/vendor/tekrsa/libRSA_API.so \| grep "not found"` et installer ce qui manque |
| « Unable to open Cypress configuration file » | `/etc/cyusb.conf` manque (étape 1 de l'installation) |
| Appareil vu par `lsusb` mais connexion refusée | Règle udev : `ls -l /etc/udev/rules.d/Tektronix.rules`, puis `sudo udevadm control --reload-rules && sudo udevadm trigger`, rebrancher |
| Erreur dans un appel du wrapper (nom d'argument, valeur de retour) | Corriger **uniquement** `TekRsaDevice` dans `src/pf/spectrum/rsa.py` ; le reste est testé sur mock |
| Blocage complet, la bibliothèque ignore Ctrl-C | `pkill -9 -f pf-detect`, rebrancher l'appareil |
| Moins de 3 balayages par seconde | Passer `--window 2` à `pf-detect` ; réduire les bandes (défaut 2400:2500,5645:6200, soit 17 segments de 40 MHz), par ex. `--bands 2400:2480,5725:5885` (6 segments) |
| Saturation (`overrange`) | Monter `--ref-level` à −20 puis −10 ; éloigner l'antenne du PC et des téléphones |

`pf-detect --source rsa` retente seul la connexion (5 fois, toutes les 2 s) si l'appareil décroche, puis s'arrête avec le code 2.

Au bout d'une heure sans succès, décision d'équipe entre deux replis :
- reprendre le HackRF pour l'écoute passive (`pf-detect --source hackrf`, ou `PF_SOURCE=hackrf bash scripts/run_live.sh`), et le radar n'a plus d'émetteur ;
- garder le radar réel et faire tourner la chaîne passive en simulation (`uv run pf-detect --source sim --scenario demo --baseline 8`). Le panneau DIAG du tableau de bord (touche D) affiche alors « Récepteur : simulateur » : le dire au jury.

## 3. Antenne et placement

- L'entrée du RSA306B est en **type N** : il faut un adaptateur N mâle → SMA femelle, et une antenne 2,4 / 5,8 GHz. Les antennes ALFA du comptoir sont probablement en RP-SMA : prévoir l'adaptateur RP-SMA → SMA.
- Poser l'antenne du RSA à moins de 2 m des antennes radar, dégagée, à plus de 2 m du PC et des téléphones (leur Wi-Fi émet dans les bandes écoutées).
- Liaison Pi → PC : de préférence par câble Ethernet. Si c'est du Wi-Fi, préférer un canal 5 GHz bas (36 à 64), hors de 5725–5885 MHz.

## 4. Lancer la chaîne réelle

En une commande (fusion + écoute, Ctrl-C arrête les deux) :

```bash
bash scripts/run_live.sh              # 1re fois : référence de 30 s, AUCUN drone ni radiocommande allumé
bash scripts/run_live.sh              # ensuite : réutilise runs/reference-rsa.npz
bash scripts/run_live.sh --new-ref    # refaire la référence (--new-ref accepté à n'importe quelle position)
# Sans relancer : bouton « ↻ RÉF. » du spectre (deux clics : « CONFIRMER ? » dans les 5 s, drone éteint) ou
# curl -X POST localhost:8000/api/detect/relearn ; la nouvelle référence écrase runs/reference-<source>.npz.
bash scripts/run_live.sh --margin 8 --ignore 2400:2480   # options en plus, passées à pf-detect
bash scripts/demo_tmux.sh live        # même chose dans des volets tmux
```

- Une référence **par source** : `runs/reference-rsa.npz`, `runs/reference-hackrf.npz` (`PF_SOURCE=hackrf`). Les dBm du RSA et les dBFS du HackRF ne se comparent pas : le repli HackRF apprend sa propre référence. Une ancienne `runs/reference.npz` est ignorée (le script indique la commande `mv` pour la reprendre).
- Enregistrements horodatés à la seconde : `runs/spectra-AAAAMMJJ-HHMMSS.npz` (deux lancements dans la même minute ne s'écrasent plus).
- Si `.venv` existe mais que `rsa_api` n'y est pas (après un simple `uv sync`), le script lance `uv sync --extra rsa` (réseau nécessaire) ; sinon il s'arrête avec un message clair.

À la main, en deux terminaux :

```bash
# Terminal A — fusion et affichage (à lancer en premier)
uv run pf-fusion --cal runs/calibration.json
# Terminal B — écoute passive. AUCUN drone ni radiocommande allumé pendant les 30 s de référence.
uv run pf-detect --source rsa --baseline 30 --save-ref runs/reference-rsa.npz --record runs/spectra-$(date +%Y%m%d-%H%M%S).npz
# Relances suivantes, sans refaire la référence :
uv run pf-detect --source rsa --ref runs/reference-rsa.npz --record runs/spectra-$(date +%Y%m%d-%H%M%S).npz
```

`pf-detect` (et `pf-sim`) envoient le contrat vers `--host` (défaut `127.0.0.1`), mais le canal annexe (spectre, vérité, port 5006) part toujours vers `127.0.0.1`, la seule adresse où `pf-fusion` l'écoute : `--host <IP_DU_PC>` ne fait donc pas perdre le spectre. `--telemetry-host` ne sert que si on écoute l'annexe ailleurs.

Arrêt : Ctrl-C ou `kill` (SIGTERM/SIGHUP) ferment proprement le récepteur et écrivent l'enregistrement `--record`. Les scripts envoient SIGTERM, attendent au plus 5 s, puis `kill -9` les processus restés bloqués, et rendent le code d'erreur du processus qui a échoué (0 après Ctrl-C).

Laisser tourner 5 minutes sans drone : il ne doit y avoir aucune alerte. Sinon, dans l'ordre : reprendre la référence, monter `--margin` de 5 à 8, exclure le 2,4 GHz (`--ignore 2400:2480`).

Régler les seuils à froid sur un enregistrement de spectres :

```bash
uv run pf-detect --source replay --replay-file runs/spectra-AAAAMMJJ-HHMMSS.npz --ref runs/reference-rsa.npz --margin 8 --no-realtime
```

## 5. Premier vol : regarder avant de calibrer

Demander au télépilote : quel drone, quelle bande (2,4 ou 5,8 GHz), et s'il peut **figer la bande** (beaucoup de drones changent de bande tout seuls). Regarder le spectre à l'écran : bande détectée, largeur, type « continu » ou « rafales ». Si le drone émet hors des bandes écoutées, relancer avec `--bands` (en MHz ; défaut `2400:2500,5645:6200`, jusqu'à 6,2 GHz avec le RSA, 6 GHz avec le HackRF).

## 6. Calibration en vol (10 min de créneau)

Drone en stationnaire à 10 m de haut, à 20 m, 50 m puis 100 m au sol de l'antenne (distances mesurées au décamètre ou au GPS du téléphone). À chaque palier, `pf-fusion` tournant :

```bash
uv run pf-calibrate add --ground 20 --alt 10 --seconds 15
uv run pf-calibrate show      # n attendu entre 1,8 et 3 ; résidu sous 4 dB
```

- `--lookback S` compte aussi les S dernières secondes déjà reçues (si on a lancé la commande en retard).
- `pf-fusion` et `pf-detect` relisent `runs/calibration.json` à chaud (pas besoin de relancer).
- Si `n` sort de cette plage ou qu'un point est aberrant : `uv run pf-calibrate reset --band 5g8` et recommencer. Une calibration à un seul point (n fixé à 2) vaut mieux que pas de calibration.
- Après coup, sans serveur, depuis le journal : `uv run pf-calibrate fit-log runs/msgs-XXXX.jsonl --ground 20 --alt 10 --from 14:05:10 --to 14:05:25` (heure locale ou Unix).
- Autre `pf-fusion` que celui par défaut : `--url http://127.0.0.1:PORT` avant la sous-commande.

## 7. Brancher le radar

L'équipe radar envoie vers `<IP du PC>:5005`. Test depuis le Pi, sans le radar :

```bash
echo '{"src":"radar","t":0,"detected":false}' | nc -u -w1 <IP_DU_PC> 5005
```

Le voyant RADAR du tableau de bord (en haut) passe au vert. Sinon : même réseau ? bonne IP (`ip -4 -br addr` sur le PC) ? `pf-fusion` lancé avec `--bind 0.0.0.0` (défaut) ? Aucun pare-feu n'est actif sur le PC à ce jour. Si le signe de la vitesse radar est inversé (la fusion dit « s'éloigne » quand le drone approche) : relancer `pf-fusion --radar-v-sign -1`. Si les horloges du Pi et du PC divergent, la fusion le signale (`clock_skew_s`) mais continue : elle filtre sur l'heure d'arrivée (sauf `--use-msg-time`).

En attendant le vrai radar : `uv run pf-sim --only radar --scenario demo`, ou le simulateur de l'équipe radar via `bash scripts/demo_full.sh` (§1).

## 8. Démo et secours

- Tout ce qui arrive est journalisé dans `runs/msgs-AAAAMMJJ-HHMMSS.jsonl` (`--no-log` pour désactiver, `--log-dir` pour changer de dossier). Un lancement qui n'a rien reçu (port HTTP déjà pris, arrêté avant tout message) ne laisse plus de journal vide : chaque fichier de `runs/` est une vraie session. Après un bon vol, `pf-fusion` tournant :

  ```bash
  uv run pf-replay runs/msgs-XXXX.jsonl                  # rejoue à l'identique, au rythme d'origine
  uv run pf-replay runs/msgs-XXXX.jsonl --speed 2 --loop # plus vite, en boucle
  uv run pf-replay runs/msgs-XXXX.jsonl --port 5205 --telemetry-port 5206   # vers un pf-fusion sur d'autres ports
  ```

  `pf-replay` renvoie aussi le spectre et la vérité (`--no-telemetry` pour ne rejouer que le contrat). Les champs `t` des messages sont ceux du vol : le tableau de bord signalera un écart d'horloge, c'est normal. C'est la démo de secours si le créneau de vol saute.
- Ordre de repli pour la démo : vol réel → rejeu d'un vol réel → `scripts/demo_sim.sh`.
- Le tableau de bord ne répond plus ? La console de `pf-fusion` affiche une ligne d'état par seconde (verdict, distance ± σ, vitesse, âge des sources).
