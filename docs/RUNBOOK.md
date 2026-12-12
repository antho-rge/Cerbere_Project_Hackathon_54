# RUNBOOK — mise en route du radar sur le terrain

Reprend le §9 de `docs/SPEC.md` avec les commandes **réellement implémentées**. Chaque commande a
été exécutée dans la nuit du 12/12 **sans matériel**, avec les faux binaires (`tools/`) ou
`--source sim` ; les sorties montrées sont copiées de ces exécutions (donc le niveau direct, les
écarts de fréquence et les SNR sont ceux du **simulateur**, pas du vrai matériel). Dernière
ré-exécution complète : 12/12 vers 4 h, après les corrections de la revue et les bonus B1–B5. Voir la
liste en fin de document.

> ### Si on n'a que 15 minutes
>
> Le chemin minimal, sans mesure de puissance, sans isolomètre, sans calibration de distance :
>
> ```bash
> # PC (checkout principal, qui contient bundle/)
> cd ~/hackdrone/radar && scripts/deploy_pi.sh pi@radar-pi.local
> ssh pi@radar-pi.local
> # Pi
> cd ~/radar && bash scripts/pi_setup.sh             # bilan « OK » partout
> scripts/radar tx &                                  # émetteur en fond (accord des organisateurs !)
> scripts/radar gain-scan --save                      # émetteur ALLUMÉ → « Gain recommandé : … dB »
> kill -INT %1 ; pgrep -a hackrf_transfer || echo "émetteur arrêté"
> scripts/radar run --tx --record --host PC_IP        # en service ; Ctrl-C pour arrêter
> ```
>
> Pas d'accord pour Δf = 1 MHz ⇒ `--profile legal` sur **chaque** commande radar ci-dessus.
> Ce qu'on perd : gain d'émission non vérifié (`-x 30` par défaut), isolation non optimisée (portée
> inconnue), distance non calibrée (`range_offset_m = 0`, biais de fouillis possible de quelques m).
> Sur le PC, vérifier que les messages arrivent : `uv run radar listen --validate` (fusion arrêtée).
> Puis lire la console : section « Que regarder dans la console » ci-dessous.

---

## Aide-mémoire (1 page) — les 6 commandes du matin

Sur la Pi, dans `~/radar` (toujours lancer depuis ce dossier : `radar_calib.json` y est lu et écrit).

```bash
# 1. Installation (une fois)                             → bilan « OK » partout
bash scripts/pi_setup.sh

# 2. Gain, émetteur ÉTEINT puis ALLUMÉ                    → « Gain recommandé : … dB »
scripts/radar gain-scan
scripts/radar tx &                                      # émetteur en fond (accord des organisateurs !)
scripts/radar gain-scan --save

# 3. Isolomètre : déplacer les antennes pour faire BAISSER le niveau direct → plancher ≤ −70 dBc
scripts/radar check --seconds 30

# 4. Calibration de distance : une personne à 10 m agite une plaque métallique
scripts/radar calibrate --true-range 10

# 5. Arrêter l'émetteur de fond, vérifier qu'il est arrêté
kill -INT %1 ; pgrep -a hackrf_transfer || echo "émetteur arrêté"

# 6. Radar en service, avec émission, enregistrement, envoi au PC
scripts/radar run --tx --record --host PC_IP
```

Pas d'accord pour Δf = 1 MHz ⇒ ajouter `--profile legal` à **toutes** ces commandes.
Sur le PC, pour voir arriver les messages : `uv run radar listen --validate` (fusion arrêtée : même port 5005).

Aucun `export OMP_NUM_THREADS=1` n'est plus nécessaire : le paquet se limite lui-même à un thread
numpy (voir « Performance »).

> **Arrêt de l'émission.** `radar tx` et `radar run --tx` arrêtent maintenant `hackrf_transfer` sur
> Ctrl-C, `kill -INT`, `kill` (SIGTERM), coupure SSH (SIGHUP) et même `kill -9` du radar (le
> processus fils reçoit SIGTERM à la mort du parent) — vérifié cette nuit avec le faux binaire pour
> chacun de ces cas. Garder quand même le réflexe : **Ctrl-C (ou `kill -INT %1`), puis
> `pgrep -a hackrf_transfer`**, qui ne doit rien afficher ; sinon `pkill -INT hackrf_transfer`.
> Lancer les commandes longues dans `tmux` pour survivre à une coupure Wi-Fi.

---

## Réseau

Le PC est sur le Wi-Fi `Hackathon_54`. La Pi rejoint le même Wi-Fi, ou se branche en Ethernet direct
sur le PC (`nmcli con up pi-link` sur le PC : PC = `10.42.0.1`, voir `docs/INSTALL.md`). Dans la
suite, `PC_IP` est l'adresse du PC vue de la Pi. Le radar envoie sur le port UDP **5005** (défaut),
celui qu'écoute la fusion (`pf fusion`, voir README, « Interface avec la chaîne fusion »).

---

## Étape 0 — Autorisation (5 min)

Demander aux organisateurs l'accord pour émettre deux porteuses de quelques mW à **868,95 et
869,95 MHz** (trois avec `--profile wide3` : + 869,85 MHz). Refus ⇒ ajouter `--profile legal` à
**toutes** les commandes (869,73 et 869,97 MHz, ≤ 5 mW rayonnés).

Pour montrer les fréquences exactes et la commande d'émission sans rien émettre :

