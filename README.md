# radar

Radar à onde continue deux tons autour de 869 MHz : **HackRF One** en émission, **RTL-SDR Blog V4**
en réception, les deux sur une Raspberry Pi 4. Traitement en numpy (canaux, enveloppe, Doppler, signe,
distance par différence de phase entre les deux tons), sortie **UDP JSON** vers la chaîne de fusion.

Le radar ne voit que les cibles **qui s'approchent ou s'éloignent** (vitesse radiale ≥ 2 m/s par défaut).
Un drone immobile ou qui passe de travers donne `detected:false` : c'est une limite connue, pas un bug.

- Spécification complète : [`docs/SPEC.md`](docs/SPEC.md)
- Mise en route sur le terrain, pas à pas : [`docs/RUNBOOK.md`](docs/RUNBOOK.md)
- Décisions prises pendant l'implémentation : [`docs/DECISIONS.md`](docs/DECISIONS.md)

> **Émission RF** (`radar tx`, `radar run --tx`) : accord des organisateurs requis. Sinon, ajouter
> `--profile legal` à toutes les commandes (869,73 et 869,97 MHz, ≤ 5 mW rayonnés).

---

## Installation

### Sur le PC (développement), avec uv

```bash
cd ~/hackdrone/radar
uv sync                 # crée .venv (numpy + pytest)
uv run radar --help
uv run pytest -q        # toute la suite de tests
```

Python ≥ 3.11 (`.python-version` : 3.12). Seule dépendance d'exécution : **numpy** (1.24 à 2.x).
`matplotlib` n'est nécessaire que pour `radar plot` (`uv sync --extra plot`).

### Sur la Raspberry Pi, sans uv

Le lanceur `scripts/radar` exécute le paquet directement depuis `src/` avec le `python3` du système
(et son `python3-numpy`) :

```bash
cd ~/radar
scripts/radar --help
scripts/radar run --tx --record --host PC_IP
```

`RADAR_PYTHON=/chemin/python3` permet de choisir un autre interpréteur. L'installation de la Pi
(`hackrf`, `rtl-sdr`, pilote V4, numpy hors ligne) est faite par `scripts/pi_setup.sh` : voir
[`docs/RUNBOOK.md`](docs/RUNBOOK.md), étape 1.

