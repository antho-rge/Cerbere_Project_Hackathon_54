# Nœud SDR (RTL-SDR, rtl_tcp, HackRF, fichier, synthétique)

Le nœud que porte chaque opérateur. Il lit des échantillons I/Q, calcule le spectre, repère les rafales, donne une première étiquette (`elrs`, `crossfire`, `unknown`) et parle le protocole v1 (`docs/PROTOCOLE.md`) avec le serveur : `hello`, `ping`/`pong`, `spectrum`, `detection`, `amplitude`, `iq`, tâches `scan`/`amplitude`/`iq`. Il se reconnecte tout seul, au serveur comme à la clé.

Python 3.12, `numpy`, `scipy`, `websockets`, `pyrtlsdr` (optionnel). Tourne sur un PC portable ou un Raspberry Pi.

## En une commande, sans matériel

```bash
cd prototypes/noeud-rtlsdr
uv venv --python 3.12 && uv pip install -e '.[rtlsdr,dev]'

# terminal 1 : serveur bouchon qui parle le protocole et pilote le nœud
.venv/bin/python serveur_bouchon.py --port 8765

# terminal 2 : nœud sur le générateur synthétique (ELRS 868 + LoRaWAN parasites)
.venv/bin/python -m noeud.cli --serveur ws://127.0.0.1:8765/ws --nom Alpha --apparie n-91bc
```

Ce qu'on doit voir côté serveur bouchon (extrait réel de cette nuit) :

```
<< hello n-8988 « Alpha » kind=sdr pairedWith=n-91bc caps={"sdr": "synthetique", ...}
<< spectrum n-8988 597 points, plancher -74.8 dB, crête max-hold -43.3 dB
<< detection n-8988 elrs (saut-large) 866.175 MHz bw 6472 kHz rssi -28.9 dB snr 22.8 dB conf 0.74 canaux 5 rafale 8.96 ms période 10.24 ms
>> tâche t-2 amplitude sur 866.175 MHz, 6472 kHz
<< amplitude n-8988 12 × 20.053 ms, min -45.7 max -28.2 dB, plancher -46.1 dB
>> tâche t-3 iq sur 866.175 MHz, 2000 kHz
<< iq n-8988 seq 0 119808 éch. à 2.400 MS/s (49.9 ms, 312 Ko en base64)
>> tâche t-4 retour au balayage
=== bilan du serveur bouchon ===
  RÉSULTAT : OK, tous les types de message reçus et valides
```

Le serveur bouchon joue le cycle du protocole : `scan` → dès une `detection` à SNR ≥ 10 dB, tâche `amplitude` 4 s → tâche `iq` 2 s → retour au `scan`. `--duree 30` l'arrête et affiche le bilan (code de sortie 0 si tous les types sont reçus et valides).

Tests automatiques (27, dont un bout en bout de 14 s) :

```bash
.venv/bin/python -m pytest -q
```

## Les cinq sources

| `--source` | Quoi | Accord | Testé cette nuit |
|---|---|---|---|
| `synthetique` | bruit + ELRS EU868 (13 canaux, 100 Hz, rafales 8,77 ms, saut tous les 4 paquets, LoRa 500 kHz, évanouissement lent ±6 dB) + rafales LoRaWAN sur 868,1/868,3/868,5 MHz. `--scenario balise` pour une porteuse fixe, `calme` pour du bruit seul | oui | oui |
| `rtlsdr` | clé USB en direct via pyrtlsdr, AGC du RTL2832 coupé, gain tuner manuel | oui | chargement de librtlsdr oui, clé absente donc pas de flux réel |
| `rtltcp` | client rtl_tcp (Pi distant, `rtl_tcp` sur un PC, pilote Android « RTL-SDR driver ») | oui | oui, contre un faux serveur rtl_tcp (`python -m noeud.faux_rtl_tcp`) |
| `fichier` | rejoue un fichier `cu8` (rtl_sdr) ou `cs8` (HackRF), en boucle, cadencé temps réel ou `--rapide` | non (fréquence fixe) | oui |
| `hackrf` | `hackrf_transfer -r -` en sous-processus, cs8. Un réaccord relance le processus (environ 0,5 s) | oui | non (`hackrf_transfer` absent ici) |