```text
$ uv run radar txgen --out /tmp/tx.cs8
fichier : /tmp/tx.cs8
655360 échantillons, durée 327.680 ms (rejoué en boucle)
  ton 868.950000 MHz (décalage -725 kHz)
  ton 869.950000 MHz (décalage +275 kHz)
commande : hackrf_transfer -t /tmp/tx.cs8 -R -f 869675000 -s 2000000 -b 1750000 -a 0 -x 30

$ uv run radar txgen --profile legal --out /tmp/txl.cs8
fichier : /tmp/txl.cs8
3276800 échantillons, durée 1638.400 ms (rejoué en boucle)
  ton 869.730000 MHz (décalage -120 kHz)
  ton 869.970000 MHz (décalage +120 kHz)
commande : hackrf_transfer -t /tmp/txl.cs8 -R -f 869850000 -s 2000000 -b 1750000 -a 0 -x 30

$ uv run radar txgen --profile wide3 --out /tmp/tx3.cs8
fichier : /tmp/tx3.cs8
655360 échantillons, durée 327.680 ms (rejoué en boucle)
  ton 868.950000 MHz (décalage -725 kHz)
  ton 869.850000 MHz (décalage +175 kHz)
  ton 869.950000 MHz (décalage +275 kHz)
commande : hackrf_transfer -t /tmp/tx3.cs8 -R -f 869675000 -s 2000000 -b 1750000 -a 0 -x 30
```

