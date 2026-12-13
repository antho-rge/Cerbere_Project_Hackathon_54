# Catalogue des protocoles de drones et identification grossière

Trois choses dans ce dossier :

1. **`catalogue.json`** : une fiche par protocole ou famille (26 fiches). Chaque fiche dit à quoi ressemble le signal, ce qui se décode et avec quel outil libre, si le protocole est ancien, et quelles faiblesses publiques sont connues (38 faiblesses, 27 CVE), avec la source de chaque affirmation. Le schéma est `catalogue.schema.json`. Le champ `protocolId` du registre des drones (`PROTOCOLE.md`, phase 2) renvoie à l'`id` d'une fiche.
2. **`identifier`** : une petite bibliothèque Python. On lui donne une observation (fréquence, largeur, cadence, MAC, SSID, élément vendeur, transport Remote ID). Elle rend les fiches candidates, classées, avec une confiance et la raison du classement.
3. **`droneid_outils`** : de quoi préparer des captures HackRF ou RSA306B pour le décodeur DroneID de l'université de Bochum (RUB-SysSec), et le script de l'essai hors ligne du 12 décembre.

Étude associée : `docs/09-signatures-et-faiblesses/index.html`.

Tout ici est **passif et documentaire**. En France, le brouillage est interdit, et accéder à un drone qui n'est pas le sien est un délit (Code pénal, art. 323-1 et suivants). Tout essai actif (s'associer à un drone, lui envoyer une commande, émettre) se fait uniquement sur les drones de l'équipe.

## Interroger le catalogue en une commande

```sh
cd catalogue-drones
python3 -m identifier observer --ssid TELLO-5A1B2C --mac 60:60:1f:12:34:56
```

`identifier` n'a aucune dépendance : n'importe quel Python 3.12 ou plus suffit, sans installation (sous Windows : `py -m identifier ...`). Après installation, `uv run identifier ...` fait la même chose (hors ligne : `uv run --offline --no-sync identifier ...`).

Sortie attendue :

```
1. ryze-tello                 0.78 (moyenne)  Ryze Tello (technologie DJI)
     - SSID « TELLO-5A1B2C » ~ ^TELLO-[0-9A-Fa-f]{6}$
     - OUI 60:60:1F (Sz Dji Technology Co.,Ltd)
...
```

Autres exemples :

```sh
python3 -m identifier observer --freq 2429.5 --largeur 10 --forme ofdm-rafales --cadence 640 --duree 0.64
python3 -m identifier observer --freq 5800 --largeur 6 --forme fm-continu
python3 -m identifier observer --remoteid ble4 --uuid 0xFFFA
python3 -m identifier observer --detection '{"freqHz":2437000000,"bwHz":20000000,"source":"wifi-ap","mac":"90:03:b7:4a:11:22","ssid":"ANAFI-H123456"}' --json
python3 -m identifier fiche dji-droneid
python3 -m identifier liste
```

`--detection` accepte directement un message `detection` du protocole (champs `freqHz`, `bwHz`, `mac`, `ssid`, `source`, `transport`). `--json` sort `{"candidats": [...], "avertissements": [...]}`.

## Installation (une fois) et tests

```sh
uv venv --python 3.12
uv pip install -e '.[dev,droneid]'
uv run pytest -q          # hors ligne : .venv/bin/pytest -q
```

Attendu : `33 passed`. Sans réseau, `uv pip install --offline -e '.[dev,droneid]'` a marché sur ce Mac avec le cache uv. Les tests de `droneid_outils` sont sautés si numpy ou scipy manquent.

## Ce que fait `identifier`, et ce qu'il ne fait pas

C'est un **classement grossier**, pas une reconnaissance de modèle. Il additionne des indices pondérés (combinaison « au moins un indice a raison » : 1 − Π(1 − poids)) :

| Indice | Poids | Remarque |
|---|---|---|
| Transport Remote ID reçu | 0,9 | sur les fiches Remote ID ; 0,3 sur les fiches constructeur |
| Élément vendeur de balise Wi-Fi (OUI FA:0B:BC, 26:37:12...) | 0,85 | |
| SSID qui suit un motif de la fiche | 0,6 | motifs à confirmer sur place |
| UUID de service BLE (0xFFFA) | 0,6 | |
| OUI du BSSID | 0,45 | ignoré si la MAC est aléatoire (bit « administrée localement ») |
| Fréquence dans la bande, largeur, forme, cadence, durée de rafale | 0,1 à 0,2 chacun | si la fréquence ou la largeur ne colle pas, la signature est écartée |

