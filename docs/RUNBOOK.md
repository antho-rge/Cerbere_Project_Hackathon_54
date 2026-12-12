# RUNBOOK — mise en route du radar sur le terrain

Reprend le §9 de `docs/SPEC.md` avec les commandes **réellement implémentées**. Chaque commande a
été exécutée dans la nuit du 12/12 **sans matériel**, avec les faux binaires (`tools/`) ou
`--source sim` ; les sorties montrées sont copiées de ces exécutions (donc le niveau direct, les
écarts de fréquence et les SNR sont ceux du **simulateur**, pas du vrai matériel). Voir la liste en
fin de document.

---

## Aide-mémoire (1 page) — les 6 commandes du matin

Sur la Pi, dans `~/radar` (toujours lancer depuis ce dossier : `radar_calib.json` y est lu et écrit).

```bash
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1      # évite que numpy sature les 4 cœurs (voir « Performance »)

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

# 5. Arrêter l'émetteur de fond (Ctrl-C/SIGINT, PAS kill tout court), vérifier qu'il est arrêté
kill -INT %1 ; pgrep -a hackrf_transfer || echo "émetteur arrêté"

# 6. Radar en service, avec émission, enregistrement, envoi au PC
scripts/radar run --tx --record --host PC_IP
```

Pas d'accord pour Δf = 1 MHz ⇒ ajouter `--profile legal` à **toutes** ces commandes.
Sur le PC, pour voir arriver les messages : `uv run radar listen --validate` (fusion arrêtée : même port 5005).