> **Performance** : le paquet limite lui-même numpy/OpenBLAS à **un thread** (`radar/__init__.py`,
> avant l'import de numpy) ; aucun `export OMP_NUM_THREADS=1` n'est nécessaire. Mesuré sur le PC
> (rejeu d'un `.cu8` de 5 s) : 0,2 s et 99 % d'un cœur par défaut, contre 0,4 s et 1 350 % de CPU si
> l'on force `OMP_NUM_THREADS=16`. Une valeur déjà présente dans l'environnement est respectée :
> ne pas en mettre une plus grande que 1.

### Variables d'environnement

| Variable | Rôle |
|---|---|
| `RADAR_RTL_SDR_BIN` | binaire à la place de `rtl_sdr` (ex. `$PWD/tools/fake_rtl_sdr.py`) |
| `RADAR_HACKRF_BIN` | binaire à la place de `hackrf_transfer` (ex. `$PWD/tools/fake_hackrf_transfer.py`) |
| `FAKE_RTL_FAST=1` | le faux `rtl_sdr` produit ses échantillons sans attendre le temps réel |
| `FAKE_RTL_SCENARIO` | scénario du faux `rtl_sdr` : `approach` (défaut), `recede`, `flyby`, `hover`, `empty`, `walker`, `weak`, `lora` |
| `FAKE_RTL_FAIL=nodevice` / `FAKE_HACKRF_FAIL=noboard` | simulent l'absence de la clé / du HackRF |
| `RADAR_PYTHON` | interpréteur utilisé par `scripts/radar` |

Essayer toute la chaîne **sans matériel** (aucune émission réelle) :

```bash
export RADAR_RTL_SDR_BIN=$PWD/tools/fake_rtl_sdr.py RADAR_HACKRF_BIN=$PWD/tools/fake_hackrf_transfer.py FAKE_RTL_FAST=1
uv run radar run --tx --max-seconds 5 --port 5612
```

Le faux `rtl_sdr` simule toujours deux tons (profil déduit de `-f`) et honore `-g` (même modèle de
gain que `gain-scan --source sim`) ; pour essayer le profil à trois tons, utiliser `--source sim`.

### Configuration

Ordre de priorité (le dernier gagne) : profil (`--profile wide|legal|wide3|cw`, défaut `wide`) <
`--config FICHIER.json` < `./radar_calib.json` (dans le dossier courant, écrit par `gain-scan --save`
et `calibrate`) < options de la ligne de commande (`--rx-gain`, `--tx-gain`, `--v-min`, `--snr`,
`--range-offset`, `--notch`, `--host`, `--port`, …). Toutes les sous-commandes qui traitent du signal acceptent
ces options communes (`radar <cmd> --help`).

| Profil | Tons | Δf | Portée non ambiguë |
|---|---|---|---|
| `wide` (défaut) | 868,95 et 869,95 MHz | 1 MHz | 150 m |
| `legal` | 869,73 et 869,97 MHz | 240 kHz | 625 m |
| `wide3` (bonus B4) | 868,95, 869,85 et 869,95 MHz | 1 MHz (paire extrême) | 150 m ; σ_R ≈ 9 % plus petite |
| `cw` | un seul ton | — | pas de distance |

---

## Les 12 sous-commandes

| Sous-commande | Rôle | Exemple |
|---|---|---|
| `fake` | émet des messages radar **simulés** en UDP (pour développer la fusion sans radar) | `uv run radar fake --scenario flyby --loop` |
| `listen` | écoute le port UDP, affiche les messages, `--validate` vérifie le contrat | `uv run radar listen --port 5005 --validate` |
| `budget` | bilan de liaison : portée attendue selon le couplage d'antennes, précision en distance | `uv run radar budget --floor -72 --rcs 0.03` |
| `sim` | génère un fichier IQ simulé `.cu8` (+ `.cu8.json`) | `uv run radar sim --scenario approach --seconds 5 --out /tmp/a.cu8` |
| `txgen` | fabrique le fichier d'émission `cs8` du HackRF (sans émettre) | `uv run radar txgen --out /tmp/tx.cs8` |
| `tx` | lance l'émission HackRF jusqu'à Ctrl-C (`hackrf_transfer -R`) | `scripts/radar tx --tx-gain 30` |
| `run` | chaîne temps réel : réception, traitement, sortie UDP (+ émission avec `--tx`) | `scripts/radar run --tx --record --host PC_IP` |
| `replay` | rejoue un `.cu8`, un `slow_*.npz` ou un dossier `runs/…` dans le même traitement | `uv run radar replay runs/20261212-023952 --quiet` |
| `gain-scan` | balaye les gains du RTL-SDR, recommande le plus fort sans écrêtage (`--save`) | `scripts/radar gain-scan --save` |
| `check` | « isolomètre » : niveau direct, accrochage, écrêtage, plancher de détection en dBc | `scripts/radar check --seconds 30` |
| `calibrate` | mesure le biais de distance sur une cible à distance connue → `radar_calib.json` | `scripts/radar calibrate --true-range 10` |
| `plot` | figures PNG (spectrogramme Doppler, distance/temps) d'un enregistrement ; extra `plot` | `uv run radar plot runs/20261212-023952` |

Toutes les sous-commandes sont implémentées et ont été exécutées sans matériel (liste en fin de
[`docs/RUNBOOK.md`](docs/RUNBOOK.md)). `radar plot` est la seule à demander une dépendance en plus
(`uv sync --extra plot`, sur le PC) ; sans matplotlib elle le dit et sort avec le code 2.

Options utiles de `radar run` :

| Option | Effet |
|---|---|
| `--source rtl\|sim\|file` | source IQ (défaut `rtl`) ; `--scenario` pour `sim` (dont `lora` : approche + brouilleur LoRa simulé), `--file X.cu8` pour `file` |
| `--tx` | lance aussi l'émission HackRF, arrêtée avec le radar ; si `hackrf_transfer` meurt en cours de route, le radar s'arrête (code 1) au lieu de publier des trames « non accroché » |
| `--confirm M/N` | bonus B1 : ne publie une détection que si M des N dernières trames ont un pic à ±15 Hz du même Doppler (recommandé `3/5`) ; sinon `detected:false` (« non confirmé »). Désactivé par défaut |
| `--notch 50,100` | bonus B3 : ignore les raies d'enveloppe à ±3,9 Hz de ces fréquences (parasites secteur 50/100 Hz). Option commune, désactivée par défaut |
| `--profile wide3` | bonus B4 : trois tons, distance par pente de phase pondérée (le ton du milieu n'est gardé que s'il est cohérent) |
| `--record` | enregistre temps lent + détections dans `runs/<AAAAMMJJ-HHMMSS>/` (`--runs-dir` pour un autre dossier) |
| `--record-iq S` | enregistre aussi S secondes d'IQ brut (`iq.cu8`, max 120 s) |
| `--host H --port P` | destinataire UDP (défaut `127.0.0.1:5005`) |
| `--mirror HOTE:PORT` | copie UDP supplémentaire (répétable) |
| `--quiet` | n'affiche que les lignes `DET` |
| `--max-seconds S` | s'arrête après S secondes de signal |
| `--realtime / --no-realtime` | cadence de la source `sim`/`file` |

Codes de sortie : 0 = succès (y compris arrêt par Ctrl-C, SIGTERM ou SIGHUP) ; 1 = échec (matériel
absent, émetteur mort pendant `run --tx`, `rtl_sdr` muet plus de 3 s, message invalide pour
`listen --validate`…) ; 2 = usage, fichier `--config` absent ou invalide, extra `plot` manquant.

Arrêt de l'émission : `radar tx` et `radar run --tx` arrêtent `hackrf_transfer` sur Ctrl-C, SIGTERM
(`kill`) et SIGHUP (coupure SSH) ; même après `kill -9` du radar, `hackrf_transfer` reçoit SIGTERM
(Linux, `PR_SET_PDEATHSIG`). Vérifié cette nuit avec le faux binaire pour les quatre signaux. Garder
quand même le réflexe Ctrl-C puis `pgrep -a hackrf_transfer` (ne doit rien afficher).

Réception : `rtl_sdr` est lancé avec `-g 0.1` quand le gain demandé est 0 dB (`-g 0` active l'AGC de
`rtl_sdr`) ; `gain-scan` ne recommande jamais 0 dB. Si `rtl_sdr` ne fournit plus d'échantillons
pendant 3 s (15 s avant le premier octet), `radar run` s'arrête avec « rtl_sdr ne fournit plus
d'échantillons (USB ?) ».

---

## Contrat UDP (gelé — spec §4)

JSON, **une ligne par message, un message par datagramme**, UTF-8, terminé par `\n`, vers le PC,
port **5005** (`--host`, `--port` configurables). Un message par trame, soit ≈ 7,8 par seconde, **y
compris quand rien n'est détecté** (battement de cœur).

```json
{"src":"radar","t":1765500000.15,"detected":true,"range_m":18.2,"range_sigma_m":2.5,"doppler_hz":12.4,"v_radial_mps":-2.1,"snr_db":14.0}
```

Clés, dans cet ordre exact, toujours toutes présentes, aucune autre :

| Clé | Type | Règle |
|---|---|---|
| `src` | chaîne | toujours `"radar"` |
| `t` | nombre | horodatage Unix (s) du **centre de la trame** analysée, 3 décimales |
| `detected` | booléen | cible mobile détectée dans cette trame |
| `range_m` | nombre ou `null` | distance (m, 2 décimales) ; `null` si pas d'estimation (SNR d'un ton < 10 dB, profil `cw`…) |
| `range_sigma_m` | nombre ou `null` | écart-type estimé (2 décimales) ; `null` **si et seulement si** `range_m` est `null` |
| `doppler_hz` | nombre | Doppler signé (2 décimales) ; `0.0` si `detected` est faux |
| `v_radial_mps` | nombre | `−doppler_hz·λ/2` (2 décimales) ; `0.0` si `detected` est faux |
| `snr_db` | nombre | SNR du pic (1 décimale), fourni même si `detected` est faux |

**Convention de signe** : `v_radial = dR/dt`. Une cible qui **s'approche** a un Doppler **positif**
et une vitesse radiale **négative** (5,8 Hz par m/s à 869 MHz : 5 m/s en approche ⇒
`doppler_hz ≈ +29`, `v_radial_mps ≈ −5`). Quand le signe n'a pas pu être mesuré, l'approche est
supposée (voir `sign_source` dans `detections.jsonl`).

Encodage : `json.dumps(msg, separators=(",", ":"), allow_nan=False) + "\n"` ; jamais de `NaN`,
d'`Infinity` ni de `-0.0`. Exemples de référence : `fixtures/radar_messages.jsonl`. Les informations
de debug (source du signe, SNR par ton, niveau direct, écart de fréquence) ne passent **jamais** sur
le port 5005 : elles vont sur la console et dans `runs/…/detections.jsonl`.

Vérifier ce qui arrive sur le PC (sortie réelle, `radar fake` dans un autre terminal) :

```text
$ uv run radar listen --port 5612 --timeout 6 --validate      # et : uv run radar fake --scenario flyby --port 5612 --no-realtime
radar listen : écoute sur 0.0.0.0:5612
{"src":"radar","t":1797044867.835,"detected":false,"range_m":null,"range_sigma_m":null,"doppler_hz":0.0,"v_radial_mps":0.0,"snr_db":1.7}
...
{"src":"radar","t":1797044871.681,"detected":true,"range_m":29.14,"range_sigma_m":5.63,"doppler_hz":29.29,"v_radial_mps":-5.05,"snr_db":13.3}
{"src":"radar","t":1797044871.809,"detected":true,"range_m":32.48,"range_sigma_m":5.0,"doppler_hz":28.58,"v_radial_mps":-4.93,"snr_db":13.2}
...
{"src":"radar","t":1797044878.732,"detected":true,"range_m":6.78,"range_sigma_m":0.32,"doppler_hz":-28.17,"v_radial_mps":4.86,"snr_db":37.9}
...
radar listen : 145 message(s) reçu(s), 0 invalide(s)
```

(approche : Doppler +29 Hz, vitesse −5 m/s ; éloignement : Doppler −28 Hz, vitesse +4,9 m/s.)

---

## Interface avec la chaîne fusion

Le radar est un capteur parmi d'autres de la chaîne `passive-fusion` (dépôt
`~/hackdrone/passive-fusion`, commande `pf fusion`), qui écoute le **port UDP 5005** du PC.