Le HackRF a un vrai avantage : à 10 MS/s il voit les 863 à 870 MHz d'un coup, donc toutes les rafales ELRS. Le RTL-SDR plafonne à environ 2,4 MS/s utiles : il voit 1,9 MHz à la fois, donc le nœud balaie la bande de saut en 4 paliers de 100 ms. SoapySDR n'est pas utilisé : ses liaisons Python ne s'installent pas dans un venv uv sans recompiler, et `hackrf_transfer` suffit. Pour un balayage large très rapide (sans I/Q), `hackrf_sweep` reste la meilleure option, non branché ici.

## Traitement

```
I/Q ──► FFT 1024 pts, fenêtre de Hann, par trame de 0,43 ms
        │
        ├─► moyenne et max-hold par palier ──► grille de la bande ──► spectrum (≈512 points, 3 Hz)
        │
        ├─► canaux de 25 kHz ──► plancher adaptatif par canal
        │      (25e centile, descend vite, monte lentement, plafonné à médiane + 3 dB)
        │
        └─► masque > plancher + 8 dB ──► composantes connexes temps × fréquence = rafales
               (instant, durée, centre, largeur à −10 dB, crête, SNR)
                    │
                    ▼
            historique 3 s ──► signature
               courtes (1 à 35 ms) sur ≥ 3 canaux distincts : saut de fréquence
                  largeur ≥ 300 kHz → elrs, sinon → crossfire
               longues (> 35 ms) à fréquence fixe : unknown + hint porteuse / lorawan / fixe
```

- `detection` donne, pour un émetteur à saut, `freqHz` au centre de la bande de saut et `bwHz` sur toute son étendue. C'est voulu : la tâche `amplitude` qui suit couvre alors toute la bande de saut. Champs ajoutés (le protocole l'autorise) : `hint`, `hopping`, `channels`, `burstMs`, `periodMs`, `bursts`.
- `amplitude` : pour chaque pas `dtMs` (20 ms par défaut), la puissance **max-hold** dans la bande demandée (somme des bins de la bande, maximum sur les trames du pas). Une liaison à saut n'est jamais sur une seule fréquence : sans max-hold on mesure surtout du bruit. Si la bande dépasse ce que voit la clé, le nœud tourne d'une sous-bande à l'autre à chaque envoi, et `coveredHz` dit quelle partie a été mesurée. `noiseFloorDb` donne le plancher de la bande.
- `iq` : accord décalé de débit/4 quand c'est possible (évite la raie DC du RTL), translation numérique, filtre FIR, décimation, requantification `cu8`. Budget par seau à jetons (`--budget-iq`, 250 ko/s par défaut). À 2,4 MS/s sans décimation, cela fait un bloc de 50 ms par seconde : le flux n'est **pas** continu sur 4G, c'est un choix assumé (voir plus bas).
- `spectrum` ajoute `maxDb` (max-hold) et `rbwHz`.
- `t` et `t0` : instant du premier échantillon, horloge locale corrigée par le décalage mesuré avec `ping`/`pong` (on garde la mesure au plus court aller-retour parmi les 8 dernières).

## Demain matin avec un vrai RTL-SDR (PC portable)

```bash
brew install librtlsdr                 # déjà fait sur cette machine
rtl_test -t                            # la clé est vue ? affiche le tuner et la liste des gains
rtl_test -p                            # laisse tourner 2 à 3 min : estimation grossière du ppm
```

Choix du gain (AGC coupé, gain fixe pour que les amplitudes de tous les nœuds se comparent) :

```bash
.venv/bin/python -m noeud.diagnostic --source rtlsdr --freq 868e6 --gain 20
.venv/bin/python -m noeud.diagnostic --source rtlsdr --freq 868e6 --gain 30
.venv/bin/python -m noeud.diagnostic --source rtlsdr --freq 868e6 --gain 40
```

Règle : monter le gain tant que le plancher monte nettement avec lui (le bruit de la clé domine), s'arrêter quand il ne monte presque plus. Puis allumer la radiocommande à 2 m : la colonne « saturés % » doit rester à 0 et la crête échantillon sous −3 dBFS. Si elle sature, baisser de 6 dB. **Tous les nœuds doivent utiliser le même gain** (et idéalement le même modèle de clé) ; noter les valeurs. Prendre une valeur de la liste affichée par `rtl_test -t`.

