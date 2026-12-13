# Kit Raspberry Pi 4 : station Wi-Fi moniteur portable

Le Pi règle le point bloquant du mode moniteur (il faut Linux, les PC de l'équipe sont sous Windows) et rend la station portable. Il fait tourner le nœud `noeud-wifi-ble` en mode `moniteur`, avec le Remote ID Bluetooth en plus, et devient un agent `pc-wifi` de la carte, qui accepte les ordres `lockChannel`, `watchBand`, `followMac` et `identify`.

```
  antenne(s) Alfa                     téléphone de l'opérateur
       │                              (page « opérateur », pose : GPS + boussole)
  ┌────┴─────────────┐  USB 3 (bleu)  ┌──────────────┐     4G      ┌──────────────┐
  │ Alfa AWUS036AXML ├────────────────┤ Raspberry Pi 4├───── USB ───┤  téléphone   ├──── Internet ──── serveur app-tactique
  │ MT7921AUN, moniteur, réception    │ noeud-rid     │ partage USB │ (même appareil)              (wss://…/ws, tunnel)
  └──────────────────┘                │ + BLE interne │             └──────────────┘
                                      └──────┬───────┘
                                     batterie USB-C 5 V 3 A
```

Le Pi ne connaît pas sa position : il est **apparié** au téléphone (`TELEPHONE` = `nodeId` du téléphone), et le serveur lui applique la pose du téléphone. Fixez le téléphone et l'antenne ensemble si vous voulez des relèvements.

Matériel, alimentation et autonomie, ce qui ne marche pas sur un Pi : [MATERIEL.md](MATERIEL.md).

## Installation (une fois par Pi, avec Internet)

1. Raspberry Pi Imager : **Raspberry Pi OS Lite (64-bit)**. Dans les réglages de l'Imager : nom d'hôte (ex. `pi-alpha`), utilisateur, SSH activé, Wi-Fi de l'atelier (pour l'installation seulement), pays FR.
2. Depuis un PC qui a le dépôt :
   ```sh
   scp -r prototypes/noeud-wifi-ble prototypes/kit-raspberry pi@pi-alpha.local:~/
   ssh pi@pi-alpha.local 'cd ~/kit-raspberry && sudo ./installer.sh'
   ```
3. Éditez la configuration, puis relancez :
   ```sh
   sudo nano /etc/noeud-rid/noeud.conf
   sudo systemctl restart noeud-rid
   sudo /opt/noeud-rid/kit/diagnostic.sh
   ```

`installer.sh` est idempotent : relancez-le après chaque mise à jour du code (il recopie le nœud, garde le `.venv` et la configuration). Ce qu'il fait, dans l'ordre :