- **Contrat** : celui du §4 de la spec, décrit ci-dessus (8 clés, une ligne JSON par datagramme,
  `src:"radar"`). Le radar envoie un message **par trame, même sans détection** : la fusion se sert
  de ces `detected:false` comme information négative (« le radar regarde et ne voit rien »). Ne
  pas filtrer les messages non détectés côté radar.
- **Signe** : approche ⇒ `doppler_hz > 0` et `v_radial_mps < 0` (`v_radial = dR/dt`). C'est la
  même convention que `pf` côté fusion : son option **`--radar-v-sign 1` (défaut) est la bonne** ;
  `-1` ne servirait que si le radar comptait la vitesse dans l'autre sens, ce qui n'est pas le cas.
- **Compatibilité vérifiée** : l'orchestrateur a passé **176/176** messages réels produits par
  `radar run` et `radar fake` dans le décodeur de la fusion (`pf.contract.decode`) : tous acceptés.
- **Confirmation** : la fusion confirme déjà le radar (2 détections en 1 s). `--confirm 3/5` côté
  radar est donc facultatif ; il sert surtout si la console ou la fusion voient trop de fausses
  détections isolées.
- **Debug** : niveau direct, écart de fréquence, source du signe, SNR par ton ne passent jamais sur
  le port 5005 (console et `runs/…/detections.jsonl` seulement).

