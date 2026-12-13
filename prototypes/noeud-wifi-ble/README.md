# Nœud sans SDR : Remote ID et drones Wi-Fi

Ce POC répond à la question « peut-on ajouter un nœud sans SDR, avec la seule puce Wi-Fi/Bluetooth ? ». Il capte l'identification directe à distance (Remote ID, ASTM F3411 / EN 4709-002) et les drones pilotés en Wi-Fi, puis parle le protocole v1 (`docs/PROTOCOLE.md`).

Étude complète : `docs/06-noeud-sans-sdr/index.html`.

## Phase 2 (12 décembre après-midi) : ordres, `task.mac`, jeton, démarrage hors ligne

### Ordres de la carte

Le nœud annonce dans `hello.caps.orders` les ordres que son mode sait exécuter, reçoit `order` et répond par `orderStatus` : `accepted`, puis `running` avec `progress` (0 à 1) et un résultat partiel une fois par seconde, puis `done` avec un résultat court, ou `failed` / `refused` avec une raison. Tout est passif : un ordre choisit seulement où et quoi écouter. Aucune émission, aucune désauthentification, aucune injection.

| Ordre | Paramètres | `moniteur` | `windows` | Résultat (`done`) |
|---|---|---|---|---|
| `lockChannel` | `freqHz`, `durationMs` (30 s par défaut) | arrête le saut, reste sur le canal | refusé (la carte n'est pas pilotable) | `canal`, `trames`, `emetteurs`, `niveauMaxDbm` |
| `watchBand` | `lowHz`, `highHz`, `durationMs` (15 s) | ne parcourt que les canaux de la bande | trie les points d'accès vus par `netsh` | `canauxParcourus`, `canauxOccupes`, `niveauxDbm` (`149:-54.0 157:-69.0`), `trames`, `emetteurs` |
| `followMac` | `mac` ou `trackId`, `durationMs` (30 s) | flux `amplitude` à 10 Hz de cette adresse, saut calé sur son canal (même une adresse qui n'est pas un drone connu) | compte les passages `netsh` (un point toutes les 6 s environ) | `mac`, `trames`, `niveauMedianDbm`, `niveauMaxDbm`, `canaux` |
| `identify` | `mac` ou `trackId`, `durationMs` (0 = réponse immédiate) | | | `connue`, `adresseAleatoire`, `oui`, `constructeur`, `modele`, `raison`, `uasId`, `positionAnnoncee`, `operateur`, `trames`, `types` (`donnees:46 balise:10 controle:9`), `ssid`, `canaux`, `dernierNiveauDbm`, `niveauMaxDbm`, `vuIlYaS` |

Ordres annoncés par mode : `moniteur` et `rejeu-pcap` les quatre ; `moniteur --canal-fixe` seulement `followMac` et `identify` ; `windows` et `rejeu-netsh` `watchBand`, `followMac`, `identify` ; les autres modes `identify` (ce que le nœud sait par le Remote ID). `captureIq`, `bearingSweep`, `decodeDroneId` ne sont annoncés nulle part : ce sont des ordres de SDR.

Règles :
- Un ordre qui n'est pas dans `caps.orders`, un paramètre manquant ou mal formé, une durée au-delà de 10 min : `refused` avec la raison (`ordre captureIq non pris en charge par ce nœud`, `params.mac manquant ou mal formé`).
- `lockChannel` et `watchBand` réservent la radio, `followMac` réserve la cible. Un second ordre sur la même ressource est refusé (`déjà occupé par l'ordre o-3`). `followMac` et `lockChannel` peuvent tourner ensemble.
- Un ordre finit seul à la fin de sa durée (`done`) et rend la radio : le saut normal reprend, la cible `--cible` éventuelle revient.
- `lockChannel` passe en `failed` si `iw` refuse le canal (régulation), `watchBand` si tous les canaux de la bande sont refusés.
- `trackId` : le nœud apprend la correspondance piste → adresse par les `task` qui portent `trackId` et `mac`. Sinon : `refused`, `piste m-9 inconnue du nœud : passez params.mac`.
- Un `orderId` déjà reçu est ignoré (le serveur peut renvoyer sans risque). À l'arrêt du nœud, les ordres en cours passent en `failed` (`nœud arrêté`).
- Pour `identify`, le nœud tient un annuaire de toutes les adresses émettrices vues (types de trames, SSID, canaux, niveaux), borné à 5 000 adresses (les plus anciennes partent).
- Le mode `windows` ne commande pas la carte : `watchBand` et `followMac` n'y font que trier ce que `netsh` voit. C'est grossier (un point toutes les 6 s), mais utile pour savoir si un SSID ou une bande est occupé.

### `task.mac`

Une tâche `amplitude` qui porte `mac` fait suivre cette adresse, sans `--cible` :
- `moniteur` : le flux `amplitude` à 10 Hz part sur cette adresse (même si un autre drone de la bande est plus fort), le saut se cale sur son canal ; `--cible` et `followMac` restent prioritaires.
- `windows` et autres modes : seules les `detection` de cette adresse produisent un échantillon d'`amplitude`.

### Jeton, identifiant, appariement

- `--jeton <jeton>` (ou la variable `NOEUD_JETON`) ajoute `hello.token` dans tous les modes. Sans jeton, le champ est absent.
- `hello.agentClass` vaut `pc-wifi` dans tous les modes (déjà le cas).
- `--node-id` et `--apparie` s'utilisent ensemble. La commande générée par la carte (`uv run noeud-rid --serveur ws://10.0.0.2:8780/ws --node-id sdr-0a1b --nom "Alpha SDR" --apparie p-77aa ble`) est vérifiée par un test.
- `moniteur --avec-ble` ajoute le Remote ID Bluetooth au mode moniteur (utilisé par le kit Raspberry Pi).

### Démarrage hors ligne

Cause : `uv run` crée un verrou `uv.lock` universel qui résout **tous** les extras (`bleak`, `pyobjc`, `pyserial`), donc il lui faut le réseau même quand l'environnement est prêt. Correctif : `[tool.uv] managed = false` dans `pyproject.toml`. `uv run` utilise alors le `.venv` tel quel, sans verrou ni téléchargement. Constaté sur le Mac, réseau coupé : `uv run pytest -q` et `uv run noeud-rid ...` démarrent. L'installation (`uv venv`, `uv pip install -e ".[ble]"`) demande toujours le réseau, une fois. Sans `bleak`, seuls le mode `ble` et le Bluetooth des modes `windows` et `moniteur --avec-ble` sont perdus (message `bleak absent`).

### Banc d'essai des ordres

Le serveur `app-tactique` ne relaie pas encore les ordres (un autre worker les ajoute). Pour essayer le cycle sans lui :

```sh
uv run python outils/banc_ordres.py --port 8811 --jeton essai
uv run noeud-rid --serveur ws://127.0.0.1:8811/ws --node-id n-pi-test --apparie p-1 --jeton essai rejeu-pcap vecteurs/exemple_moniteur.pcap --tours 2
```

Le banc vérifie le jeton, envoie sept ordres et une tâche `amplitude` avec `mac`, et affiche chaque `orderStatus`. Constaté le 12 décembre :

```
bilan des ordres {'o-1': 'done', 'o-2': 'done', 'o-3': 'done', 'o-4': 'refused', 'o-5': 'refused', 'o-6': 'done', 'o-7': 'done'}
flux amplitude par mac {'90:03:b7:4a:11:22': 9, '60:60:1f:12:34:56': 7}
```

`o-4` (`watchBand` pendant `lockChannel`) et `o-5` (`captureIq`) sont refusés comme prévu ; `watchBand` 5,8 GHz trouve les canaux 149 (Anafi) et 157 (DroneID) ; la tâche avec `mac` du Tello produit son flux d'amplitude ; `identify` par `trackId` retrouve le Tello.

Contre le vrai serveur (port 8798, rejeu du pcap) : `hello` accepté avec `caps.orders` et `token`, quatre pistes par MAC, deux drones annoncés, aucune `error`. Le serveur ne vérifiait pas encore le jeton et n'envoyait ni ordre ni tâche `amplitude`.

### Raspberry Pi 4

Pour le mode moniteur sans PC Linux : `prototypes/kit-raspberry/` (installation, service systemd, diagnostic, liaison par le téléphone, autonomie).

## Nœud PC Wi-Fi (agent `pc-wifi`) : ajout du 12 décembre

Un PC de l'équipe devient un agent `pc-wifi` de la carte. Deux façons de le faire tourner :

| Mode | Système | Matériel | Voit | Ne voit pas |
|---|---|---|---|---|
| `windows` | Windows 10/11 | puce Wi-Fi interne, Bluetooth interne | points d'accès de drones (Tello, Anafi, DJI Wi-Fi) par `netsh` ; Remote ID Bluetooth par `bleak` | le contenu des balises (donc pas de Remote ID Wi-Fi décodé), le NAN, les trames de données, le DroneID DJI. RSSI en %, converti en dBm, un point toutes les 6 s environ |
| `moniteur` | Linux | Alfa AWUS036AXML en mode moniteur | tout ce qui précède, plus Remote ID en balise et en NAN, DroneID DJI des anciens modèles Wi-Fi, chaque trame émise par un drone repéré avec son RSSI (10 mesures par seconde vers le serveur) | les liaisons OcuSync et O4 des DJI récents (ce n'est pas du Wi-Fi), l'ELRS, le Crossfire |
| `rejeu-pcap`, `rejeu-netsh` | tous | aucun | relit une capture ou une sortie `netsh` enregistrée | |

Point dur à connaître : **un DJI récent (Mini 3/4, Air 2S/3, Mavic 3) ne parle pas Wi-Fi**. Il n'apparaît que par son Remote ID (Bluetooth et balise Wi-Fi). Le mode moniteur sert surtout aux drones Wi-Fi (Tello, Parrot Anafi, Bebop, DJI Spark et Mavic Air première génération, jouets) et au Remote ID Wi-Fi.

### La carte : Alfa AWUS036AXML

- « AWUS036XML » n'existe pas au catalogue : c'est l'**AWUS036AXML**, Wi-Fi 6E, puce MediaTek **MT7921AUN**, pilote Linux **`mt7921u`** intégré au noyau depuis la version 5.18 ([Rokland, support Linux](https://store.rokland.com/pages/alfa-awus036axml-awus036axm-support-linux)).
- Mode moniteur : fonctionne en mode moniteur **passif**. Le mode moniteur **actif** (`iw ... monitor active`) fait planter le pilote ([openwrt/mt76 #839](https://github.com/openwrt/mt76/issues/839)). Le nœud ne l'utilise pas.
- Régression du mode moniteur sur les MT7921AU dans les noyaux 6.17 et 6.18, corrigée en 6.19.8 ([StationX](https://app.stationx.net/r/wifi-adapters-wifihack-1), [correctif mac80211](https://lkml.iu.edu/hypermail/linux/kernel/2603.3/02397.html)). Évitez les noyaux 6.17.x à 6.19.7. **Remis en question l'après-midi** : les résumés de recherche décrivent un retour arrière rétroporté en 6.17.y et 6.18.y, pages non ouvertes. Raspberry Pi OS actuel serait en 6.18. Détails et conduite à tenir dans le README du kit Raspberry Pi : on juge sur les trames reçues, pas sur la version.
- La partie Bluetooth de la carte gêne parfois le Wi-Fi. Remède rapporté : décharger `btusb` ([discussion morrownr #597](https://github.com/morrownr/USB-WiFi/discussions/597)).
- Windows : pilote constructeur en mode normal seulement. Le mode moniteur sous Windows n'est pas pris en charge de façon fiable : **non vérifié**, ne comptez pas dessus.
- Connecteurs d'antenne RP-SMA : annoncés, **non vérifiés** sur la carte de l'équipe. Regardez le connecteur avant d'acheter une antenne directive.

### Quelle voie pour le mode moniteur avec des PC Windows

| Voie | Pour | Contre | Verdict |
|---|---|---|---|
| **Clé USB Linux amorçable** (Ubuntu 24.04 ou Kali, en live) | pilote `mt7921u` déjà présent, USB natif, rien à compiler, 15 min | redémarrer le PC, rien n'est gardé sans persistance | **retenu** |
| Machine virtuelle (VirtualBox, VMware) avec passage USB | Windows reste actif | il faut un contrôleur USB 3 virtuel, des retours de carte non reconnue en VirtualBox ([forum Kali](https://forums.kali.org/t/wifi-for-alfa-network-alfa-usb-adapter-awus036axml/1804)), pertes de trames en USB virtuel | plan B |
| WSL2 + `usbipd` | Windows reste actif | le noyau WSL2 n'a **aucun pilote Wi-Fi** : il faut recompiler un noyau avec `CONFIG_MT7921U` ([guide WSL2](https://github-cdn.pages.dev/seanhungtw/usb-wifi_monitor-mode_on_WSL2), [Microsoft](https://learn.microsoft.com/en-us/windows/wsl/connect-usb)), USB/IP ajoute de la latence | à écarter en 24 h |

### Procédure 1 : Windows, sans carte spéciale

```powershell
winget install --id=astral-sh.uv -e
cd prototypes\noeud-wifi-ble
uv venv --python 3.12
uv pip install -e ".[dev,ble]"
uv run pytest -q
uv run noeud-rid --echo --serveur ws://<serveur>:8780/ws --nom "PC Windows" --apparie <nodeId du téléphone> windows
```

- Attendu sur stderr : `netsh : N points d'accès` à chaque tour, puis les `detection` (source `wifi-ap`) des drones Wi-Fi et les `remoteid` reçus en Bluetooth.
- Le nœud demande un nouveau scan à Windows (`WlanScan` de `wlanapi.dll`), attend 4 s (`--attente`), puis lit `netsh wlan show networks mode=bssid`. Sans `wlanapi`, il lit le cache de Windows.
- Windows 11 24H2 et suivants : `netsh wlan show networks` peut demander que la **localisation** soit activée (Paramètres > Confidentialité > Localisation, et autoriser les applications de bureau). Si `netsh` répond 0 réseau alors que l'icône Wi-Fi en voit, c'est la première chose à vérifier. **Non vérifié** sur un PC de l'équipe.
- Option `--source wlanapi` : lit la liste des points d'accès par l'API native, avec leurs éléments d'information. Le nœud décode alors aussi le Remote ID en balise Wi-Fi et le DroneID DJI, depuis la dernière balise ou réponse de sonde gardée par Windows. **Écrit et testé sur un tampon fabriqué, jamais lancé sur Windows.**
- `--sans-ble` coupe le Bluetooth si `bleak` pose problème.
- Pour garder une trace et la rejouer ailleurs : `netsh wlan show networks mode=bssid > tour.txt`, plusieurs fois de suite dans le même fichier, puis `uv run noeud-rid rejeu-netsh tour.txt`. Le fichier peut être en UTF-16 (PowerShell), UTF-8 ou page de code OEM.

### Procédure 2 : Linux (clé USB live) avec l'Alfa en mode moniteur

```sh
sudo apt update && sudo apt install -y iw tcpdump python3-venv
uname -r
lsusb | grep -i -E "0e8d|mediatek"
sudo modprobe mt7921u
ip -br link
IFACE=wlx00c0ca000000
sudo nmcli device set $IFACE managed no
sudo iw reg set FR
iw reg get
sudo ip link set $IFACE down
sudo iw dev $IFACE set type monitor
sudo ip link set $IFACE up
sudo iw dev $IFACE set channel 6
iw dev $IFACE info
sudo tcpdump -i $IFACE -e -c 20 type mgt subtype beacon
iw list | grep -E "5745|5765|5785|5805|5825"
```

- `uname -r` : évitez 6.17.x à 6.19.7. Ubuntu 24.04 en live fournit un noyau plus ancien, sans cette régression.
- `lsusb` : l'identifiant USB attendu pour la MT7921AU est `0e8d:7961` (à confirmer à l'écran).
- `ip -br link` donne le vrai nom de l'interface (`wlx` suivi de l'adresse MAC). Remplacez `IFACE`.
- `iw dev $IFACE info` doit afficher `type monitor`. `tcpdump` doit montrer des balises avec un champ `-NNdBm signal` : c'est le RSSI radiotap que le nœud utilise.
- La dernière ligne vérifie que les canaux 149 à 165 (5,8 GHz) ne sont pas `disabled` en régulation FR. S'ils le sont, gardez 2,4 GHz et 36-48, ou réglez `--canaux-5`. On ne fait que recevoir.
- Si la carte disparaît ou se fige : `sudo modprobe -r btusb`, débranchez et rebranchez.

Puis le nœud (Python 3.12 d'Ubuntu, `websockets` seul suffit pour ce mode) :

```sh
cd prototypes/noeud-wifi-ble
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q
sudo .venv/bin/noeud-rid --echo --serveur ws://<serveur>:8780/ws --nom "PC Alfa" --apparie <nodeId du téléphone> moniteur --interface $IFACE --enregistre capture.pcap
```

- `sudo` est nécessaire : le nœud lit les trames par un socket brut `AF_PACKET`, sans scapy ni tshark (rien à installer, et PyPI était injoignable ce matin).
- Saut de canaux : le canal 6 (canal « social » du Remote ID et du NAN) une fois sur deux, 400 ms, puis 1, 11, 149, 153, 157, 161, 165, 36, 40, 44, 48 à 250 ms chacun. Cycle complet : environ 5,5 s. Réglable par `--canaux-24`, `--canaux-5`, ou `--canal-fixe 6`.
- Toutes les 10 s, une ligne de statistiques : trames par canal, balises, trames de drones, FCS faux. Si une ligne `iw set channel N refusé` apparaît, le canal est retiré du cycle.
- `--enregistre capture.pcap` garde tout. Rejouez chez vous avec `noeud-rid rejeu-pcap capture.pcap`, ou ouvrez dans Wireshark.

### Relèvement avec une antenne directive

La chaîne existe déjà dans l'app : le serveur relaie chaque `amplitude` d'un nœud en `feed` vers son téléphone apparié. Le téléphone en tire le niveau, l'associe à son azimut de boussole et, dans le dialogue « Relèvement », trouve le maximum pendant un tour sur soi-même, puis envoie `bearing` (`method: "sweep"`). Le serveur croise les relèvements dans la fusion.

Ce que fait le nœud pour l'alimenter :
1. Il garde, pour chaque adresse MAC de drone repérée, le RSSI de **chaque** trame qu'elle émet (balises, données, RTS, BlockAck). Une trame de contrôle sans adresse d'émetteur (ACK, CTS) est ignorée.
2. Il envoie des `amplitude` à 10 échantillons par seconde (`dtMs: 100`, un message toutes les 500 ms). Chaque case garde la trame la plus forte, une case vide reprend la valeur précédente pendant 300 ms, puis le plancher (-97 dBm). Champs en plus : `noiseFloorDb`, `mac`, `source: "wifi-frame"`.
3. Cible : `--cible <MAC>` force l'adresse et fait envoyer le flux en continu. Sans `--cible`, le flux ne part que pendant une tâche `amplitude` du serveur, sur le drone le plus fort de la bande demandée.
4. Pendant ce suivi, le saut de canaux se cale sur le canal de la cible et ne repasse sur le 6 qu'une fois sur 8.

Sur le terrain :
1. Fixez le téléphone sur l'antenne directive, haut du téléphone dans l'axe de l'antenne.
2. Lancez le nœud avec `--apparie <nodeId du téléphone> --antenne-directive --gain-dbi <gain> --ouverture-deg <ouverture>` et `moniteur --cible <MAC du drone>`. La MAC est dans le journal de la carte (« Wi-Fi : Anafi (90:03:b7:...) »).
3. Sur le téléphone, ouvrez « Relèvement », tournez lentement sur vous-même en 20 s, envoyez.

Constat en rejeu : l'exemple simule un tour d'antenne en 20 s avec un Anafi à 120°. Le maximum du flux, lissé sur 1 s, tombe à moins de 25° de 120° (test `test_replayed_example_gives_bearing_feed_peaking_at_drone_azimuth`).

`task.mac` est maintenant lu (voir « Phase 2 ») : une tâche `amplitude` qui porte une adresse fait suivre cette adresse. Sans `mac`, le nœud prend le drone le plus fort de la bande. Constaté le 12 décembre midi : le serveur n'envoyait encore que des tâches `scan` au nœud.

### DroneID DJI dans les balises Wi-Fi

Ancien système DJI (2017) des modèles à liaison Wi-Fi (Mavic Pro en mode Wi-Fi, Spark, Mavic Air). Format repris de la définition Kaitai de Kismet, publiée en figure 16 du livre blanc de Department 13 ([« Anatomy of DJI's Drone ID Implementation »](https://petapixel.com/assets/uploads/2022/08/Anatomy-of-DJI-Drone-ID-Implementation1.pdf), pages 12-13) :

| Octets | Champ |
|---|---|
| élément 221, OUI `26:37:12` | |
| 1 + 1 + 1 | `vendor_type`, `unk1`, `unk2` |
| 1 | sous-commande, 16 (0x10) = Flight Reg Info, seule décodée |
| 1, 2 (LE), 2 | version, numéro de séquence, état (bits : altitude valide, GPS valide, en vol, moteurs, ...) |
| 16 | numéro de série ASCII |
| 4 + 4 (LE signés) | longitude, latitude : valeur / 174533,0 = degrés (radians × 10⁷) |
| 2 × 8 | altitude, hauteur, vitesses nord/est/haut, tangage, roulis, lacet |
| 4 + 4 | longitude, latitude du point de départ |
| 1, 1, 20 | type de produit, longueur et UUID |

Le nœud envoie une `detection` (source `remoteid`, transport `dji-wifi`) et un `remoteid` : position du drone, point de départ en `pilot` (`source: "takeoff"`). Hors du document : les unités de l'altitude, de la hauteur et des vitesses. Je ne les ai pas devinées : elles partent brutes (`djiAltitudeRaw`, `djiHeightRaw`), sans vitesse. Le livre blanc note que les paquets sont tronqués à 76 octets ; l'UUID peut donc manquer. L'OUI `26:37:12` vient de la constante Kismet (305604096) : **jamais vu sur une vraie trame**. Les octets `vendor_type`, `unk1`, `unk2` de nos exemples sont arbitraires.

### Fichiers d'exemple et rejeu

```sh
uv run noeud-rid exemples
uv run noeud-rid rejeu-pcap vecteurs/exemple_moniteur.pcap --vitesse 0
uv run noeud-rid --serveur ws://localhost:8794/ws --position rejeu-pcap vecteurs/exemple_moniteur.pcap --cible 90:03:b7:4a:11:22
uv run noeud-rid --serveur ws://localhost:8794/ws --position rejeu-netsh vecteurs/exemple_netsh_fr.txt
```

- `vecteurs/exemple_moniteur.pcap` (fabriqué par `noeud/exemples.py`, 2 207 trames, 20 s, radiotap) : balises d'un Tello (canal 6), d'un Anafi (canal 149), d'une Livebox (à ignorer), Remote ID en balise et en NAN (canal 6), DroneID DJI d'un « Mavic-Air » (canal 157), trames de données et RTS de l'Anafi vers le téléphone du pilote, avec un RSSI qui suit un tour d'antenne directive.
- `vecteurs/exemple_netsh_fr.txt`, `exemple_netsh_en.txt` : trois tours de `netsh` chacun, avec un réseau caché d'OUI DJI.
- `--vitesse 1` rejoue en temps réel (nécessaire pour le flux d'amplitude), `0` au plus vite. Le pcap et le pcapng sont lus (radiotap, type de lien 127, ou 802.11 brut, 105).

### Essai de bout en bout du 12 décembre (constaté)

Serveur `app-tactique` lancé sur le port 8794, un écran `ui` d'observation branché, puis les deux rejeux. Résultat lu dans `state` :
- nœud `n-pcwifi`, `agentClass: "pc-wifi"`, `radios: ["wifi", "wifi-monitor"]` ;
- pistes par MAC : Tello `m-1`, Anafi `m-2` (source `wifi-ap`), Remote ID `1581F5FJD239C00DW22E` `m-3`, DroneID `08QDE6P0012345` `m-4` ;
- `state.announced` : les deux drones qui s'annoncent, avec position et pilote ;
- 43 `feed` du nœud reçus par l'écran pendant les 20 s (5 échantillons à 100 ms chacun) ;
- second nœud `n-pcwin` en rejeu netsh : les pistes Tello et Anafi passent à `confirmed` (vues par deux nœuds), un réseau caché d'OUI DJI ouvre une piste `candidate` ;
- aucune `error` du serveur. Serveur arrêté ensuite.

### Ce qui n'a pas été essayé sur du matériel

- Rien du mode `windows` n'a tourné sur Windows : ni `netsh` réel, ni `WlanScan`, ni `--source wlanapi`, ni `bleak`. L'analyse `netsh` est testée sur des sorties écrites d'après le format connu (anglais) et sur leur traduction française. **Les libellés français réels n'ont pas été vus** : le parseur ne s'appuie que sur `SSID n`, `BSSID n`, `Signal`, `Canal/Channel`, `Bande/Band`, qui sont stables.
- Rien du mode `moniteur` n'a tourné : ni la carte Alfa, ni `iw`, ni le socket `AF_PACKET` (le Mac n'a pas `AF_PACKET`).
- Le DroneID DJI n'a jamais été vu sur une vraie trame.
- Le relèvement n'a été essayé qu'en rejeu, avec un diagramme d'antenne simulé.

### Essais à faire en premier sur place (dans cet ordre)

| # | Essai | Durée | Attendu | Décision |
|---|---|---|---|---|
| 1 | PC Windows : `netsh wlan show networks mode=bssid` à la main, puis `noeud-rid --echo windows --tours 2 --sans-ble` | 5 min | les réseaux voisins, `netsh : N points d'accès` avec N > 0 | si N = 0 : activer la localisation Windows |
| 2 | Tello ou Anafi allumé à 5 m, mode `windows` | 5 min | une `detection` `wifi-ap` avec `vendor` | sinon : noter le SSID et l'OUI vus, compléter `drones_wifi.py` |
| 3 | Clé Ubuntu 24.04 live, commandes de la procédure 2 jusqu'à `tcpdump` | 20 min | `type monitor`, balises avec `dBm signal` | si la carte n'est pas vue : autre port USB, `modprobe -r btusb`, noyau |
| 4 | `noeud-rid --echo moniteur --interface $IFACE --duree 60 --enregistre essai.pcap` | 2 min | statistiques avec des trames sur 6, 1, 11 et 149+ | si un canal est refusé : régulation |
| 5 | Drone conforme Remote ID (DJI C1/C2) en vol, mode moniteur | 10 min | `remoteid` transport `wifi-beacon` ou `wifi-nan` | si seul le BLE sort : garder le BLE |
| 6 | Anafi ou Tello en vol vidéo, `--cible <MAC> --canal-fixe <canal>` | 5 min | `amplitude` à 10 Hz, RSSI qui varie quand on masque l'antenne | base du relèvement |
| 7 | Antenne directive + téléphone fixé dessus, dialogue « Relèvement » | 10 min | relèvement à moins de 20° de la vraie direction | sinon : allonger le tour, `--canal-fixe` |
| 8 | Windows, `windows --source wlanapi` avec le drone Remote ID | 5 min | `remoteid` `wifi-beacon` sans carte spéciale | si oui : tous les PC Windows décodent le Remote ID Wi-Fi |

### Nouveaux fichiers

| Fichier | Rôle |
|---|---|
| `noeud/netsh.py` | analyse de `netsh wlan show networks mode=bssid` (fr, en, de, es), décodage console, découpe en tours |
| `noeud/wlanapi.py` | `WlanScan` et `WlanGetNetworkBssList` par ctypes (Windows) |
| `noeud/radiotap.py` | en-tête radiotap : canal, RSSI dBm, FCS, mots de présence étendus |
| `noeud/ieee80211.py` | en-tête 802.11 : type, émetteur, BSSID ; fabrication de trames d'essai |
| `noeud/moniteur.py` | analyseur de trames du mode moniteur |
| `noeud/pisteur.py` | RSSI par MAC, choix de la cible, flux `amplitude` à 10 Hz |
| `noeud/sauts.py` | plan de saut de canaux et verrouillage sur la cible |
| `noeud/pcap.py` | lecture pcap et pcapng, écriture pcap |
| `noeud/pc.py` | boucles `windows`, `moniteur`, `rejeu-pcap`, `rejeu-netsh` |
| `noeud/exemples.py` | fabrique les fichiers d'exemple |
| `remoteid/dji_wifi.py` | DroneID DJI des balises Wi-Fi (Flight Reg Info) |
| `tests/test_pc_wifi.py` | 24 tests |
| `noeud/ordres.py` | ordres : validation, réservation de la radio et de la cible, durée, états, résultats |
| `noeud/annuaire.py` | annuaire des adresses vues (pour `identify`), borné |
| `outils/banc_ordres.py` | faux serveur qui envoie des ordres et note les `orderStatus` |
| `tests/test_ordres.py` | 25 tests : cycle complet de chaque ordre, refus, fin par durée, échec sur canal refusé, `task.mac`, ligne de commande |

## Ce qui est livré (nuit du 11 au 12)

| Brique | Chemin | État |
|---|---|---|
| Décodeur Remote ID (Basic ID, Location/Vector, Self ID, System, Operator ID, Auth, pack) | `remoteid/astm.py` | testé sur vecteurs |
| Encodeur Remote ID (pour la simulation et la balise de test) | `remoteid/encode.py` | reproduit les vecteurs à l'octet près |
| Transports : service data BLE 0xFFFA, balise Wi-Fi (OUI FA:0B:BC), trame NAN | `remoteid/transports.py` | testé sur vecteurs |
| Nœud : agrégation par émetteur, `hello`, `detection`, `remoteid`, `pose`, réponse aux tâches `amplitude` | `noeud/` | testé, essayé contre `app-tactique` |
| Récepteur BLE PC (`bleak`) | `noeud/ble.py` | écrit, **non essayé** (bleak non installable cette nuit, réseau coupé) |
| Scan Wi-Fi macOS (CoreWLAN) | `noeud/wifi_macos.py` | écrit, **non essayé** (pyobjc non installable cette nuit) |
| Micrologiciel ESP32 récepteur (Wi-Fi en promiscuité + BLE, JSON série) | `esp32/rid_scanner/` | **compilé** pour ESP32-C3 et ESP32-S3, non flashé |
| Pont série vers WebSocket | `noeud/pont_serie.py` (`noeud-rid serie`) | testé en rejeu de fichier |
| Balise de test ESP32 (émetteur BLE Remote ID piloté par le PC) | `esp32/rid_balise_test/` + `noeud-rid balise` | **compilé** C3 et S3, non flashé |
| Page d'essai Web Bluetooth (`requestLEScan`) | `web/index.html` | décodeur JS vérifié sous Node, non essayé sur téléphone |
| Vecteurs de référence | `vecteurs/vectors.json` (produits par `gen_vectors.c` avec opendroneid-core-c), `vecteurs/esp32_exemple.jsonl` | |

## Installation (une fois)

```sh
cd prototypes/noeud-wifi-ble
uv venv --python 3.12
uv pip install -e '.[dev,ble,serie]'
uv pip install -e '.[macos]'
uv run pytest -q
```

La dernière ligne doit afficher `83 passed`. Une fois installé, `uv run` marche sans réseau. Sur Linux et Windows, sautez `.[macos]`.

## Procédure pour ce matin

1. **Sans aucun matériel, vérifier la chaîne.**
   ```sh
   uv run noeud-rid simule --duree 10 --usurpation
   ```
   Vous voyez des lignes JSON : `hello`, `pose`, puis des `detection` et des `remoteid` pour trois drones simulés. Le premier est en BLE et tourne autour du pilote. Le deuxième émet en Wi-Fi beacon. Le troisième annonce une position décalée de 850 m de sa vraie place : c'est le cas d'usurpation. S'y ajoute un Tello simulé, vu comme point d'accès.

2. **Brancher sur le serveur de l'équipe.**
   ```sh
   cd ../app-tactique && bun run dev
   cd ../noeud-wifi-ble && uv run noeud-rid --serveur ws://localhost:8780/ws simule
   ```
   Le nœud apparaît avec `kind: "sdr"` et `agentClass: "pc-wifi"`. Le serveur accepte désormais `remoteid` et ouvre une piste par adresse MAC.

3. **Avec un drone conforme (DJI C1/C2, Parrot Anafi récent), en BLE depuis le PC.**
   ```sh
   uv run noeud-rid --echo --serveur ws://<serveur>/ws --apparie <nodeId du téléphone> ble
   ```
   Sur macOS, autorisez le Terminal dans Réglages > Confidentialité > Bluetooth. Attendu : `remoteid` avec `drone.lat/lon` et `pilot.lat/lon`. En parallèle, installez l'app OpenDroneID OSM ou Drone Scanner sur un Android comme témoin.

4. **Même drone, en Wi-Fi (macOS).**
   ```sh
   uv run noeud-rid --echo wifi --periode 5
   ```
   Depuis macOS 14, SSID et BSSID ne remontent qu'avec la permission de localisation. Si le journal affiche « N sans BSSID », ouvrez Réglages > Confidentialité > Service de localisation et autorisez le Terminal ou Python. Si rien n'y fait, passez à l'ESP32. Les DJI récents émettent en balise Wi-Fi avec un SSID `RID-<numéro de série>`.

5. **ESP32-C3 ou S3 comme capteur (recommandé, 5 à 10 €).**
   ```sh
   arduino-cli compile --fqbn esp32:esp32:esp32c3 esp32/rid_scanner
   arduino-cli upload  --fqbn esp32:esp32:esp32c3 -p /dev/cu.usbmodemXXXX esp32/rid_scanner
   uv run noeud-rid --serveur ws://<serveur>/ws serie --port /dev/cu.usbmodemXXXX
   ```
   Pour un S3, remplacez la carte par `esp32:esp32:esp32s3`. Sur C3, le binaire occupe 92 % de la flash. S'il ne rentre plus, ajoutez `--board-options PartitionScheme=huge_app`. Sur un C3 SuperMini, activez « USB CDC On Boot » (`--board-options CDCOnBoot=cdc`) pour voir le port série.

6. **Cible de test sans drone conforme.**
   ```sh
   arduino-cli upload --fqbn esp32:esp32:esp32c3 -p /dev/cu.usbmodemYYYY esp32/rid_balise_test
   uv run noeud-rid --lat 48.6921 --lon 6.1844 balise --port /dev/cu.usbmodemYYYY
   uv run noeud-rid --lat 48.6921 --lon 6.1844 balise --port /dev/cu.usbmodemYYYY --decalage-nord 600
   ```
   La première commande annonce la vraie position, la seconde une position 600 m plus au nord : c'est le test d'usurpation. Le numéro de série annoncé est `TEST54HACKATHON00001`. Solution plus complète : [ArduRemoteID](https://github.com/ArduPilot/ArduRemoteID), émetteur officiel ArduPilot pour ESP32-S3/C3, qui émet aussi en Wi-Fi.

   **Mise en garde légale.** Diffuser une fausse identification de drone peut tromper les forces de l'ordre et les autres récepteurs alentour. Faites-le uniquement sur la zone d'essai autorisée, pendant les tests. Utilisez le numéro de série de test, gardez la puissance par défaut et coupez la balise après. Ne copiez jamais le numéro d'un vrai drone.

7. **Web Bluetooth sur téléphone (démo seulement).**
   Ouvrez `chrome://flags/#enable-experimental-web-platform-features` sur Chrome Android, mettez-le sur Enabled et relancez Chrome. Servez la page en HTTPS : par exemple, copiez `web/index.html` dans le dossier public de l'app, ou utilisez le tunnel d'`app-tactique`. Ensuite, touchez « Lancer le scan ». Le scan ne voit que le BLE legacy, jamais le Wi-Fi.

## Messages envoyés au serveur

Rien n'est renommé. Le nœud utilise les types existants et ajoute des champs, plus un nouveau type.

- `hello` : `kind: "sdr"` (le serveur refuse les `kind` inconnus), `agentClass: "pc-wifi"`, `caps.sdr: "none"`, `caps.iq: false`, `caps.maxRateHz: 20000000` (un canal Wi-Fi), `caps.radios`, `caps.remoteId: true`, `caps.calDbm: 0` (les `rssiDb` sont donc des dBm), `caps.antenna` avec `--antenne-directive`.
- `detection` : `signature` reste dans la liste figée.
  - Remote ID en BLE : `"unknown"`. Remote ID en Wi-Fi : `"wifi"`.
  - Point d'accès de drone, trame d'un drone, DroneID DJI : `"wifi"` (le serveur ne confie de tâche à un `pc-wifi` que sur une piste `wifi` ; la marque va dans `vendor`).
  - Champs ajoutés : `source` (`remoteid` ou `wifi-ap`), `transport` (`ble4`, `ble5lr`, `wifi-beacon`, `wifi-nan`), `mac`, `uasId`. Pour un point d'accès : `ssid`, `vendor`, `model`, `reason`.
  - `freqHz` : 2440 MHz et `bwHz` 80 MHz pour le BLE (canal d'annonce inconnu), fréquence du canal et 20 MHz pour le Wi-Fi.
  - `snrDb` = RSSI + 97 dB.
  - Au plus une `detection` par émetteur et par seconde.
- `amplitude` : envoyée seulement pendant une tâche `amplitude` du serveur, un échantillon (`dtMs: 1000`) par `detection` sur la fréquence demandée.
- `pose` : seulement avec `--position` (PC fixe) ou en simulation. Sinon, liez le nœud au téléphone de l'opérateur avec `--apparie`.

### Nouveau message `remoteid`

```json
{"type":"remoteid","nodeId":"n-3e45","t":1765500000200,"transport":"ble4","mac":"60:60:1f:aa:bb:01","rssiDb":-71.0,
 "uasId":"1581F5FJD239C00DW22E","idType":"serial","uaType":2,
 "drone":{"lat":48.6923698,"lon":6.184945,"altGeoM":330.0,"altBaroM":280.0,"heightM":80.0,"heightRef":"takeoff",
          "speedMs":10.5,"vSpeedMs":0.0,"trackDeg":90.0,"status":2,"tsS":703.0},
 "pilot":{"lat":48.691,"lon":6.183,"altGeoM":250.0,"source":"live"},
 "operatorId":"FRAabcdefgh12345","selfId":"Essai","eu":{"category":1,"class":2}}
```

- Il est envoyé quand un message Location arrive, au plus deux fois par seconde et par émetteur.
- `drone` vaut `null` tant qu'aucun Location n'est reçu. `pilot` vaut `null` tant qu'aucun System n'est reçu : en BLE legacy, les messages arrivent un par un.
- `pilot.source` : `live` (GNSS du pilote), `takeoff` (point de décollage) ou `fixed`.
- `heightRef` : `takeoff` ou `ground`.
- `tsS` : secondes depuis le début de l'heure UTC.
- `status` : 0 non déclaré, 1 au sol, 2 en vol, 3 urgence, 4 panne Remote ID.
- `eu.class` : 0 non déclaré, 1 = C0, 2 = C1, etc. `eu.category` : 1 ouverte, 2 spécifique, 3 certifiée.
- `mac` est l'adresse vue par le récepteur. Sur macOS, c'est un UUID CoreBluetooth, pas une MAC. Pour regrouper un drone vu par plusieurs nœuds ou plusieurs transports, utilisez `uasId`.

### Format série de l'ESP32 (une ligne JSON par trame)

```json
{"src":"ble","mac":"5c:aa:01:02:03:04","rssi":-71,"ch":0,"hex":"0d00<message de 25 octets>"}
{"src":"wifi","mac":"02:11:22:33:44:55","rssi":-64,"ch":6,"hex":"<trame 802.11 complète, balise ou action NAN>"}
{"src":"ap","mac":"60:60:1f:12:34:56","rssi":-58,"ch":1,"ssid":"TELLO-5A1B2C"}
```

L'ESP32 ne décode rien : il filtre et recopie. Tout le décodage se fait dans le même code Python testé.
- Le canal reste surtout sur 6, le canal « social » du Remote ID et du NAN, avec des passages sur 1, 3, 9 et 11.
- Une ligne `ap` par point d'accès toutes les 3 s au plus.

## Ce qui reste à faire

- **Serveur (backend/fusion)** : `remoteid`, `state.announced` et les pistes par MAC sont faits (constaté le 12 décembre). Reste côté serveur : envoyer les `order` et la tâche `amplitude` avec `task.mac` à un `pc-wifi`, vérifier `hello.token`. Le nœud gère déjà les trois (banc d'essai `outils/banc_ordres.py`).
- **Essais réels** : `bleak` et CoreWLAN n'ont pas pu être installés cette nuit (pas de réseau). Le premier lancement réel de `ble` et `wifi` est donc à faire ce matin.
- **BLE Long Range** :
  - Non géré par l'ESP32 récepteur, qui ne fait que le scan legacy de la bibliothèque Arduino. Il faudrait le scan étendu de NimBLE (`NimBLEScan` avec `setPhy`) sur C3/S3.
  - Côté PC, une charge utile de plus de 27 octets est marquée `ble5lr`, par déduction.
- **NAN** : le décodeur suppose que le champ « service info » suit directement le champ de contrôle du descripteur de service, ce que fait opendroneid-core-c. Une trame NAN qui ajoute des filtres avant ce champ serait ignorée.
- **Table OUI** (`noeud/drones_wifi.py`) : vérifiée le 12 décembre contre le fichier `manuf` de Wireshark (tiré du registre IEEE ; le site IEEE ne répondait pas). Ajoutez les SSID vus sur place.
- **Vecteurs** : produits par l'encodeur de référence opendroneid-core-c avant la coupure de la nuit. Le réseau étant coupé, je n'ai pas pu recompiler `gen_vectors.c` pour les refaire. J'ai en revanche vérifié chaque champ à la main contre le format ASTM, et notre encodeur indépendant les reproduit à l'octet près. Pour les régénérer :
  ```sh
  git clone https://github.com/opendroneid/opendroneid-core-c
  cc -I opendroneid-core-c/libopendroneid vecteurs/gen_vectors.c opendroneid-core-c/libopendroneid/{opendroneid,wifi}.c -o gen
  ./gen > vecteurs/vectors.json
  ```