(Chemins raccourcis ; avec les faux binaires, `hackrf_transfer` apparaît sous son chemin complet.
Avec trois tons, la puissance par ton est plus faible à gain égal : à mesurer à l'étape 2.)

Ordre de grandeur de la portée attendue (calcul, jamais mesuré) :

```text
$ uv run radar budget
Profil wide : tons 868.950, 869.950 MHz
SER 0.01 m², plancher -70 dBc, dipôles 2,15 dBi

 couplage C (dB) | portée (m) | écho à 10 m (dBc)
---------------------------------------------------
             -27 |        9.5 |             -70.9
             -30 |       11.3 |             -67.9
             -40 |       20.0 |             -57.9
             -50 |       35.6 |             -47.9

Précision en distance (Δf = 1000 kHz, R_u = 149.9 m) :
  SNR   13 dB : σ_R ≈ 5.3 m
  SNR   20 dB : σ_R ≈ 2.4 m
  SNR   30 dB : σ_R ≈ 0.8 m
```

---

## Étape 1 — La Pi (15 min)

```bash
# sur le PC (depuis le checkout principal : c'est lui qui contient bundle/, préparé cette nuit)
cd ~/hackdrone/radar && scripts/deploy_pi.sh pi@radar-pi.local
ssh pi@radar-pi.local
# sur la Pi
cd ~/radar && bash scripts/pi_setup.sh          # doit finir par un bilan tout « OK »
hackrf_info                                     # doit afficher « Found HackRF »
rtl_test -t                                     # doit afficher « RTL-SDR Blog V4 Detected »
scripts/radar --help                            # liste les 12 sous-commandes
```

- `deploy_pi.sh` copie `src/ tools/ scripts/ fixtures/ bundle/ pyproject.toml` vers `~/radar/`
  (`rsync -az --delete`). `bundle/` (pilote V4 + roues numpy aarch64 cp311/cp313) existe dans
  `~/hackdrone/radar/bundle/` ; il sert si la Pi n'a pas Internet.
- `pi_setup.sh` utilise `sudo` ; chaque étape affiche OK ou ÉCHEC et le script continue.
- Heure : `timedatectl` doit indiquer « synchronized: yes ». Sans Internet sur la Pi, depuis le PC :
  `ssh pi@radar-pi.local "sudo date -s @$(date +%s.%N)"` (précision ~50 ms, suffisante ; à refaire
  toutes les heures). Le champ `t` des messages vient de l'horloge de la Pi.
- `pi_setup.sh` n'installe pas `tmux` : `sudo apt-get install -y tmux` si la Pi a Internet (les
  commandes longues y survivent à une coupure SSH ; sans tmux, la coupure arrête proprement le radar
  et l'émetteur, mais il faut relancer).

**Si la Pi ne marche pas** : tout tourne à l'identique sur le PC (HackRF et RTL-SDR branchés dessus),
en remplaçant `scripts/radar` par `uv run radar` et avec `--host 127.0.0.1` (défaut).

*Vérifié cette nuit* : `bash -n` des trois scripts, `scripts/deploy_pi.sh --help`,
`scripts/radar --help` (python3 système, sans uv). *Non exécutable sans la Pi* : `deploy_pi.sh`,
`pi_setup.sh`, `hackrf_info`, `rtl_test`.

---

## Étape 2 — Puissance du HackRF (10 min, avec la chaîne passive)

Câble SMA direct HackRF → RSA306B (pas d'antenne ; niveau de référence du RSA à +20 dBm).

```bash
scripts/radar tx                    # sur la Pi ; Ctrl-C pour arrêter
scripts/radar tx --tx-gain 26       # autre gain VGA (-x, 0..47, 1 dB par pas)
```

Sortie réelle (faux `hackrf_transfer`) :

```text
$ scripts/radar tx
émission RF : accord des organisateurs requis
profil wide, centre HackRF 869.675000 MHz, 2000000 éch/s
  ton 868.950000 MHz (décalage -725 kHz)
  ton 869.950000 MHz (décalage +275 kHz)
gain VGA -x 30 dB, amplificateur coupé (-a 0)
commande : hackrf_transfer -t /home/pi/.cache/radar/tones_….cs8 -R -f 869675000 -s 2000000 -b 1750000 -a 0 -x 30
émission en cours, Ctrl-C pour arrêter
^Cémission arrêtée
```

Lire la puissance de chaque ton au RSA. Cible : **0 dBm par ton** (profil `legal` : total ≤ 5 mW
rayonnés, soit ≤ +4 dBm par ton avec un dipôle). Ajuster `--tx-gain` et **noter la valeur** : elle
doit être répétée sur `radar run --tx` (ou mise dans un fichier `--config`, clé `tx_vga_gain_db`).
Vérifier qu'il n'y a pas de raies parasites tous les ~3 Hz autour des tons (raccord du fichier
rejoué, période 327,68 ms). S'il y en a : le signaler, continuer (l'enveloppe y est peu sensible).

L'amplificateur (`-a 1`) n'est activé qu'avec `--allow-amp` (sur `tx` comme sur `run --tx`) : ne pas
l'utiliser sans mesure au RSA.

Sans HackRF, le message est clair et le code de sortie 1 :

```text
radar tx : aucun HackRF détecté (« No HackRF boards found ») : vérifier le câble USB et l'alimentation, puis `hackrf_info`
```

---

## Étape 3 — Antennes

- Deux dipôles des kits RTL-SDR, brins réglés à **8,2 cm** chacun (quart d'onde à 869 MHz).
- Les monter **bout à bout sur le même axe vertical**, à ≥ 1 m l'un de l'autre (chaque dipôle est
  dans le creux de rayonnement de l'autre), ou côte à côte séparés par une plaque métallique.
- Polarisation verticale par défaut. Si l'écho du drone est faible, essayer les deux dipôles
  horizontaux, perpendiculaires à l'axe de visée.
- Brancher HackRF et RTL-SDR sur les ports USB 2 (noirs) de la Pi. Alimentation 5 V / 3 A.
- Mesurer la distance entre antennes ; si elle diffère de 1 m, la passer avec `--baseline` (m).

---

## Étape 4 — Gain et isolation (15 min)

```bash
scripts/radar gain-scan                 # émetteur éteint : noter le bruit
scripts/radar tx &                      # émetteur allumé, en fond (reste allumé pour check et calibrate)
scripts/radar gain-scan --save          # retient le plus fort gain sans écrêtage → radar_calib.json
scripts/radar check --seconds 30        # « isolomètre »
```

`gain-scan` lit 0,3 s par gain (29 gains du V4, ~35 s en tout). Recommandation = **le gain le plus
élevé sans écrêtage** (écrêtage < 0,01 % et crête < −1 dBFS), jamais 0 dB (code 1 si c'est le seul
gain propre : écarter les antennes). Le gain 0 dB est passé à `rtl_sdr` en `-g 0.1`, car `-g 0`
active l'AGC de `rtl_sdr`. Émetteur éteint, la colonne « efficace » doit dépasser **0,5 pas** au gain
retenu (sinon le bruit est sous le pas de quantification, spec §5.7). Sortie réelle
(`--source sim`, où le gain est modélisé ; le faux `rtl_sdr` honore `-g` avec le même modèle et
recommande lui aussi 22,9 dB) :

```text
$ uv run radar gain-scan --source sim --save
Balayage du gain (sim), 0.3 s par valeur
gain (dB) | efficace (pas) | crête dBFS | écrêté (%)
----------------------------------------------------
      0.0 |           2.96 |      -25.9 |      0.000
      …
     20.7 |          32.04 |       -5.7 |      0.000
     22.9 |          41.27 |       -3.5 |      0.000
     25.4 |          55.03 |       -0.9 |      0.000
     28.0 |          72.49 |        0.0 |      9.463
      …
     49.6 |         118.85 |        0.0 |     84.073

Gain recommandé : 22.9 dB (crête -3.5 dBFS, efficace 41.27 pas, écrêtage 0.000 %)
Rappel : émetteur éteint, le bruit seul doit dépasser 0.5 pas efficace (§5.7).
Écrit dans radar_calib.json : rx_gain_db = 22.9
```

`check` affiche chaque seconde, par ton : niveau du trajet direct (dBFS), écart de fréquence
HackRF/RTL-SDR (Hz), accrochage ; puis l'écrêtage et le **plancher de détection en dBc**, avec la
portée correspondante. Code de sortie 0 si les deux tons sont accrochés et l'écrêtage < 1 %, sinon 1
avec un diagnostic. Sortie réelle (`--source sim --seconds 3 --no-realtime`) :

```text
[  1 s] ton 868.950 MHz :  -12.0 dBFS, écart  +7302.1 Hz, accroché | ton 869.950 MHz :  -12.0 dBFS, écart  +7302.1 Hz, accroché | écrêtage 0.00 % | plancher -73.2 / -71.5 dBc
[  2 s] ton 868.950 MHz :  -12.0 dBFS, écart  +7303.8 Hz, accroché | ton 869.950 MHz :  -12.0 dBFS, écart  +7303.8 Hz, accroché | écrêtage 0.00 % | plancher -71.2 / -72.9 dBc
[  3 s] ton 868.950 MHz :  -12.0 dBFS, écart  +7306.0 Hz, accroché | ton 869.950 MHz :  -12.0 dBFS, écart  +7306.0 Hz, accroché | écrêtage 0.00 % | plancher -71.4 / -72.0 dBc

Écrêtage moyen : 0.00 %
Plancher de détection (seuil 13 dB au-dessus du bruit médian de l'enveloppe) : -71.4 / -72.0 dBc par ton
Plancher retenu (ton le moins bon) : -71.4 dBc
Portée de détection pour 0.01 m² (dipôles 2,15 dBi) :
  couplage   -30 dB :   12.2 m
  couplage   -40 dB :   21.7 m
  couplage   -50 dB :   38.7 m

OK : les deux tons sont accrochés et l'écrêtage est < 1 %. Pour gagner en portée : déplacer les antennes pour faire baisser le niveau direct, puis remonter le gain.
```

Pendant `check`, déplacer les antennes pour **faire baisser le niveau direct**, relancer
`gain-scan --save`, recommencer. Objectif : plancher de détection ≤ −70 dBc. Noter l'écart de
fréquence (attendu < 20 kHz) et sa dérive en 5 min de chauffe (la boucle de suivi du 2e ordre suit
une dérive régulière jusqu'à ±2 000 Hz/s ; testé en simulation jusqu'à 200 Hz/s sans fausse raie).

---

## Étape 5 — Première cible (10 min)

L'émetteur de fond de l'étape 4 tourne encore : soit on l'arrête (`kill -INT %1`, puis
`pgrep -a hackrf_transfer` ne doit rien afficher) et on lance `run --tx`, soit on le garde et on lance
`run` **sans** `--tx` (deux `hackrf_transfer` ne peuvent pas ouvrir le même HackRF).

```bash
kill -INT %1
scripts/radar run --tx --record --host PC_IP --v-min 1
```

Une personne marche vite vers le radar avec une plaque métallique, depuis 15 m (`--v-min 1` pour ce
test : un marcheur va à ~1,4 m/s, sous le seuil normal de 2 m/s). On doit voir des lignes `DET` avec
un **Doppler positif** et une distance qui diminue. Sur le PC : `uv run radar listen` (fusion arrêtée)
pour vérifier l'arrivée des messages.

Sortie réelle (faux `rtl_sdr`, scénario `approach` : cible à 40 m, approche à 5 m/s ; bannière
d'émission omise) :

```text
$ scripts/radar run --tx --record --host 127.0.0.1 --port 5612 --max-seconds 5
radar run : source rtl, profil wide, UDP 127.0.0.1:5612
…
04:06:21.541  ---  SNR  12.2 dB  (sous le seuil)  direct -12.0/-12.0 dBFS  δf +7307/+7307 Hz
04:06:21.669  DET  SNR  13.0 dB  Doppler   +28.9 Hz  v  -4.98 m/s  R    --          signe default  direct -12.0/-12.0 dBFS  δf +7307/+7307 Hz
04:06:21.797  ---  SNR  11.7 dB  (sous le seuil)  direct -12.0/-12.0 dBFS  δf +7307/+7307 Hz
04:06:22.181  DET  SNR  13.5 dB  Doppler   +29.1 Hz  v  -5.01 m/s  R   23.2 ± 5.0 m  signe mt  direct -12.0/-12.0 dBFS  δf +7308/+7308 Hz
04:06:22.949  DET  SNR  18.2 dB  Doppler   +29.0 Hz  v  -5.00 m/s  R   13.5 ± 3.0 m  signe mt  direct -12.0/-12.0 dBFS  δf +7310/+7310 Hz
04:06:23.717  DET  SNR  21.5 dB  Doppler   +29.1 Hz  v  -5.02 m/s  R   13.2 ± 2.0 m  signe mt  direct -12.0/-12.0 dBFS  δf +7311/+7311 Hz
radar run : 36 trames, 14 détections, 5.0 s de signal en 4.4 s (×1.1 temps réel), erreurs UDP 0
radar run : enregistrement dans runs/20261212-040618
```

Lecture détaillée : section « Que regarder dans la console » ci-dessous. Le bilan final (trames,
détections, ratio temps réel, erreurs UDP) s'affiche à l'arrêt (Ctrl-C). Ratio temps réel < 1 de
façon durable ⇒ la Pi ne suit pas : voir « Performance ».

`radar run --tx` s'arrête de lui-même (code 1) si l'émetteur meurt en cours de route — vérifié en
tuant le faux `hackrf_transfer` :

```text
radar run : l'émission HackRF s'est arrêtée en cours de route, arrêt du radar : hackrf_transfer s'est arrêté (code -9)
```

De même, si `rtl_sdr` ne fournit plus rien pendant 3 s (15 s au démarrage), le radar s'arrête avec
« rtl_sdr ne fournit plus d'échantillons … (USB ? débrancher/rebrancher …) » au lieu de rester figé.

Rejouer un enregistrement après coup (même traitement, aussi vite que possible) :

```text
$ uv run radar replay runs/20261212-040618 --quiet --port 5612
04:06:21.669  DET  SNR  13.0 dB  Doppler   +28.9 Hz  v  -4.98 m/s  R    --          signe default  direct ? dBFS  δf ? Hz
04:06:22.181  DET  SNR  13.5 dB  Doppler   +29.1 Hz  v  -5.01 m/s  R   23.2 ± 5.0 m  signe mt  direct ? dBFS  δf ? Hz
…
```

(Au rejeu d'un `.npz`, niveau direct et écart de fréquence ne sont pas enregistrés : `?`.) Les
mêmes options (`--v-min`, `--snr`, `--range-offset`, `--confirm`, `--notch`…) permettent de rejouer
avec d'autres réglages. `replay` envoie aussi en UDP (port 5005 par défaut) : utiliser `--port` pour
ne pas polluer la fusion.

Figures sur le PC (après `uv sync --extra plot`) : `uv run radar plot runs/20261212-040618` écrit
`figures/doppler.png` (spectrogramme de l'enveloppe, détections marquées), `distance.png` et
`snr.png` dans le dossier de l'enregistrement.

---

## Que regarder dans la console

Une ligne par trame (≈ 7,8 par seconde ; `--quiet` n'affiche que les `DET`) :

```text
04:06:22.181  DET  SNR  13.5 dB  Doppler   +29.1 Hz  v  -5.01 m/s  R   23.2 ± 5.0 m  signe mt  direct -12.0/-12.0 dBFS  δf +7308/+7308 Hz
│             │    │              │                   │              │                 │         │                         └ écart de fréquence HackRF/RTL-SDR, par ton
│             │    │              │                   │              │                 │         └ niveau du trajet direct, par ton
│             │    │              │                   │              │                 └ d'où vient le signe du Doppler
│             │    │              │                   │              └ distance ± écart-type (`--` : pas de distance)
│             │    │              │                   └ vitesse radiale, − = approche
│             │    │              └ Doppler, + = approche (5,8 Hz par m/s)
│             │    └ SNR du pic Doppler (seuil 13 dB par défaut)
│             └ DET = détection publiée ; --- = rien (raison entre parenthèses)
└ heure locale du centre de la trame (horloge de la Pi)
```

**Raison d'une ligne `---`** : `sous le seuil` (normal sans cible) ; `fouillis lent` (objet lent
et fort, piéton près des antennes : dégager l'axe) ; `non accroché` (au moins un ton n'est pas
suivi : émetteur éteint, mauvais profil, gain trop bas) ; `écrêtage` (fuite directe trop forte :
baisser le gain ou écarter les antennes) ; `non confirmé` (avec `--confirm M/N` : pic isolé, pas
encore confirmé).

**Niveau direct** (`direct … dBFS`, un nombre par ton). C'est la fuite directe émetteur → récepteur,
qui sert de référence aux dBc. Repères (à confirmer sur le matériel ; le simulateur affiche −12) :

| Valeur | Lecture |
|---|---|
| à peu près égal sur tous les tons (±6 dB), stable à ±0,5 dB d'une seconde à l'autre | normal |
| ≈ −20 à −6 dBFS par ton après `gain-scan --save` | normal (le gain retenu met la crête de la somme des tons vers −1 à −4 dBFS) |
| plus haut que −6 dBFS, ou motif `écrêtage` | trop fort : relancer `gain-scan --save`, écarter les antennes |
| bouge de plusieurs dB | quelqu'un ou un câble bouge près des antennes ; le plancher de détection remonte |
| un ton 40 à 60 dB plus bas que les autres (ex. `-12.0/-75.3/-12.0`) | **ce ton n'est pas émis** : profils différents entre `tx` et `run`, ou `wide3` avec un émetteur `wide` |
| tous vers −60 dBFS ou moins, `non accroché` | émetteur éteint ou mort (`pgrep -a hackrf_transfer`) |

**Écart de fréquence** (`δf … Hz`, un nombre par ton). Décalage commun entre l'oscillateur du HackRF
et celui du RTL-SDR, mesuré et suivi en continu.

| Valeur | Lecture |
|---|---|
| quelques kHz, identique sur tous les tons à quelques dizaines de Hz près, qui dérive lentement (quelques Hz/s, surtout à la chauffe) | normal (le simulateur met +7,3 kHz) |
| \|δf\| > 20 kHz | anormal mais toléré jusqu'à ±40 kHz (bande de recherche) ; au-delà, plus d'accrochage |
| valeurs différentes entre tons (de plus de ~100 Hz), ou qui sautent | un ton accroché sur un parasite : le contrôle périodique (1×/s) ré-acquiert en ~1 s ; si ça persiste, vérifier les fréquences au RSA |
| `?` | rejeu d'un `.npz` (non enregistré) : normal |

**Source du signe** (`signe …`, seulement sur les `DET`) :

| Valeur | Sens | Confiance |
|---|---|---|
| `mt` | mesuré par la phase entre deux tons (en même temps que la distance) | bonne : c'est le cas normal dès que la distance est disponible |
| `iq` | repli par asymétrie du spectre complexe (fort écho seulement) | moyenne |
| `prev` | repris d'une mesure `mt`/`iq` de moins de 1 s | bonne si elle suit des `mt` |
| `default` | aucune mesure : **approche supposée** (Doppler +, vitesse −) | **nulle** : une cible qui s'éloigne apparaît en approche |

Quelques `default` en début de détection (SNR juste au seuil, distance `--`) sont normaux. Beaucoup de
`default` ⇒ le signe et le sens de la vitesse envoyés à la fusion ne valent rien : rapprocher la cible,
améliorer l'isolation, ou le signaler à la fusion. Le profil `cw` (un ton) n'a jamais `mt`.

**Distance** : `--` quand un ton a un SNR < 10 dB (normal près du seuil) ; σ ≈ 5 m à 13 dB, ≈ 2 m à
20 dB en `wide`, environ quatre fois plus en `legal` (ex. `7.5 ± 20.2 m`). Une distance qui saute
de ±σ d'une trame à l'autre est normale.

**Bilan à l'arrêt** : `radar run : N trames, D détections, … (×R temps réel), erreurs UDP E` (+
`, K non confirmées` avec `--confirm`). Sur le matériel R doit rester ≈ 1,0 ; `erreurs UDP` > 0 ⇒
réseau vers le PC.

---

## Étape 6 — Calibration de la distance (10 min)

L'émetteur doit tourner (`calibrate` n'a pas d'option `--tx`) : `scripts/radar tx &` si besoin.

```bash
scripts/radar tx &
scripts/radar calibrate --true-range 10     # une personne à 10 m agite la plaque d'avant en arrière
scripts/radar calibrate --true-range 20     # contrôle : le décalage trouvé doit être voisin (± 2 m)
kill -INT %1 ; pgrep -a hackrf_transfer || echo "émetteur arrêté"
```

Mesure 20 s (`--seconds`), garde les trames avec distance (vitesse ≥ `--v-min`, défaut 0,5 m/s pour
calibrate), prend la **médiane** (au moins 20 trames, sinon échec expliqué et rien n'est écrit), et
**ajoute** `true_range − médiane` au `range_offset_m` existant dans `radar_calib.json`.
Sortie réelle (`--source sim --no-realtime --sim-bias 4` : biais simulé de +4 m, dans un dossier
temporaire) :

```text
$ radar calibrate --source sim --true-range 10 --sim-bias 4 --no-realtime
Calibration : plaque à 10 m, mesure pendant 20 s (v_min 0.5 m/s, décalage actuel +0.00 m)…
153 trames avec distance sur 153 : médiane 13.80 m, écart-type 2.13 m
Biais mesuré : +3.80 m → range_offset_m = -3.80 m (ancien +0.00 m), écrit dans radar_calib.json

$ radar calibrate --source sim --true-range 20 --sim-bias 4 --no-realtime
Calibration : plaque à 20 m, mesure pendant 20 s (v_min 0.5 m/s, décalage actuel -3.80 m)…
153 trames avec distance sur 153 : médiane 19.89 m, écart-type 4.15 m
Biais mesuré : -0.11 m → range_offset_m = -3.69 m (ancien -3.80 m), écrit dans radar_calib.json
Attention : dispersion élevée ; refaire la mesure plus près ou avec une plaque plus grande.

$ cat radar_calib.json
{
  "rx_gain_db": 22.9,
  "range_offset_m": -3.693
}
```

Cas d'échec réel (faux `rtl_sdr` : la cible du scénario `approach` est hors de portée pendant les 3
premières secondes) — code de sortie 1, `radar_calib.json` inchangé :

```text
ÉCHEC : seulement 0 trame(s) avec distance sur 20 (il en faut au moins 20). Rien n'est écrit. Vérifier que la plaque bouge assez vite (au moins 0.5 m/s), qu'elle est assez grande et proche, que `radar check` passe, ou allonger --seconds.
```

Ne plus déplacer les antennes ensuite (sinon recalibrer). Pour repartir de zéro : supprimer la clé
`range_offset_m` de `radar_calib.json`.

---

## Étape 7 — Vol (créneau à réserver 15 min à l'avance)

```bash
tmux new -s radar
scripts/radar run --tx --record --record-iq 60 --host PC_IP
```

`--record-iq 60` ajoute 60 s d'IQ brut (`runs/<date>/iq.cu8`, 2,4 MS/s ⇒ ~290 Mo ; maximum 120 s) :
c'est ce qui permettra de rejouer le vol (`radar replay runs/<date>/iq.cu8`) pour régler les seuils
après coup. Vérifier la place libre sur la carte SD (`df -h ~`).

Demander au télépilote des passes **dans l'axe** : approche de 50 m à 10 m à ~5 m/s, puis
éloignement. Demander s'il accepte un brin de fil ou d'aluminium de 16,5 cm fixé sous le drone, dans
la polarisation des antennes. Copier l'enregistrement sur le PC ensuite, puis tracer :

```bash
rsync -az pi@radar-pi.local:radar/runs/ ~/hackdrone/radar/runs/
uv run radar plot runs/<date>                      # PC, extra plot
uv run radar replay runs/<date>/iq.cu8 --port 5612 --confirm 3/5 --notch 50,100 --quiet   # essais de réglages
```

Options utiles selon ce qu'on voit (toutes désactivées par défaut, testées en simulation seulement) :

- `--confirm 3/5` : supprime les fausses détections isolées (une détection n'est publiée que si 3 des
  5 dernières trames ont un pic au même Doppler à ±15 Hz). Retarde d'environ 0,3 s (2 trames) la
  première détection d'une passe. La fusion confirme déjà de son côté : à réserver au cas où trop de `DET` isolés apparaissent.
- `--notch 50,100` : ignore les raies d'enveloppe à 50 et 100 Hz (±3,9 Hz), c'est-à-dire les
  parasites du secteur (8,6 et 17 m/s). À utiliser si le spectrogramme de `radar plot` montre des
  lignes horizontales à ces fréquences ou si des `DET` à ±50/100 Hz apparaissent sans cible.
- `--profile wide3` : trois tons (ajoute 869,85 MHz), distance un peu plus précise (σ ≈ −9 %).
  Nécessite l'accord pour la bande large ; à passer **à la fois** à `tx`/`run --tx` (émission) et à
  `run` (réception).
- Brouilleur LoRa : des rafales LoRa simulées dans la bande reçue (125 kHz, SF9, jusqu'à −6 dBFS)
  n'ont pas dégradé la détection (scénario `lora`, bonus B5) ; aucune option à régler.

---

## Si ça rate

| Symptôme | Cause probable | Action |
|---|---|---|
| `No HackRF boards found` / `aucun HackRF détecté` (code 1) | USB, alimentation | changer de port, `lsusb`, `hackrf_info`, relancer `pi_setup.sh` |
| `radar run : rtl_sdr s'est arrêté (code 1)` / `No supported devices found` | USB, pilote DVB chargé | `lsusb`, `sudo rmmod dvb_usb_rtl28xxu`, `rtl_test -t`, relancer `pi_setup.sh` |
| `binaire introuvable : 'rtl_sdr'` | paquet absent | `sudo apt-get install -y rtl-sdr hackrf` (ou `pi_setup.sh`) |
| `rtl_sdr ne fournit plus d'échantillons` | clé USB décrochée, alimentation | débrancher/rebrancher la clé, `rtl_test -t`, relancer |
| `l'émission HackRF s'est arrêtée en cours de route` (code 1) | HackRF débranché, USB, alimentation | `hackrf_info`, rebrancher, relancer `run --tx` |
| HackRF « occupé » | un autre `hackrf_transfer` tourne (ex. `radar tx &` de l'étape 4) | `pgrep -a hackrf_transfer`, `pkill -INT hackrf_transfer` |
| `radar … : configuration : …` (code 2) | `--config` absent ou invalide | corriger le chemin ou le JSON |
| `check` : tons non accrochés / lignes `non accroché` | HackRF n'émet pas, mauvaises fréquences, gain trop faible | vérifier `radar tx` (tourne-t-il ?), même `--profile` partout, monter `--rx-gain`, regarder le spectre au RSA |
| Un ton à −60/−75 dBFS, les autres normaux | ce ton n'est pas émis | même `--profile` (ex. `wide3`) sur l'émission et la réception |
| Écrêtage > 1 % (`écrêtage`) | fuite directe trop forte | éloigner / réorienter les antennes, `gain-scan --save` ou baisser `--rx-gain` / `--tx-gain` |
| `gain-scan` : code 1, seul 0 dB est propre | couplage énorme | écarter les antennes, baisser `--tx-gain` |
| Plancher > −60 dBc | bruit d'amplitude, vibrations, alimentation | fixer câbles et antennes, passer sur batterie, éloigner les gens |
| Détections permanentes sans drone | piétons, végétation, 50 Hz | `--v-min 3`, dégager la zone, orienter vers le ciel ; Doppler à ~50/100 Hz ⇒ `--notch 50,100` ; `DET` isolés ⇒ `--confirm 3/5` |
| Lignes `---` avec `fouillis lent` | cible lente très forte (piéton proche) | normal ; dégager l'axe |
| Rien de détecté en vol | écho trop faible | brin de 16,5 cm sous le drone, changer de polarisation, drone plus gros (Tundra), améliorer l'isolation |
| Distance fausse d'une valeur constante | fouillis fixe | refaire `calibrate` (ou `--range-offset`) |
| Distance `--` / `null`, Doppler correct | SNR < 10 dB sur un ton | normal ; rapprocher la cible |
| Signe du Doppler faux | `signe default` | ne se fier qu'à `mt` ; prévenir la fusion que la vitesse est peu fiable sans distance |
| Ratio temps réel < 1, pertes d'échantillons | Pi surchargée | `--quiet`, fermer le reste, vérifier qu'aucun `OMP_NUM_THREADS` > 1 n'est exporté ; en dernier recours tout passer sur le PC |
| Rien n'arrive sur le PC | adresse ou réseau | `ping PC_IP`, vérifier `--host`, `radar listen` sur le PC ; `erreurs UDP` dans le bilan de `run` |
| `radar_calib.json` ignoré | lancé depuis un autre dossier | toujours lancer depuis `~/radar` |
| `radar plot : matplotlib absent` (code 2) | extra non installé | `uv sync --extra plot` (sur le PC) |

---

## Performance (mesuré sur le PC, à confirmer sur la Pi)

Le numpy de PyPI (OpenBLAS) parallélise le petit produit matriciel du canaliseur sur tous les cœurs,
ce qui **ralentit** le radar et chargerait toute la Pi. Depuis L10, `radar/__init__.py` fixe
`OPENBLAS_NUM_THREADS`, `OMP_NUM_THREADS` et `MKL_NUM_THREADS` à 1 avant d'importer numpy (sauf
valeur déjà présente dans l'environnement), pour `uv run radar` comme pour `scripts/radar`.
Rejeu d'un `.cu8` de 5 s sur le PC (16 cœurs, mesuré à 4 h) :

| Réglage | Durée | CPU |
|---|---|---|
| défaut (le paquet fixe 1 thread) | 0,21 s (×40 temps réel) | 99 % d'un cœur |
| `OMP_NUM_THREADS=16 OPENBLAS_NUM_THREADS=16` forcés | 0,38 s (×21) | 1 350 % (5 s de CPU) |

Il n'y a donc **rien à exporter** ; surtout ne pas forcer une valeur > 1. Traitement d'un `.cu8` de
20 s : 0,55 s de CPU (≈ 3 % d'un cœur du PC). Une Pi 4 est 5 à 8× plus lente par cœur : 15 à 35 %
d'un cœur attendus, **jamais mesuré**. Regarder le ratio temps réel dans le bilan de `radar run`
et `top`.

---

## Ce qui n'a jamais été testé avec le vrai matériel

Tout ce qui suit est calculé ou simulé ; c'est ce que la matinée doit valider (spec §7), dans cet ordre :

1. Puissance réelle du HackRF pour `-x 30` (mesure au RSA306B par câble) — étape 2.
2. Écart de fréquence réel HackRF/RTL-SDR (attendu < 20 kHz ; le simulateur met 7,3 kHz) et sa dérive à chaud — étape 4.
3. Couplage direct réel et isolation atteignable avec les antennes disponibles : c'est ce qui fixe la portée — étape 4.
4. Bruit de phase et bruit d'amplitude réels, donc le plancher de détection en dBc — étape 4 (`check`).
5. Raccord du fichier rejoué par `hackrf_transfer -R` (pas de raie parasite à ~3 Hz) — étape 2.
6. Version de `rtl-sdr` sur la Pi et prise en charge du V4 ; `pi_setup.sh` lui-même n'a jamais tourné.
7. Charge processeur de la Pi (attendu < 50 % d'un cœur) et pertes d'échantillons USB.
8. Surface équivalente radar réelle des drones et polarisation la plus favorable — étape 7.
9. Biais de distance dû au fouillis fixe (calibration) — étape 6.
10. Parasites à 50 / 100 Hz sur alimentation secteur (8,6 et 17 m/s à 869 MHz) et efficacité de `--notch`.
11. Effet réel de `-g` sur le RTL-SDR (dont `-g 0.1` pour 0 dB) : `gain-scan` n'a été vérifié
    qu'avec un modèle de gain simulé (le faux `rtl_sdr` applique ce même modèle).
12. Arrêt de `hackrf_transfer` par SIGTERM/SIGHUP/`kill -9` du radar : vérifié avec le faux binaire
    seulement.
13. Bonus : profil `wide3` (puissance par ton, troisième ton reçu), `--confirm`, robustesse à un vrai
    émetteur LoRa.
14. `deploy_pi.sh`, `pi_setup.sh`, le lien `pi-link`, la synchronisation d'heure par SSH.

---

## Commandes vérifiées cette nuit (12/12 vers 4 h, sans matériel)

Environnement : `RADAR_RTL_SDR_BIN=$PWD/tools/fake_rtl_sdr.py RADAR_HACKRF_BIN=$PWD/tools/fake_hackrf_transfer.py FAKE_RTL_FAST=1`, port 5612, essais `gain-scan --save`/`calibrate` dans un dossier temporaire.

| Commande | Résultat |
|---|---|
| `uv run radar --help`, `scripts/radar --help` | 12 sous-commandes, code 0 |
| `radar budget`, `radar budget --profile legal --floor -72 --rcs 0.03` | tableaux de portée, code 0 |
| `radar listen --port 5612 --timeout 6 --validate` + `radar fake --scenario flyby --port 5612 --no-realtime` | 145 messages, 0 invalide, codes 0 |
| `radar sim --scenario approach --seconds 5 --out X.cu8` | 12 000 000 échantillons + `X.cu8.json`, code 0 |
| `radar txgen --out X.cs8` ; `--profile legal` ; `--profile wide3` | 2 / 2 / 3 tons, commande `hackrf_transfer` affichée, code 0 |
| `scripts/radar tx` puis SIGINT, SIGTERM, SIGHUP, SIGKILL | plus aucun `hackrf_transfer` dans les 4 cas |
| `scripts/radar tx &` puis `kill %1` (SIGTERM) ou `kill -INT %1` | code 0, plus de `hackrf_transfer` |
| `radar tx` avec `FAKE_HACKRF_FAIL=noboard` | « aucun HackRF détecté », code 1 |
| `radar tx --config c.json --duration 1` (`{"tx_vga_gain_db": 26}`) ; `--config absent.json` | commande avec `-x 26` ; code 2 |
| `radar run --source sim --scenario approach --max-seconds 4` | 28 trames, 2 détections (+29 Hz, −5 m/s), code 0 |
| `radar run --tx --max-seconds 5 --record --runs-dir …` | 36 trames, 14 détections, `config.json` + `detections.jsonl` + `slow_000.npz`, code 0 |
| `radar run --tx` puis SIGINT / SIGTERM / SIGKILL | bilan « interrompu » (INT, TERM) ; plus de `hackrf_transfer` dans les 3 cas |
| `radar run --tx`, faux `hackrf_transfer` tué (`kill -9`) en cours de route | « l'émission HackRF s'est arrêtée en cours de route », code 1 |
| `radar run --tx` avec `FAKE_HACKRF_FAIL=noboard` | « l'émission n'a pas démarré : aucun HackRF détecté », code 1 |
| `radar run --tx --mirror 127.0.0.1:5612 --port 5613` + `listen --port 5612 --validate` | 20 messages reçus sur le miroir, 0 invalide |
| `radar run --tx --profile legal --v-min 1 --max-seconds 3` | 2 détections, code 0 |
| `radar run --tx --profile wide3` (faux rtl) | `non accroché` : le faux `rtl_sdr` ne simule que 2 tons (ton du milieu à −75 dBFS) — attendu |
| `radar run --source sim --profile wide3 --max-seconds 5 --no-realtime` | 9 détections, `signe mt`, trois niveaux directs, code 0 |
| `radar run --source sim --scenario approach --confirm 3/5 --max-seconds 6 --no-realtime` | 14 détections, « 3 non confirmées », code 0 |
| `radar run --source sim --scenario approach --notch 50,100 --max-seconds 4 --no-realtime` | 1 détection (+29 Hz), code 0 |
| `radar run --source sim --scenario lora --max-seconds 4 --no-realtime` | 28/28 détections, code 0 |
| `radar sim --scenario approach --lora --seconds 3` + `radar replay` | code 0 (0 détection : cible encore hors de portée à 3 s) |
| `radar run --source file --file X.cu8 --quiet` ; `radar replay X.cu8` | 10 détections chacun, code 0 |
| `radar run --tx --record --record-iq 3 --max-seconds 4` | `iq.cu8` (14,4 Mo) + `iq.cu8.json` en plus, code 0 ; `radar replay runs/<date>/iq.cu8` code 0 |
| `radar run` avec `FAKE_RTL_FAIL=nodevice` / binaire absent | message clair, code 1 |
| `radar replay runs/<date> --quiet` | mêmes détections que l'original, code 0 |
| `radar gain-scan --source sim [--save]` ; `radar gain-scan` (faux rtl) | recommande 22,9 dB dans les deux cas, code 0 |
| `radar check --source sim --seconds 3 --no-realtime` ; `radar check --seconds 3` | tons accrochés, plancher −71,4 dBc, code 0 |
| `radar calibrate --source sim --true-range 10/20 --sim-bias 4 --no-realtime` | biais +3,8 m retrouvé, écrit, code 0 |
| `radar calibrate --true-range 10 --seconds 3` (faux rtl) | échec expliqué, rien écrit, code 1 |
| `radar plot runs/<date>` ; `radar plot X.cu8 --out DIR` (extra `plot`) | 3 PNG, code 0 |
| `radar plot …` sans matplotlib | « matplotlib absent ; installer l'extra », code 2 |
| `bash -n scripts/*.sh`, `scripts/deploy_pi.sh --help` | OK |

Défauts mineurs constatés (non corrigés, aucun code modifié par la mise à jour de la doc) :

- Deux SIGINT rapprochés (double Ctrl-C, ou `timeout -s INT` qui signale le processus et son groupe)
  sur `radar tx` peuvent afficher une trace `KeyboardInterrupt` ; l'émetteur est bien arrêté.
- `radar replay … | head` affiche une trace `BrokenPipeError` quand `head` se ferme (`listen` et
  `fake` gèrent ce cas, pas `replay`) : sans conséquence, rediriger vers un fichier plutôt.