Correction ppm : pour de la détection d'énergie sur des canaux de 500 kHz, 1 ppm = 868 Hz, donc sans importance. Elle compte pour l'I/Q. Méthode simple sur place : émettre la balise du HackRF (`../faux-drone-hackrf`) et lire l'écart de fréquence ; ou `rtl_test -p`. Passer ensuite `--ppm N`.

Lancement :

```bash
.venv/bin/python -m noeud.cli --source rtlsdr --gain 29.7 --ppm 0 \
  --serveur wss://SERVEUR/ws --nom Alpha --apparie ? --journal-rafales rafales-alpha.csv
```

`--apparie ?` demande au clavier l'identifiant du téléphone (affiché dans l'app). `--tls-non-verifie` si le serveur a un certificat auto-signé. Tout peut aussi aller dans un fichier : `--config config.exemple.toml` (les options en ligne de commande l'emportent).

Le CSV `--journal-rafales` note chaque rafale (instant, durée, fréquence, largeur, puissance, SNR). C'est lui qui servira à **caler les seuils de signature** sur la vraie radiocommande ELRS et la vraie Crossfire.

## Sur Raspberry Pi (Raspberry Pi OS 64 bits)

```bash
sudo apt update && sudo apt install -y rtl-sdr librtlsdr-dev
echo 'blacklist dvb_usb_rtl28xxu' | sudo tee /etc/modprobe.d/blacklist-rtl.conf
sudo reboot
rtl_test -t
curl -LsSf https://astral.sh/uv/install.sh | sh
cd noeud-rtlsdr && uv venv --python 3.12 && uv pip install -e '.[rtlsdr]'
.venv/bin/python -m noeud.cli --source rtlsdr --gain 29.7 --serveur wss://SERVEUR/ws --nom Bravo --apparie n-xxxx
```

Le module noyau DVB doit être écarté, sinon librtlsdr ne peut pas ouvrir la clé (librtlsdr affiche alors « detach or blacklist the kernel module »). Autre montage : le Pi ne fait que `rtl_tcp -a 0.0.0.0 -s 2400000` et le PC lance le nœud en `--source rtltcp --hote IP_DU_PI`. Clé RTL-SDR Blog V4 : non vérifié cette nuit si la version de librtlsdr de Debian la gère bien ; si `rtl_test` se plaint du tuner, installer le pilote du fabricant.

Charge CPU : non mesurée sur Pi. Sur ce Mac (Apple Silicon), le traitement d'un palier de 100 ms (240 000 échantillons) prend environ 2 ms, mesuré. Un Pi 4 devrait suivre en `scan` ; si ce n'est pas le cas, passer `palier_ms` à 200 ou `taille_fft` à 512.

## Avec un téléphone Android en rtl_tcp

1. Installer l'application « RTL-SDR driver » (Martin Marinov) et brancher la clé en OTG.
2. Le pilote démarre à la demande d'une autre application par un intent `iqsrc://`. Depuis un PC relié en USB :
   ```bash
   adb shell am start -a android.intent.action.VIEW -d "iqsrc://-a 127.0.0.1 -p 1234 -s 2400000"
   adb forward tcp:1234 tcp:1234
   .venv/bin/python -m noeud.cli --source rtltcp --hote 127.0.0.1 --port 1234 --gain 29.7 --serveur ws://...
   ```
3. Sans PC : `-a 0.0.0.0` dans l'intent et `--hote IP_DU_TELEPHONE` depuis un Pi ou un PC sur le même Wi-Fi.
4. Python directement dans Termux sur le téléphone : plausible (le pilote expose rtl_tcp en local) mais **non testé**, et numpy/scipy dans Termux demandent leurs paquets Termux. La voie « téléphone seul » est plutôt `../noeud-webusb`.

Le pilote applique les commandes rtl_tcp qu'il annonce dans `supportedTcpCommands` ; si le gain manuel n'y est pas, la clé restera en AGC et les amplitudes ne seront pas comparables. **À vérifier demain.**

## Résultat contre le serveur de l'app tactique (12 déc., 8 h 20)

Serveur lancé sans toucher à son code : `cd ../app-tactique && bun run src/server/main.ts --port 18790`. Trois nœuds synthétiques (`--id n-a001`, `n-a002`, `n-a003`) et la page `../noeud-webusb` en source simulée, plus un client `ui` espion qui lit `state`.

- `hello`, `spectrum`, `detection`, `amplitude`, `iq`, `ping`/`pong` : acceptés, aucun message refusé dans le journal du serveur.
- Cycle complet observé en 40 s : `detection` elrs → tâches `amplitude` aux trois nœuds → piste `k-2` `elrs` 866,42 MHz `confirmedBy: [n-a003, n-a002, n-a001]` → tâche `iq` au nœud le plus fort, les autres restent en `amplitude`.
- Leur serveur a ajouté un message `clock` (`offsetMs`, `delayMs`) pour connaître le décalage d'horloge de chaque nœud. Ajout additif, conforme à la règle d'évolution : les deux nœuds l'envoient maintenant après chaque `pong`, et `clockOffsetMs` passe de `null` à `0` dans `state`.
- Pas d'`estimate` dans la piste : normal, aucun téléphone n'envoyait de `pose` pendant l'essai.

Écarts à discuter avec l'équipe app (leur code n'a pas été modifié) :