| Étape | Détail |
|---|---|
| paquets | `iw tcpdump usbutils rfkill bluez python3 python3-venv rsync curl`, puis le microcode MediaTek (`firmware-mediatek`, sinon `firmware-misc-nonfree`) |
| `uv` | installé dans `/usr/local/bin` s'il manque |
| copie | `noeud-wifi-ble` vers `/opt/noeud-rid/noeud-wifi-ble` (sans `esp32/`, `web/`), le kit vers `/opt/noeud-rid/kit` |
| Python | `.venv` en Python 3.12 (géré par `uv` dans `/opt/noeud-rid/python`), sinon le Python du système ; installe `.[ble,dev]` et **lance les tests** |
| configuration | crée `/etc/noeud-rid/noeud.conf` (droits 600) avec `NODE_ID=pi-<nom d'hôte>`, ne touche jamais à un fichier existant |
| `btusb` | mis en liste noire si `DECHARGER_BTUSB=oui` (le Bluetooth de l'Alfa gêne parfois son Wi-Fi ; celui du Pi passe par `hci_uart` et reste actif) |
| Wi-Fi interne | coupé au prochain démarrage (`dtoverlay=disable-wifi`) seulement si `WIFI_INTERNE=coupe` |
| noyau, pilote | affiche `uname -r`, vérifie le module `mt7921u` et les fichiers de microcode |
| service | installe et active `noeud-rid.service` |

Après l'installation, le Pi n'a plus besoin d'Internet pour démarrer le nœud : `uv` n'est plus appelé, le service lance directement `.venv/bin/noeud-rid`.

## Le fichier de configuration : `/etc/noeud-rid/noeud.conf`

Seul fichier à éditer. Format `CLE="valeur"`, lu par le shell. Modèle : `noeud.conf.exemple`.

| Clé | Exemple | Rôle |
|---|---|---|
| `SERVEUR` | `wss://xxx.trycloudflare.com/ws` | adresse WebSocket du serveur. Depuis la 4G, il faut l'adresse publique (`bun run tunnel` côté serveur) |
| `JETON` | `s3cret` | jeton du serveur (`hello.token`), vide si le serveur n'en demande pas. Passé au nœud par la variable `NOEUD_JETON`, il n'apparaît pas dans `ps` |
| `NOM` | `Pi Alpha` | nom affiché sur la carte |
| `NODE_ID` | `pi-alpha` | identifiant du nœud ; reprenez celui que la carte propose quand vous enregistrez l'agent |
| `TELEPHONE` | `p-77aa` | `nodeId` du téléphone apparié (celui de la page opérateur `?agent=pose&noeud=...`) |
| `INTERFACE` | `auto` | `auto` = l'interface tenue par `mt7921u`, ou un nom (`wlan1`) |
| `REGULATION` | `FR` | `iw reg set` |
| `CANAL_DEPART` | `6` | canal réglé avant le lancement |
| `CANAUX_24`, `CANAUX_5` | `1,11` et `149,...,48` | plan de saut (le 6 est toujours ajouté) |
| `CANAL_FIXE` | vide | un canal fixe coupe le saut ; les ordres `lockChannel` et `watchBand` sont alors refusés |
| `CIBLE` | vide | MAC suivie en continu (flux d'amplitude pour le relèvement) |
| `BLE` | `oui` | Remote ID Bluetooth par la puce interne du Pi (`moniteur --avec-ble`) |
| `DECHARGER_BTUSB` | `oui` | voir plus haut |
| `WIFI_INTERNE` | `garde` | `coupe` pour libérer la bande (voir « Liaison ») ; ne coupez pas si vous êtes connecté en SSH par ce Wi-Fi |
| `ANTENNE`, `GAIN_DBI`, `OUVERTURE_DEG` | `omni` | `directive` annonce le diagramme dans `hello.caps.antenna` |
| `POSITION_FIXE`, `LAT`, `LON` | `non` | station fixe sans téléphone : pose fixe toutes les 5 s |
| `ENREGISTRE` | `non` | `oui` garde toutes les trames dans `/var/lib/noeud-rid/capture-<date>.pcap` (un fichier par démarrage, surveillez la carte SD) |
| `ECHO` | `non` | `oui` recopie chaque message envoyé dans le journal (bavard) |

L'interface de la carte génère pour un PC la commande `uv run noeud-rid --serveur ... --node-id ... --nom ... --apparie ...` : reportez ces valeurs dans `SERVEUR`, `NODE_ID`, `NOM`, `TELEPHONE`, et le jeton dans `JETON`.

## Le service

```sh
systemctl status noeud-rid
journalctl -u noeud-rid -f
sudo systemctl restart noeud-rid
sudo systemctl stop noeud-rid
```

- `noeud-rid.service` lance `lancer-noeud.sh` au démarrage, en root (socket brut `AF_PACKET` et `iw`), et le relance 5 s après chaque arrêt, sans limite. Carte débranchée : le service échoue toutes les 5 s jusqu'à ce qu'elle revienne, puis repart seul.
- `lancer-noeud.sh` lit la configuration, décharge `btusb`, appelle `mettre-en-moniteur.sh` (trouve l'interface, la sort de NetworkManager, règle la régulation, passe en `type monitor`, canal de départ), puis remplace son processus par `noeud-rid ... moniteur --interface <iface> --avec-ble`.
- Le mode moniteur est **passif** : le nœud n'émet rien, ne désauthentifie personne, n'injecte aucune trame. Les ordres ne font que choisir où écouter.

## Diagnostic

```sh
sudo /opt/noeud-rid/kit/diagnostic.sh
```

Sortie attendue (une ligne par vérification, `OK`, `ECHEC` ou `info`, code de sortie = nombre d'échecs) :

| Bloc | Vérifie |
|---|---|
| Configuration | le fichier est lisible, rappelle `NODE_ID`, `SERVEUR`, `TELEPHONE` |
| Carte vue | USB `0e8d:7961` présent, module `mt7921u` chargé, version du noyau (avertissement seulement, voir plus bas) |
| Mode moniteur actif | `iw dev <iface> info` affiche `type monitor` et le canal |
| Trames reçues | compteur `rx_packets` de l'interface sur 3 s |
| Service | `noeud-rid` actif, nombre de redémarrages, 3 dernières lignes du journal |
| Liaison et serveur | interface de sortie vers Internet (`usb0` attendu), puis un vrai `hello` + `ping` WebSocket vers `SERVEUR` avec le jeton : `pong en N ms` |
| Bluetooth | contrôleur allumé |
| Alimentation | `vcgencmd get_throttled` = `0x0` (aucune sous-tension), température |

`verifier_serveur.py` se présente comme un écran `ui` nommé `<NODE_ID>-diag`, il n'ajoute donc pas de nœud radio sur la carte. Essayé sur le Mac contre le vrai serveur : `pong en 1 ms` ; contre un serveur qui exige un jeton : `jeton refusé`.

## Liaison par le téléphone

| Voie | Pour | Contre | Verdict |
|---|---|---|---|
| **Partage de connexion USB** (Android : Paramètres > Réseau > Point d'accès et partage > Partage via USB) | aucune émission radio du Pi, liaison stable, NetworkManager prend l'adresse par DHCP tout seul | le téléphone se recharge sur le Pi et puise dans le budget USB (voir [MATERIEL.md](MATERIEL.md)) | **retenu** |
| Point d'accès du téléphone en **5 GHz**, Wi-Fi interne du Pi en client | pas de câble, pas de recharge | le Pi émet à 10 cm de l'antenne de mesure ; il faut retirer le canal du point d'accès de `CANAUX_5` | plan B |
| Point d'accès en 2,4 GHz | | à proscrire | écarté |

Pourquoi éviter le Wi-Fi interne du Pi en 2,4 GHz à côté de l'antenne de mesure. Perte en espace libre à 10 cm : `20·log10(0,1) + 20·log10(2,44e9) − 147,55 ≈ 20 dB` (ordre de grandeur, on est en champ proche). Un Wi-Fi qui émet autour de +15 à +20 dBm arrive donc vers 0 dBm sur l'Alfa, quand un drone arrive entre −50 et −90 dBm : 50 à 90 dB plus fort. L'étage d'entrée sature ou se désensibilise sur toute la bande, les trames du Pi occupent le canal, et ses propres recherches de réseaux polluent `watchBand`. En 5 GHz, la perte à 10 cm monte à environ 27 dB : toujours dominant sur son canal, mais le 2,4 GHz reste propre et on retire ce canal du plan de saut (par exemple `CANAUX_5="149,153,157,161,165"` si le téléphone a pris 36 à 48).

Avec le partage USB, mettez `WIFI_INTERNE="coupe"` puis relancez `installer.sh` et redémarrez : le Wi-Fi interne est coupé dès le démarrage, la carte Alfa n'est pas touchée. Gardez un moyen d'accès (écran et clavier, ou le Wi-Fi de l'atelier) tant que la liaison USB n'est pas validée.

Interface créée par le partage USB Android : `usb0` (pilote `rndis_host`) sur la plupart des téléphones, parfois `enx<mac>` (`cdc_ncm`). **Non vérifié sur un Pi**. iPhone : partage USB via le pilote `ipheth` et le paquet `usbmuxd` : **non vérifié**.

Le téléphone sert trois fois : liaison 4G, position, cap. La page opérateur du téléphone envoie sa `pose` au serveur par son propre navigateur ; le Pi envoie ses mesures par le même téléphone. Les deux doivent viser le même serveur public.

## Remote ID par le Bluetooth interne du Pi

`BLE="oui"` ajoute `--avec-ble` : le nœud lance en parallèle le scan BLE de `bleak` (BlueZ) et envoie les `remoteid` et `detection` comme en mode `ble`. Si `bleak` manque, seul le Bluetooth est perdu, le Wi-Fi continue (message `bleak absent` dans le journal).

Limite connue, **non vérifiée sur Pi 4** : la puce CYW43455 ne ferait pas le PHY codé (BLE Long Range). Le Pi entend donc le Remote ID en annonces BLE 4 classiques, pas en BLE 5 Long Range. Vérification sur place : `sudo btmgmt info` puis regarder `LE Coded` dans les PHY pris en charge.

## Ordres reçus de la carte

| Ordre | Effet sur le Pi | Résultat remonté |
|---|---|---|
| `lockChannel` (`freqHz`, `durationMs`) | arrête le saut, reste sur ce canal | `canal`, `trames`, `emetteurs`, `niveauMaxDbm` |
| `watchBand` (`lowHz`, `highHz`, `durationMs`) | ne parcourt que les canaux de la bande | `canauxParcourus`, `canauxOccupes`, `niveauxDbm`, `trames`, `emetteurs` |
| `followMac` (`mac` ou `trackId`, `durationMs`) | flux d'amplitude à 10 Hz de cette adresse, saut calé sur son canal | `trames`, `niveauMedianDbm`, `niveauMaxDbm`, `canaux` |
| `identify` (`mac` ou `trackId`) | rien | OUI, constructeur, modèle, SSID, types de trames, canaux, niveaux, `uasId` Remote ID |

Détails et cycle d'états : README de `noeud-wifi-ble`, section « Ordres ».

## Ce qui n'a pas été essayé

Rien de ce kit n'a tourné sur un Pi ni avec la carte : pas de Pi, pas d'Alfa sur le Mac. Ce qui a été fait :
- `bash -n` et `shellcheck` sans avertissement sur les cinq scripts ;
- la fonction de plage de noyaux essayée sur 8 versions ;
- `lancer-noeud.sh` exécuté sur le Mac avec `iw`, `ip`, `modprobe` simulés et un faux `noeud-rid` qui passe par le vrai analyseur d'arguments : la commande produite est acceptée, le jeton passe par la variable d'environnement ;
- la commande d'installation `uv pip install -e "<chemin>[extras]"` et la copie `rsync` (sans `esp32/`, `web/`) essayées sur le Mac : 83 tests verts dans la copie ;
- `verifier_serveur.py` contre le vrai serveur.

Non vérifié, à regarder sur place : le nom de l'interface du partage USB, `UV_UNMANAGED_INSTALL` de l'installeur de `uv` sur Pi, la disponibilité de `firmware-mediatek` dans Raspberry Pi OS, le comportement du mode moniteur sur le noyau livré (voir ci-dessous).

### Noyau et régression du mode moniteur

- Raspberry Pi OS actuel serait basé sur Debian 13 « Trixie » avec un noyau **6.18 LTS** (6.18.34 annoncé à la version du 18 juin 2026). Source lue seulement en résumé de recherche, page non ouverte (le réseau de la machine bloquait l'ouverture des pages) : [LinuxToday](https://www.linuxtoday.com/blog/latest-raspberry-pi-os-release-is-powered-by-linux-kernel-6-18-lts/), [page Raspberry Pi OS](https://www.raspberrypi.com/software/operating-systems/).
- La plage « 6.17 à 6.19.7, corrigée en 6.19.8 » reprise du README du nœud **n'a pas été confirmée**. Les résumés de recherche décrivent plutôt : un retour arrière de « wifi: mt76: mt792x: improve monitor interface handling », entré en 6.19 et rétroporté en 6.17.y et 6.18.y ([lkml 2511.2/06288](https://lkml.iu.edu/hypermail/linux/kernel/2511.2/06288.html)), puis des correctifs plus récents du mode moniteur MT7921, dont un essayé sur une AWUS036AXML, d'état de fusion inconnu ([lkml 2605.1/15718](https://lkml.iu.edu/hypermail/linux/kernel/2605.1/15718.html), [lkml 2605.2/06977](https://lkml.rescloud.iu.edu/hypermail/linux/kernel/2605.2/06977.html)). Pages non ouvertes.
- Conséquence : le diagnostic ne déclare pas d'échec sur la seule version du noyau. Il avertit, et c'est le test « trames reçues » qui tranche. Si l'interface est bien en `type monitor` mais ne reçoit rien ou peu, sur 6.18 : `sudo apt update && sudo apt full-upgrade` (noyau 6.18.y plus récent), puis à défaut l'image précédente de Raspberry Pi OS (Bookworm, noyau 6.12, hors de la plage). **Non vérifié** : la disponibilité d'une image « Legacy » en Bookworm.

## Premiers essais à faire sur place (dans cet ordre)

| # | Essai | Durée | Attendu | Si non |
|---|---|---|---|---|
| 1 | Flasher, `installer.sh` avec le Wi-Fi de l'atelier | 20 min | tests verts, service actif | lire l'étape en échec ; sans Internet, l'installation ne passe pas |
| 2 | `uname -r ; cat /etc/os-release ; modinfo mt7921u \| head -3` | 1 min | noyau noté, module présent | module absent : autre image Raspberry Pi OS |
| 3 | Alfa sur un port USB 3 (bleu), `lsusb`, `ip -br link`, `dmesg \| grep -i mt79` | 2 min | `0e8d:7961`, une interface `wlan1` ou `wlx...`, microcode chargé sans erreur | autre port, autre câble ; microcode absent : `firmware-misc-nonfree` |
| 4 | `sudo /opt/noeud-rid/kit/mettre-en-moniteur.sh` puis `sudo tcpdump -i <iface> -e -c 20 type mgt subtype beacon` | 2 min | balises avec `-NNdBm signal` | noyau (voir plus haut) |
| 5 | `iw list \| grep -E "5745\|5785\|5825"` | 1 min | canaux 149 à 165 sans `disabled` | sinon retirer ces canaux de `CANAUX_5` |
| 6 | Configuration avec le serveur de l'atelier, `diagnostic.sh` | 5 min | 0 échec, `pong`, trames reçues | suivre la ligne en échec |
| 7 | `sudo btmgmt info` | 1 min | contrôleur présent ; noter si `LE Coded` apparaît | sans `LE Coded` : pas de BLE Long Range, attendu |
| 8 | Téléphone Android en partage USB, `ip -br link`, `ip route get 1.1.1.1` | 5 min | `usb0` (ou `enx...`) porte la route | noter le nom réel de l'interface |
| 9 | `WIFI_INTERNE="coupe"`, `installer.sh`, redémarrage, `diagnostic.sh` | 5 min | serveur joint par `usb0`, `wlan0` absent, Alfa toujours vue | remettre `garde` |
| 10 | Batterie seule, 15 min de capture, `vcgencmd get_throttled` | 15 min | `0x0` | autre batterie (5 V 3 A), câble plus court, téléphone hors du Pi |
| 11 | Sur la carte : ordre `identify` sur un drone Wi-Fi, puis `followMac` 30 s, `watchBand` 2,4 GHz | 5 min | états `accepted` → `running` → `done` avec un résultat | voir `journalctl -u noeud-rid` |
| 12 | Débrancher puis rebrancher l'Alfa pendant que le service tourne | 2 min | le service redémarre et reprend seul en moins de 15 s | noter le message du journal |
| 13 | Autonomie : batterie pleine, tout branché, noter l'heure d'arrêt | 4 à 6 h | voir le calcul dans [MATERIEL.md](MATERIEL.md) | |

## Fichiers

| Fichier | Rôle |
|---|---|
| `installer.sh` | installation idempotente |
| `noeud-rid.service` | unité systemd |
| `lancer-noeud.sh` | lit la configuration et lance le nœud |
| `mettre-en-moniteur.sh` | trouve la carte et la passe en mode moniteur, affiche le nom de l'interface |
| `diagnostic.sh` | carte vue, mode moniteur actif, trames reçues, serveur joint |
| `verifier_serveur.py` | `hello` + `ping` WebSocket, utilisé par le diagnostic |
| `commun.sh` | chemins, recherche de l'interface, plage de noyaux |
| `noeud.conf.exemple` | modèle de configuration |
| `MATERIEL.md` | matériel, alimentation, ce qui ne marche pas sur un Pi |

Les chemins `/etc/noeud-rid/noeud.conf` et `/opt/noeud-rid` peuvent être changés par les variables `NOEUD_RID_CONFIG` et `NOEUD_RID_DOSSIER` (utilisé pour les essais sans Pi).