**Avec le spectre seul, la confiance est plafonnée à 0,6** et un avertissement le dit : à 2,4 GHz, un bloc OFDM de 20 MHz peut être OcuSync 2, O3, Autel ou même Lightbridge. À égalité, les fiches « actuelles » et de confiance haute passent devant. Pour nommer un drone, il faut un indice Wi-Fi, Remote ID ou DroneID. Les poids sont des choix raisonnés, pas appris : à recaler avec les mesures sur place.

Utilisation en Python (côté serveur ou nœud) :

```python
from identifier import classer, observation_depuis_detection, fiche_par_id
candidats = classer(observation_depuis_detection(message_detection))
meilleur = candidats[0].id if candidats else None
```

Le serveur TypeScript n'a pas besoin de cette bibliothèque pour `GET /api/catalogue` : il sert `catalogue.json` tel quel. Le classement tient en 100 lignes (`identifier/classement.py`) et se porte facilement.

## Format d'une fiche (résumé)

`id`, `nom`, `constructeur`, `famille`, `signature` (valeur du protocole v1), `modeles`, `bandes`, `largeursMHz`, `modulation`, `sautDeFrequence`, `empreintes` (`sdr` : liste de signatures avec rôle, émetteur, bandes, largeur, forme, cadence, durée ; `wifi` : OUI, motifs de SSID, éléments vendeur ; `ble` ; `remoteId`), `decodable` (quoi, outil, débit minimal, effort en heures, vérification), `chiffrement`, `statut` (actuel, ancien, abandonné, avec l'année), `faiblesses` (titre, résumé, versions, conséquence, corrigé ou non, année, CVE, source, vérification), `sources`, `confiance`, `nonVerifie`, `voirAussi`.

Le champ `verification` vaut :
- `vérifié` : page ouverte le 12 décembre 2026 par ce worker ou son agent de recherche ;
- `repris` : page ouverte et citée par une autre feuille d'étude (05, 06) ou un autre POC ;
- `non vérifié` : à recouper avant de l'affirmer.

`ouis.json` : préfixes MAC des constructeurs de drones, extraits du fichier `manuf` de Wireshark (blocs de 24 et 28 bits).

Le catalogue se modifie directement dans `catalogue.json`. Relancer `uv run pytest -q` après chaque modification : le test vérifie le schéma, les renvois `voirAussi`, les motifs de SSID et les intervalles.

## Décodage du DroneID DJI : essai hors ligne du 12 décembre

Le DroneID est une trame de télémétrie propriétaire en clair dans la liaison OcuSync. Ce n'est **pas** le Remote ID normalisé. Elle donne le numéro de série, la position du drone, du point de départ et du pilote.

Ce qui a été fait cette nuit, sans matériel : le dépôt RUB-SysSec/DroneSecurity et ses deux fichiers d'exemple (50 Méch/s) ont été récupérés par le miroir jsDelivr, GitHub étant injoignable. Le décodeur a tourné hors ligne sous Python 3.12, avec de petites cales de compatibilité (`droneid_outils/cales`, sans toucher à son code). Puis `droneid-outils degrader` a simulé un HackRF (20 Méch/s, 8 bits) et un RSA306B (28 Méch/s, 14 bits).

| Cas | Trames détectées | Décodées, CRC correct |
|---|---|---|
| Mini 2, fichier d'origine à 50 Méch/s | 10 | 7 sur 9 (résultat identique au README des auteurs) |
| Mini 2, HackRF simulé 20 Méch/s, 8 bits, crête à −6 dBFS | 10 | 9 sur 10 |
| Même cas, rafale à −30 dBFS (un signal plus fort fixe le gain) | 10 | 7 sur 8 |
| Même cas, rafale à −40 dBFS | 0 | 0 |
| Même cas, rapport signal sur bruit ramené à 20 dB | 10 | 6 sur 7 |
| Même cas, 15 dB | 1 | 1 |
| Même cas, réception désaccordée de 4 MHz | 10 | 6 sur 8 |
| Même cas, désaccordée de 5 MHz | 10 | 0 |
| Mini 2, RSA306B simulé 28 Méch/s, 14 bits | 10 | 9 sur 9 |
| Mavic Air 2, fichier d'origine | 3 | 1 sur 1 |
| Mavic Air 2, HackRF simulé, accordé sur la trame | 1 | 1 sur 1 |

Ce que ça dit :
- **Le HackRF suffit en débit et en résolution**, à condition d'être accordé à ±4 MHz de la fréquence du DroneID et que la rafale arrive à plus de 15 à 20 dB au-dessus du bruit.
- La limite est la chaîne de détection des auteurs (seuil d'énergie grossier), qui lâche vers 15 dB. Les auteurs annoncent eux-mêmes une portée d'environ 10 m avec leur montage.
- Le décodeur refuse les débits inférieurs à 15,26 Méch/s : le mode 14 Méch/s du RSA306B ne passe pas sans modification.

Pour rejouer l'essai :

```sh
bash droneid_outils/essai_hors_ligne.sh /chemin/vers/DroneSecurity
```

Il faut le dépôt RUB-SysSec/DroneSecurity (`git clone`, ou bien un fichier à la fois depuis `https://cdn.jsdelivr.net/gh/RUB-SysSec/DroneSecurity@public_squash/`), numpy, scipy et matplotlib dans le Python utilisé (`PYTHON=...`).

### Plan d'essai sur place (drone DJI de l'équipe, OcuSync 2 de préférence : Mini 2, Mini 2 SE, Mavic Air 2)

1. **Trouver la fréquence (15 min).** Le RSA306B (SignalVu-PC) ou `hackrf_sweep -f 2390:2470` pendant que le drone est allumé et relié à sa radiocommande. Chercher une rafale de 10 MHz toutes les 600 à 640 ms, à part du bloc vidéo de 20 MHz. Fréquences déjà relevées : 2399,5 / 2414,5 / 2429,5 / 2444,5 / 2459,5 MHz et 5756,5 / 5776,5 / 5796,5 MHz.
2. **Capturer (5 min).** Drone à moins de 20 m, antenne directive si possible.
   ```sh
   hackrf_transfer -r droneid.cs8 -f 2429500000 -s 20000000 -l 24 -g 20 -n 200000000
   ```
   Cela donne 10 s, soit environ 15 rafales. Ajuster `-l` et `-g` pour que le bloc vidéo voisin ne sature pas. Avec le RSA306B : flux I/Q à 28 Méch/s en int16, puis `--format cs16`.
3. **Convertir et décoder (5 min).**
   ```sh
   uv run --offline --no-sync droneid-outils convertir droneid.cs8 droneid.cf32 --format cs8 --debit 20e6
   MPLBACKEND=Agg PYTHONPATH=droneid_outils/cales python DroneSecurity/src/droneid_receiver_offline.py -i droneid.cf32 -s 20e6
   ```
4. **Critère de décision.** Au moins une trame au CRC correct à 20 m : on garde le DroneID comme source de position (piste « annoncée »). Aucune trame avec le drone posé à 2 m : le modèle émet autrement (O3, O4) ou chiffre ; on abandonne et on s'appuie sur le Remote ID.
5. **Ensuite seulement**, tenter 50 m puis 100 m, et brancher l'ordre `decodeDroneId` (phase 2) : capture de 10 s, décodage local, envoi d'un `remoteid` avec `transport: "dji-droneid"`.

Sous Windows, `hackrf_transfer` est fourni avec les paquets HackRF pour Windows (PothosSDR ou la version de Great Scott Gadgets). Non essayé cette nuit : pas de HackRF branché.

## Ce qui reste à vérifier

- Les motifs de SSID (Tello, Spark, Mavic Air, Anafi, jouets) : relever les vrais SSID et BSSID des drones présents et corriger `ssidMotifs` et `ouis`.
- L'OUI réel du Tello (60:60:1F supposé), l'OUI 26:37:12 du DroneID Wi-Fi (jamais vu sur une vraie trame), l'OUI 6A:5C:35 du signalement français.
- Le DroneID sur O3 et O4 : format et chiffrement. Seul indice : une vidéo citée par rtl-sdr.com montre un Mini 4 Pro décodé en direct avec un AntSDR E200.
- Les largeurs de la liaison montante DJI, d'Autel SkyLink et de Lightbridge.
- Le chiffrement de Walksnail, HDZero, DJI O3 et O4.
- L'avis NCC Group sur ExpressLRS a été lu de seconde main (Security Affairs), et le correctif n'est pas documenté.
- Le texte final de l'arrêté du 27 décembre 2019 (Légifrance inaccessible cette nuit).
- Les poids du classement : à recaler avec des enregistrements réels.

La liste complète, fiche par fiche, est dans le champ `nonVerifie` : `python3 -m identifier fiche <id>`.