Côté PC, avant de lancer la fusion, on peut vérifier l'arrivée des messages avec
`uv run radar listen --validate` (même port 5005 : fusion arrêtée), ou faire tourner la fusion sur
des messages simulés sans radar : `uv run radar fake --scenario flyby --loop --host PC_IP`.

---

## Exemple de sortie console (exécution réelle)

Chaîne complète avec les faux binaires (`rtl_sdr` simulé, scénario `approach` : cible à 40 m qui
approche à 5 m/s, écho −70 dBc environ ; `hackrf_transfer` factice) :

```text
$ RADAR_RTL_SDR_BIN=$PWD/tools/fake_rtl_sdr.py RADAR_HACKRF_BIN=$PWD/tools/fake_hackrf_transfer.py FAKE_RTL_FAST=1 \
    uv run radar run --tx --max-seconds 5 --port 5612 --record
émission RF : accord des organisateurs requis
profil wide, centre HackRF 869.675000 MHz, 2000000 éch/s
  ton 868.950000 MHz (décalage -725 kHz)
  ton 869.950000 MHz (décalage +275 kHz)
gain VGA -x 30 dB, amplificateur coupé (-a 0)
radar run : source rtl, profil wide, UDP 127.0.0.1:5612
04:06:19.237  ---  SNR   6.0 dB  (sous le seuil)  direct -12.0/-12.0 dBFS  δf +7302/+7302 Hz
...
04:06:21.541  ---  SNR  12.2 dB  (sous le seuil)  direct -12.0/-12.0 dBFS  δf +7307/+7307 Hz
04:06:21.669  DET  SNR  13.0 dB  Doppler   +28.9 Hz  v  -4.98 m/s  R    --          signe default  direct -12.0/-12.0 dBFS  δf +7307/+7307 Hz
04:06:21.797  ---  SNR  11.7 dB  (sous le seuil)  direct -12.0/-12.0 dBFS  δf +7307/+7307 Hz
04:06:22.181  DET  SNR  13.5 dB  Doppler   +29.1 Hz  v  -5.01 m/s  R   23.2 ± 5.0 m  signe mt  direct -12.0/-12.0 dBFS  δf +7308/+7308 Hz
04:06:22.309  DET  SNR  14.6 dB  Doppler   +28.9 Hz  v  -4.98 m/s  R   19.4 ± 4.5 m  signe mt  direct -12.0/-12.0 dBFS  δf +7308/+7308 Hz
...
04:06:23.589  DET  SNR  20.5 dB  Doppler   +29.0 Hz  v  -4.99 m/s  R   14.0 ± 2.2 m  signe mt  direct -12.0/-12.0 dBFS  δf +7311/+7311 Hz
04:06:23.717  DET  SNR  21.5 dB  Doppler   +29.1 Hz  v  -5.02 m/s  R   13.2 ± 2.0 m  signe mt  direct -12.0/-12.0 dBFS  δf +7311/+7311 Hz
radar run : 36 trames, 14 détections, 5.0 s de signal en 4.4 s (×1.1 temps réel), erreurs UDP 0
radar run : enregistrement dans runs/20261212-040618
```