> **⚠ Arrêter l'émission avec Ctrl-C ou `kill -INT`, jamais `kill` simple (SIGTERM) ni en coupant
> la session SSH.** Vérifié cette nuit : un SIGTERM sur `radar tx` ou `radar run --tx` arrête Python
> mais **laisse `hackrf_transfer` tourner** (le HackRF continue d'émettre). En cas de doute :
> `pgrep -a hackrf_transfer` puis `pkill -INT hackrf_transfer`. Lancer les commandes longues dans
> `tmux` pour survivre à une coupure Wi-Fi.

---

## Réseau

Le PC est sur le Wi-Fi `Hackathon_54`. La Pi rejoint le même Wi-Fi, ou se branche en Ethernet direct
sur le PC (`nmcli con up pi-link` sur le PC : PC = `10.42.0.1`, voir `docs/INSTALL.md`). Dans la
suite, `PC_IP` est l'adresse du PC vue de la Pi. Le radar envoie sur le port UDP **5005** (défaut).

---

## Étape 0 — Autorisation (5 min)

Demander aux organisateurs l'accord pour émettre deux porteuses de quelques mW à **868,95 et
869,95 MHz**. Refus ⇒ ajouter `--profile legal` à **toutes** les commandes (869,73 et 869,97 MHz,
≤ 5 mW rayonnés).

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
```

(Chemins raccourcis ; avec les faux binaires, `hackrf_transfer` apparaît sous son chemin complet.)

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
- Installer ou vérifier `tmux` sur la Pi (`sudo apt-get install -y tmux`) : les commandes longues y
  survivent à une coupure SSH.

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

L'amplificateur (`-a 1`) n'est activé qu'avec `--allow-amp` : ne pas l'utiliser sans mesure au RSA.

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
élevé sans écrêtage** (écrêtage < 0,01 % et crête < −1 dBFS). Émetteur éteint, la colonne
« efficace » doit dépasser **0,5 pas** au gain retenu (sinon le bruit est sous le pas de
quantification, spec §5.7). Sortie réelle (`--source sim`, où le gain est modélisé ; le faux
`rtl_sdr` ignore `-g` et recommande donc toujours 49,6 dB) :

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
     28.0 |          72.49 |        0.0 |      9.468
      …
     49.6 |         118.85 |        0.0 |     84.088

Gain recommandé : 22.9 dB (crête -3.5 dBFS, efficace 41.27 pas, écrêtage 0.000 %)
Rappel : émetteur éteint, le bruit seul doit dépasser 0.5 pas efficace (§5.7).
Écrit dans radar_calib.json : rx_gain_db = 22.9
```

`check` affiche chaque seconde, par ton : niveau du trajet direct (dBFS), écart de fréquence
HackRF/RTL-SDR (Hz), accrochage ; puis l'écrêtage et le **plancher de détection en dBc**, avec la
portée correspondante. Code de sortie 0 si les deux tons sont accrochés et l'écrêtage < 1 %, sinon 1
avec un diagnostic. Sortie réelle (`--source sim --seconds 3 --no-realtime`) :

```text
[  1 s] ton 868.950 MHz :  -12.0 dBFS, écart  +7301.7 Hz, accroché | ton 869.950 MHz :  -12.0 dBFS, écart  +7301.7 Hz, accroché | écrêtage 0.00 % | plancher -74.3 / -72.9 dBc
[  2 s] ton 868.950 MHz :  -12.0 dBFS, écart  +7303.5 Hz, accroché | ton 869.950 MHz :  -12.0 dBFS, écart  +7303.5 Hz, accroché | écrêtage 0.00 % | plancher -71.7 / -71.7 dBc
[  3 s] ton 868.950 MHz :  -12.0 dBFS, écart  +7305.7 Hz, accroché | ton 869.950 MHz :  -12.0 dBFS, écart  +7305.7 Hz, accroché | écrêtage 0.00 % | plancher -73.0 / -73.2 dBc

Écrêtage moyen : 0.00 %
Plancher de détection (seuil 13 dB au-dessus du bruit médian de l'enveloppe) : -73.0 / -72.9 dBc par ton
Plancher retenu (ton le moins bon) : -72.9 dBc
Portée de détection pour 0.01 m² (dipôles 2,15 dBi) :
  couplage   -30 dB :   13.3 m
  couplage   -40 dB :   23.7 m
  couplage   -50 dB :   42.2 m

OK : les deux tons sont accrochés et l'écrêtage est < 1 %. Pour gagner en portée : déplacer les antennes pour faire baisser le niveau direct, puis remonter le gain.
```

Pendant `check`, déplacer les antennes pour **faire baisser le niveau direct**, relancer
`gain-scan --save`, recommencer. Objectif : plancher de détection ≤ −70 dBc. Noter l'écart de
fréquence (attendu < 20 kHz) et sa dérive en 5 min de chauffe.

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

Sortie réelle (faux `rtl_sdr`, scénario `approach` : cible à 40 m, approche à 5 m/s) :

```text
$ scripts/radar run --tx --record --host 127.0.0.1 --port 5605 --max-seconds 5
radar run : source rtl, profil wide, UDP 127.0.0.1:5605
…
02:39:55.290  ---  SNR  10.3 dB  (sous le seuil)  direct -12.0/-12.0 dBFS  δf +7305/+7305 Hz
02:39:55.546  DET  SNR  13.0 dB  Doppler   +29.1 Hz  v  -5.02 m/s  R   22.9 ± 5.4 m  signe mt  direct -12.0/-12.0 dBFS  δf +7306/+7306 Hz
02:39:56.442  DET  SNR  13.0 dB  Doppler   +28.9 Hz  v  -4.99 m/s  R    --          signe prev  direct -12.0/-12.0 dBFS  δf +7308/+7308 Hz
02:39:57.338  DET  SNR  19.0 dB  Doppler   +28.8 Hz  v  -4.96 m/s  R   16.1 ± 2.8 m  signe mt  direct -12.0/-12.0 dBFS  δf +7309/+7309 Hz
02:39:57.978  DET  SNR  21.2 dB  Doppler   +29.0 Hz  v  -5.00 m/s  R   16.2 ± 2.1 m  signe mt  direct -12.0/-12.0 dBFS  δf +7310/+7310 Hz
radar run : 36 trames, 15 détections, 5.0 s de signal en 5.6 s (×0.9 temps réel), erreurs UDP 0
radar run : enregistrement dans runs/20261212-023952
```

Lecture : `DET`/`---` ; SNR du pic ; Doppler (+ = approche) et vitesse radiale (− = approche) ;
distance ± σ (`--` = SNR d'un ton < 10 dB) ; source du signe (`mt` mesuré, `prev` repris de la trame
précédente, `default` supposé) ; niveau direct par ton ; écart de fréquence par ton.
Le bilan final (trames, détections, ratio temps réel, erreurs UDP) s'affiche à l'arrêt (Ctrl-C).
Ratio temps réel < 1 de façon durable ⇒ la Pi ne suit pas : voir « Performance ».

Rejouer un enregistrement après coup (même traitement, aussi vite que possible) :

```text
$ uv run radar replay runs/20261212-023952 --quiet
02:39:55.546  DET  SNR  13.0 dB  Doppler   +29.1 Hz  v  -5.02 m/s  R   22.9 ± 5.4 m  signe mt  direct ? dBFS  δf ? Hz
…
radar replay : 36 trames, 15 détections, 5.0 s de signal en 0.1 s (×95.2 temps réel), erreurs UDP 0
```

(Au rejeu d'un `.npz`, niveau direct et écart de fréquence ne sont pas enregistrés : `?`.) Les
mêmes options (`--v-min`, `--snr`, `--range-offset`…) permettent de rejouer avec d'autres réglages.
`replay` envoie aussi en UDP (port 5005 par défaut) : utiliser `--port` pour ne pas polluer la fusion.

---

## Étape 6 — Calibration de la distance (10 min)

L'émetteur doit tourner (`calibrate` n'a pas d'option `--tx`) : `scripts/radar tx &` si besoin.

```bash
scripts/radar tx &
scripts/radar calibrate --true-range 10     # une personne à 10 m agite la plaque d'avant en arrière
scripts/radar calibrate --true-range 20     # contrôle : le décalage trouvé doit être voisin (± 2 m)
kill -INT %1
```

Mesure 20 s (`--seconds`), garde les trames avec distance (vitesse ≥ `--v-min`, défaut 0,5 m/s pour
calibrate), prend la **médiane** (au moins 20 trames, sinon échec expliqué et rien n'est écrit), et
**ajoute** `true_range − médiane` au `range_offset_m` existant dans `radar_calib.json`.
Sortie réelle (`--source sim --no-realtime --sim-bias 4` : biais simulé de +4 m, dans un dossier
temporaire) :

```text
$ radar calibrate --source sim --true-range 10 --sim-bias 4 --no-realtime
Calibration : plaque à 10 m, mesure pendant 20 s (v_min 0.5 m/s, décalage actuel +0.00 m)…
153 trames avec distance sur 153 : médiane 13.80 m, écart-type 2.15 m
Biais mesuré : +3.80 m → range_offset_m = -3.80 m (ancien +0.00 m), écrit dans radar_calib.json

$ radar calibrate --source sim --true-range 20 --sim-bias 4 --no-realtime
Calibration : plaque à 20 m, mesure pendant 20 s (v_min 0.5 m/s, décalage actuel -3.79 m)…
153 trames avec distance sur 153 : médiane 19.90 m, écart-type 4.29 m
Biais mesuré : -0.10 m → range_offset_m = -3.70 m (ancien -3.79 m), écrit dans radar_calib.json
Attention : dispersion élevée ; refaire la mesure plus près ou avec une plaque plus grande.

$ cat radar_calib.json
{
  "rx_gain_db": 22.9,
  "range_offset_m": -3.699
}
```

Cas d'échec réel (cible qui ne reste pas à distance fixe, 3 s seulement) — code de sortie 1 :

```text
ÉCHEC : seulement 2 trame(s) avec distance sur 20 (il en faut au moins 20). Rien n'est écrit. Vérifier que la plaque bouge assez vite (au moins 0.5 m/s), qu'elle est assez grande et proche, que `radar check` passe, ou allonger --seconds.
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
la polarisation des antennes. Copier l'enregistrement sur le PC ensuite :
`rsync -az pi@radar-pi.local:radar/runs/ ~/hackdrone/radar/runs/`.

---

## Si ça rate

| Symptôme | Cause probable | Action |
|---|---|---|
| `No HackRF boards found` / `aucun HackRF détecté` | USB, alimentation | changer de port, `lsusb`, `hackrf_info`, relancer `pi_setup.sh` |
| `radar run : rtl_sdr s'est arrêté (code 1)` / `No supported devices found` | USB, pilote DVB chargé | `lsusb`, `sudo rmmod dvb_usb_rtl28xxu`, `rtl_test -t`, relancer `pi_setup.sh` |
| `binaire introuvable : 'rtl_sdr'` | paquet absent | `sudo apt-get install -y rtl-sdr hackrf` (ou `pi_setup.sh`) |
| `radar run --tx` sans HackRF : trace Python `RuntimeError: aucun HackRF détecté…` | HackRF absent (le message est le bon, l'affichage est brut) | vérifier le HackRF, ou lancer `run` sans `--tx` |
| HackRF « occupé » / émission qui continue après l'arrêt | un `hackrf_transfer` resté en vie (SIGTERM, SSH coupé) | `pgrep -a hackrf_transfer`, `pkill -INT hackrf_transfer` |
| `check` : tons non accrochés | HackRF n'émet pas, mauvaises fréquences, gain trop faible | vérifier `radar tx` (tourne-t-il ?), même `--profile` partout, monter `--rx-gain`, regarder le spectre au RSA |
| Écrêtage > 1 % (`raison clipping`) | fuite directe trop forte | éloigner / réorienter les antennes, `gain-scan --save` ou baisser `--rx-gain` / `--tx-gain` |
| Plancher > −60 dBc | bruit d'amplitude, vibrations, alimentation | fixer câbles et antennes, passer sur batterie, éloigner les gens |
| Détections permanentes sans drone | piétons, végétation, 50 Hz | `--v-min 3`, dégager la zone, orienter vers le ciel (`--notch` n'existe pas encore : bonus B3) |
| Lignes `---` avec `slow_clutter` | cible lente très forte (piéton proche) | normal ; dégager l'axe |
| Rien de détecté en vol | écho trop faible | brin de 16,5 cm sous le drone, changer de polarisation, drone plus gros (Tundra), améliorer l'isolation |
| Distance fausse d'une valeur constante | fouillis fixe | refaire `calibrate` (ou `--range-offset`) |
| Distance `--` / `null`, Doppler correct | SNR < 10 dB sur un ton | normal ; rapprocher la cible |
| Signe du Doppler faux | `signe default` | ne se fier qu'à `mt` ; prévenir la fusion que la vitesse est peu fiable sans distance |
| Ratio temps réel < 1, pertes d'échantillons | Pi surchargée | `export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`, `--quiet`, fermer le reste ; en dernier recours tout passer sur le PC |
| Rien n'arrive sur le PC | adresse ou réseau | `ping PC_IP`, vérifier `--host`, `radar listen` sur le PC ; `erreurs UDP` dans le bilan de `run` |
| `radar_calib.json` ignoré | lancé depuis un autre dossier | toujours lancer depuis `~/radar` |

---

## Performance (mesuré sur le PC, à confirmer sur la Pi)

Le numpy de PyPI (OpenBLAS) parallélise certaines opérations sur tous les cœurs, ce qui **ralentit**
le radar et chargerait toute la Pi. Rejeu d'un fichier de 5 s sur le PC :

| Réglage | Durée | Ratio temps réel |
|---|---|---|
| défaut (threads numpy) | 1,5 s (454 % CPU) | ×3,4 |
| `OMP_NUM_THREADS=1` | 0,5 s | ×9,1 |

D'où `export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1` dans l'aide-mémoire (sans effet sur les
résultats). Le `python3-numpy` de Debian peut se comporter autrement : regarder le ratio temps réel
dans le bilan de `radar run` et `top`. La spec attend < 50 % d'un cœur sur la Pi : **jamais mesuré**.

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
10. Parasites à 50 / 100 Hz sur alimentation secteur (8,6 et 17 m/s à 869 MHz).
11. Effet réel de `-g` sur le RTL-SDR : `gain-scan` n'a été vérifié qu'avec un modèle de gain simulé
    (le faux `rtl_sdr` ignore `-g`).
12. `deploy_pi.sh`, `pi_setup.sh`, le lien `pi-link`, la synchronisation d'heure par SSH.

---

## Commandes vérifiées cette nuit (12/12, sans matériel)

Environnement : `RADAR_RTL_SDR_BIN=$PWD/tools/fake_rtl_sdr.py RADAR_HACKRF_BIN=$PWD/tools/fake_hackrf_transfer.py FAKE_RTL_FAST=1`, port 5605, essais `gain-scan --save`/`calibrate` dans un dossier temporaire.

| Commande | Résultat |
|---|---|
| `uv run radar --help`, `scripts/radar --help` | 12 sous-commandes, code 0 |
| `radar budget`, `radar budget --profile legal --floor -72 --rcs 0.03` | tableaux de portée, code 0 |
| `radar listen --port 5605 --timeout 6 --validate` + `radar fake --scenario flyby --port 5605 --no-realtime` | 145 messages, 0 invalide, code 0 |
| `radar sim --scenario approach --seconds 5 --out X.cu8` | 12 000 000 échantillons + `X.cu8.json`, code 0 |
| `radar txgen --out X.cs8` | 655 360 échantillons, commande `hackrf_transfer` affichée, code 0 |
| `radar tx --file X.cs8 --duration 2` ; `scripts/radar tx` + SIGINT | « émission arrêtée », code 0 |
| `radar tx` avec `FAKE_HACKRF_FAIL=noboard` | message « No HackRF boards found », code 1 |
| `radar run --source sim --scenario approach --max-seconds 4` | 28 trames, 3 détections (+29 Hz, −5 m/s), code 0 |
| `radar run --tx --max-seconds 5 --record --runs-dir …` | 36 trames, 15 détections, `config.json` + `detections.jsonl` + `slow_000.npz`, code 0 |
| `radar run --tx --mirror 127.0.0.1:5605 --port 5606` | messages reçus sur le miroir, code 0 |
| `radar run --profile legal --v-min 1 --max-seconds 3` | détections, code 0 |
| `radar run --source file --file X.cu8 --quiet` | 11 détections, code 0 |
| `radar run --tx --record --record-iq 3 --max-seconds 4` | `iq.cu8` (14,4 Mo) + `iq.cu8.json` en plus, code 0 ; `radar replay runs/<date>/iq.cu8` code 0 |
| `radar txgen --profile legal` ; `radar tx --config c.json` (`{"tx_vga_gain_db": 26}`) | tons 869,73/869,97 MHz ; commande avec `-x 26` |
| `scripts/radar tx &` puis `kill -INT %1` (shell avec contrôle de tâches) | « émission arrêtée », code 0, plus de `hackrf_transfer` |
| `scripts/radar tx &` puis `kill` (SIGTERM) | **bug** : `hackrf_transfer` reste en vie (voir avertissement en tête) |
| `radar run` avec `FAKE_RTL_FAIL=nodevice` / binaire absent | message clair, code 1 |
| `radar run --tx` + SIGINT (`timeout -s INT`) | bilan « interrompu », processus arrêtés |
| `radar replay runs/<date>` ; `radar replay X.cu8` | mêmes détections que l'original, code 0 |
| `radar gain-scan --source sim [--save]` ; `radar gain-scan` (faux rtl_sdr) | recommande 22,9 dB (sim) / 49,6 dB (faux rtl), code 0 |
| `radar check --source sim --seconds 3 --no-realtime` ; `radar check --seconds 3` | tons accrochés, plancher −72,9 dBc, code 0 |
| `radar calibrate --source sim --true-range 10/20 --sim-bias 4 --no-realtime` | biais +3,8 m retrouvé, écrit, code 0 |
| `radar calibrate --true-range 10 --seconds 3` (faux rtl, cible mobile) | échec expliqué, rien écrit, code 1 |
| `radar plot runs/…` | « sous-commande pas encore implémentée », code 2 (bonus B2 absent) |
| `bash -n scripts/*.sh`, `scripts/deploy_pi.sh --help` | OK |