1. Leur tâche `scan` est 868 MHz ± 1,2 MHz (2,4 MHz) : le nœud ne voit alors que 4 des 13 canaux ELRS. Proposer `centerHz 866500000, spanHz 7000000` : le nœud balaie la bande de saut en 4 paliers.
2. Leur tâche `amplitude` prend 2,4 MHz autour de `freqHz` de la détection, alors que `bwHz` d'une détection à saut couvre toute la bande (6,8 MHz). Le max-hold ne voit donc qu'un tiers des rafales. Soit reprendre `bwHz`, soit l'assumer.
3. La tâche `iq` change souvent de nœud (n-a001 4 blocs, n-a002 23, n-a003 16 en 40 s) : le classement au `rssiDb` instantané fluctue. Une hystérésis de 3 dB éviterait ces bascules.
4. Ils renouvellent la tâche `amplitude` toutes les 3 à 5 s avec un nouveau `taskId` : sans effet de bord côté nœud.
5. Un nœud déconnecté reste dans `state` (vu `lastSeenMs` à 65 s) : à purger côté serveur ou à griser côté carte.

## Ce qui reste à faire

- Caler les seuils et l'étiquetage sur la vraie ELRS et la vraie Crossfire avec `--journal-rafales` (la règle « largeur ≥ 300 kHz → elrs » vient de la doc ELRS : LoRa 500 kHz ; celle de Crossfire n'est pas vérifiée).
- Étalonnage `calDbm` : relier le dBFS au dBm avec un générateur ou la balise HackRF à puissance connue via atténuateurs.
- Signatures DJI, Wi-Fi, vidéo analogique : hors de portée du RTL-SDR (2,4 et 5,8 GHz) ; à faire sur HackRF ou RSA306B.
- Le flux I/Q complet ne passe pas en 4G à 2,4 MS/s (4,8 Mo/s brut, 6,4 Mo/s en base64 JSON). Le budget par défaut envoie 5 % du temps. Pour plus, décimer davantage (tâche `iq` plus étroite) ou passer en WebSocket binaire (évolution du protocole à discuter).
- Profil CPU sur Raspberry Pi.

## Sources vérifiées cette nuit

- ExpressLRS, table des domaines FHSS (EU868 : 13 canaux de 863,275 à 869,575 MHz) : https://raw.githubusercontent.com/ExpressLRS/ExpressLRS/master/src/lib/FHSS/FHSS.cpp
- ExpressLRS, cadences SX127x (LoRa 500 kHz ; 100 Hz : SF7, 8,77 ms à l'antenne, saut tous les 4 paquets) : https://raw.githubusercontent.com/ExpressLRS/ExpressLRS/master/src/src/common.cpp
- Protocole rtl_tcp (en-tête `RTL0`, commandes 0x01 à 0x0e, 5 octets big-endian) : https://raw.githubusercontent.com/osmocom/rtl-sdr/master/src/rtl_tcp.c
- Module noyau à écarter : https://raw.githubusercontent.com/osmocom/rtl-sdr/master/src/librtlsdr.c
- Pilote Android, intent `iqsrc://` : https://raw.githubusercontent.com/martinmarinov/rtl_tcp_andro-/master/README.md
- HackRF, débit minimal conseillé 8 MS/s : https://hackrf.readthedocs.io/en/latest/sampling_rate.html