(La bannière « émission RF » et les lignes `radar run :` vont sur stderr ; les lignes de trame sur
stdout. Avec `FAKE_RTL_FAST=1` le ratio temps réel n'a pas de sens : sur le matériel il vaut ×1,0.)

Lecture d'une ligne : heure du centre de trame ; `DET` (détection) ou `---` (rien, avec la raison :
`sous le seuil`, `non accroché`, `écrêtage`, `fouillis lent`, `non confirmé` avec `--confirm`) ; SNR
du pic ; Doppler et vitesse radiale ; distance ± écart-type (`--` si indisponible) ; source du signe
(`mt` = mesuré par les deux tons, `iq`, `prev` = repris d'une mesure de moins de 1 s, `default` =
approche supposée) ; niveau du trajet direct par ton (dBFS) ; écart de fréquence HackRF/RTL-SDR
mesuré par ton. Valeurs normales et anormales : [`docs/RUNBOOK.md`](docs/RUNBOOK.md), « Que
regarder dans la console ».

Figures d'un enregistrement (PC, extra `plot`) :

```text
$ uv sync --extra plot
$ uv run radar plot runs/20261212-040618
runs/20261212-040618/figures/doppler.png
runs/20261212-040618/figures/distance.png
runs/20261212-040618/figures/snr.png
```

`doppler.png` est le spectrogramme de l'enveloppe (0–200 Hz) avec les détections marquées (rond =
approche, carré = éloignement) ; `distance.png` la distance publiée ± σ dans le temps ; `snr.png` le
SNR par trame. `radar plot fichier.cu8` retraite d'abord l'IQ brut (sans UDP) ; `--out DIR` choisit
le dossier.

---

## Arborescence

```
radar/
├── pyproject.toml, uv.lock, .python-version
├── README.md
├── src/radar/
│   ├── cli.py            # aiguilleur des 12 sous-commandes (import paresseux)
│   ├── config.py         # RadarConfig, profils, options communes, radar_calib.json
│   ├── types.py          # Detection, IQSource
│   ├── iqformat.py       # conversions cu8 / cs8
│   ├── messages.py       # contrat UDP : detection_to_message, encode, validate, UdpSender
│   ├── fake_udp.py       # radar fake
│   ├── listen.py         # radar listen
│   ├── link.py           # radar budget
│   ├── sim.py            # IQSimulator, scénarios, radar sim
│   ├── txgen.py          # tampon d'émission cs8, radar txgen
│   ├── hackrf_tx.py      # HackrfTx (sous-processus hackrf_transfer), radar tx
│   ├── channelizer.py    # découpage en canaux, suivi de fréquence par ton
│   ├── doppler.py        # détection sur l'enveloppe, Doppler, signe, distance
│   ├── sources.py        # SimSource, FileSource, RtlSdrSource (sous-processus rtl_sdr)
│   ├── pipeline.py       # radar run / radar replay
│   ├── tracker.py        # confirmation M-sur-N (--confirm, bonus B1)
│   ├── recorder.py       # enregistrement runs/<date>/
│   ├── diag.py           # radar gain-scan, radar check (L9)
│   ├── calibrate.py      # radar calibrate (L9)
│   └── plot.py           # radar plot (bonus B2)
├── tools/
│   ├── fake_hackrf_transfer.py   # faux hackrf_transfer (n'émet rien)
│   └── fake_rtl_sdr.py           # faux rtl_sdr (IQ simulé)
├── scripts/
│   ├── radar             # lanceur sans uv (Pi)
│   ├── pi_bundle.sh      # PC : prépare bundle/ (pilote V4, roues numpy aarch64)
│   ├── pi_setup.sh       # Pi : installation (sudo)
│   └── deploy_pi.sh      # PC → Pi : rsync vers ~/radar/
├── fixtures/             # messages de référence du contrat UDP
├── tests/                # un fichier par lot
├── runs/                 # enregistrements (ignoré par git)
└── docs/                 # SPEC, RUNBOOK, DECISIONS, INSTALL, PLAN-pivot
```

Un enregistrement `runs/<AAAAMMJJ-HHMMSS>/` contient `config.json`, `detections.jsonl` (une
détection complète par trame, champs de debug compris), `slow_000.npz`, `slow_001.npz`… (temps lent
à 1 kHz, un fichier par minute) et, avec `--record-iq`, `iq.cu8` + `iq.cu8.json`.

---

## Tests

```bash
uv run pytest -q                 # toute la suite
uv run pytest -q -m "not slow"   # sans les tests lents (débit, temps réel)
uv run pytest -q tests/test_messages.py tests/test_fake_udp.py   # un lot précis
```

Les tests n'utilisent ni matériel ni `sudo` : traitement sur signal simulé, contrat UDP en boucle
locale (ports éphémères), sous-processus via les faux binaires de `tools/`. Les scripts Pi sont
seulement vérifiés par `bash -n`.
