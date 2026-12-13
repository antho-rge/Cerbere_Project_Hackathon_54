# Protocole nœud ↔ serveur (v1, figé)

Transport : un WebSocket par client sur `wss://<serveur>/ws`. Un message = un objet JSON avec un champ `type`.
Règle d'évolution : on peut ajouter des champs ou des types, jamais renommer ni retirer ceux de cette page.
Temps : `t` en millisecondes Unix, déjà corrigé par l'offset d'horloge mesuré avec `ping`/`pong`.
Puissances : en dB relatifs au plein échelle du récepteur (dBFS), sauf si `calDbm` est fourni dans `hello`.

## Rôles

| `kind` | Qui | Envoie |
|---|---|---|
| `phone` | web app sur téléphone | `pose`, et rien d'autre côté radio |
| `sdr` | script ou page branchée à un RTL-SDR / HackRF | `spectrum`, `detection`, `amplitude`, `iq` |
| `central` | serveur central avec le RSA306B | comme `sdr` |
| `sim` | nœud simulé par le serveur | comme `phone` + `sdr` |
| `ui` | écran de carte | rien, reçoit `state` |

Un nœud `sdr` porté par un opérateur se lie à son téléphone avec `pairedWith` : le serveur lui applique alors la `pose` du téléphone.

## Client → serveur

```json
{"type":"hello","nodeId":"n-3f2a","name":"Alpha","kind":"sdr","pairedWith":"n-91bc",
 "caps":{"sdr":"rtlsdr","fMinHz":24000000,"fMaxHz":1750000000,"maxRateHz":2400000,"iq":true,"calDbm":null}}

{"type":"ping","t0":1765500000000}

{"type":"pose","nodeId":"n-91bc","t":1765500000123,"lat":48.6921,"lon":6.1844,"altM":212,"accM":4.5,
 "headingDeg":271.5,"pitchDeg":-12.0,"rollDeg":1.5,"headingAccDeg":8}

{"type":"spectrum","nodeId":"n-3f2a","t":1765500000200,"centerHz":868000000,"spanHz":2400000,
 "binsDb":[-71.2,-70.9],"noiseFloorDb":-72.5}

{"type":"detection","nodeId":"n-3f2a","t":1765500000200,"freqHz":868400000,"bwHz":500000,
 "rssiDb":-41.0,"snrDb":31.5,"signature":"elrs","confidence":0.8}

{"type":"amplitude","nodeId":"n-3f2a","t0":1765500000000,"dtMs":20,"freqHz":868400000,"bwHz":500000,
 "samplesDb":[-41.0,-40.6,-43.1]}

{"type":"iq","nodeId":"n-3f2a","t0":1765500000000,"centerHz":868400000,"rateHz":1000000,
 "format":"cu8","dataB64":"..."}
```

- `headingDeg` : azimut vers lequel pointe le haut du téléphone, 0 = nord géographique, sens horaire.
- `pitchDeg` : élévation de l'axe de visée, 0 = horizon, négatif = vers le sol, positif = vers le ciel.
- `signature` : `elrs`, `crossfire`, `dji`, `wifi`, `analog-video`, `unknown`.
- `format` : `cu8` (RTL-SDR, octets I/Q non signés) ou `cs8` (HackRF) ou `cs16`.

## Serveur → client

```json
{"type":"pong","t0":1765500000000,"t1":1765500000040,"t2":1765500000041}

{"type":"task","taskId":"t-17","mode":"scan","centerHz":868000000,"spanHz":2400000,"durationMs":0}
{"type":"task","taskId":"t-18","mode":"amplitude","centerHz":868400000,"spanHz":500000,"durationMs":5000}
{"type":"task","taskId":"t-19","mode":"iq","centerHz":868400000,"spanHz":1000000,"durationMs":2000}

{"type":"state","t":1765500000300,
 "nodes":[{"nodeId":"n-3f2a","name":"Alpha","kind":"sdr","lat":48.6921,"lon":6.1844,"altM":212,
           "headingDeg":271.5,"pitchDeg":-12,"lastSeenMs":120,"rssiDb":-41,"mode":"iq","clockOffsetMs":38}],
 "tracks":[{"trackId":"k-1","freqHz":868400000,"signature":"elrs","confirmedBy":["n-3f2a","n-77aa","n-10cd"],
            "estimate":{"lat":48.6930,"lon":6.1861,"cep50M":85,"cep90M":210},
            "heatmap":{"originLat":48.689,"originLon":6.180,"cellM":10,"cols":80,"rows":80,"valuesB64":"..."}}]}
```

- `mode` d'une tâche : `scan` (balayage permanent, envoie `spectrum` et `detection`), `amplitude` (courbe d'amplitude sur une fréquence), `iq` (flux I/Q complet, réservé au nœud qui capte le plus fort).
- `heatmap.valuesB64` : `cols × rows` octets (0 à 255), probabilité normalisée, ligne 0 au sud.

## Cycle de vie d'une détection

1. Tous les nœuds sont en `scan`.
2. Un nœud envoie une `detection` avec un `snrDb` au-dessus du seuil.
3. Le serveur envoie à tous une tâche `amplitude` sur cette fréquence. Si au moins deux autres nœuds voient le signal, la piste passe à « confirmée ».
4. Le nœud au `rssiDb` le plus fort reçoit une tâche `iq`, les autres restent en `amplitude`.
5. Le serveur fusionne amplitudes, positions et orientations, puis diffuse `state` aux écrans `ui`.

## Ajouts (après la v1, rien de renommé ni retiré)

Source de vérité : `app-tactique/src/shared/protocol.ts`. Tous les champs ajoutés sont facultatifs : un nœud v1 qui les ignore reste conforme. Un client qui reçoit un `type` inconnu doit l'ignorer (le nœud Python le fait déjà).

### Client → serveur

| Ajout | Forme | Rôle |
|---|---|---|
| `hello.caps.antenna` | `{"kind":"omni"\|"directive","gainDbi":9,"beamwidthDeg":60,"frontBackDb":18}` | diagramme d'antenne, utilisé par la fusion |
| `pose.aimAxis`, `pose.aimAzimuthDeg` | `"top"\|"back"`, degrés | axe de visée choisi et son azimut ; la fusion le préfère à `headingDeg` |
| `bearing` | `{"type":"bearing","nodeId","t","freqHz","azimuthDeg","sigmaDeg","method":"sweep"\|"antenna"}` | relèvement : azimut du maximum trouvé en balayant |
| `clock` | `{"type":"clock","nodeId","offsetMs","delayMs"}` | décalage d'horloge mesuré par le client avec `ping`/`pong`, affiché dans la liste des nœuds |
| `control` | `{"type":"control","command":{"action":...}}` | commandes des écrans (voir ci-dessous) |
| champs en plus | `amplitude.noiseFloorDb`, `detection.hint`, `iq.seq`... | tolérés et ignorés, sauf `amplitude.noiseFloorDb` qui met à jour le plancher du nœud |

Commandes `control.command.action` : `loadScenario`, `recenter`, `addAgent`, `moveAgent`, `removeAgent`, `setAgentPath`, `setAgentHeading`, `failAgent`, `addEmitter`, `moveEmitter`, `removeEmitter`, `setEmitterPath`, `setEmitterAlt`, `setSimParams`, `setFusionParams`, `setSimEnabled`, `attachVirtualSdr`, `detachVirtualSdr`, `startRecording`, `stopRecording`, `startReplay`, `stopReplay`, `pauseReplay`, `resetTracks`, `watchSpectrum`. Une commande refusée renvoie `{"type":"error","reason":"commande refusée : <action>"}`.

- `attachVirtualSdr {phoneNodeId, antenna}` : le serveur crée un nœud `sdr` simulé `v-<phoneNodeId>`, apparié au téléphone, qui « reçoit » les émetteurs simulés depuis la position et l'azimut réels du téléphone. Si le téléphone est à plus de 3 km de la simulation, celle-ci est déplacée autour de lui ; si elle est vide, le scénario « traversee » est chargé autour de lui.
- `watchSpectrum {nodeIds}` : liste des nœuds dont l'écran veut le spectre (`null` = tous). Sans cette commande, un écran `ui` reçoit tous les spectres, un téléphone aucun.

### Serveur → client

| Ajout | Forme | Qui le reçoit |
|---|---|---|
| `welcome` | `{"type":"welcome","nodeId","serverT","protocol":1,"publicUrl","scenarios":[...]}` | `ui` et `phone`, juste après `hello` (pas les nœuds `sdr`) |
| `spectrumRelay` | `{"type":"spectrumRelay","nodeId","t","centerHz","spanHz","binsDb","noiseFloorDb"}` | écrans, au plus 2 par seconde et par nœud |
| `feed` | `{"type":"feed","nodeId","t0","dtMs","freqHz","samplesDb","noiseFloorDb"}` | écrans `ui`, et le téléphone apparié au nœud (goniomètre) |
| `error` | `{"type":"error","reason":"..."}` | l'émetteur d'un message invalide |
| `task.trackId`, `task.scanPlanHz` | identifiant de piste ; liste de bandes `[[basHz, hautHz], ...]` à balayer | nœuds radio |
| `state.sim`, `state.fusion`, `state.events`, `state.replay`, `state.recording` | état de la simulation (vérité terrain comprise), réglages de fusion, journal, rejeu, enregistrement | écrans |
| `state.nodes[i]` | `accM`, `headingAccDeg`, `noiseFloorDb`, `online`, `pairedWith`, `caps`, `isSimulated`, `lastPoseMs`, `aimAzimuthDeg`, `taskCenterHz`, `iqBytesPerS` | écrans |
| `state.tracks[i]` | `status` (`candidate`, `confirmed`, `lost`), `detectedBy`, `iqNodeId`, `firstSeenT`, `trail` (`[lon, lat]`), `bearings`, `errorM` et `truthEmitterId` (simulation seulement) | écrans |
| `estimate` | `ellipse` (90 %), `peakLat`, `peakLon`, `isMultimodal`, `inputs {rss, bearings}` | écrans |

Cadence : `state` 4 fois par seconde aux `ui`, 2 fois par seconde aux `phone`. Les chemins `sim.agentPaths` et `sim.emitterPaths` sont en `[lon, lat]` (ordre GeoJSON).

### Écarts au cycle v1 (choix du serveur)

- Une piste est définie par bande (433, 868, 915, 2 400, 5 800 MHz) et signature. Les tâches `amplitude` et `iq` sont centrées sur la fréquence de la première détection et ont une largeur au plus égale au débit du récepteur (`caps.maxRateHz`).
- Un nœud « voit » le signal s'il a au moins 3 échantillons d'amplitude à 8 dB ou plus au-dessus de son plancher sur les 3 dernières secondes. Sa puissance est la médiane de ces rafales.
- Le nœud `iq` ne change que si un autre le dépasse de 3 dB.
- Veille tournante : dès qu'une piste existe et qu'au moins 4 nœuds radio sont en ligne, un nœud à tour de rôle repasse en `scan` 4 s. Sinon plus personne ne balaie et un second drone passe inaperçu.
- Un nœud qui n'envoie que de l'`iq` (cas du nœud Python en mode `iq`) : le serveur en déduit des amplitudes pour qu'il reste compté.

## Ajouts du 12 décembre : types d'agents et Remote ID

Cap : on se concentre sur 2,4 et 5,8 GHz. Le 868 MHz et les RTL-SDR sont mis de côté. Les types déjà écrits dans `protocol.ts` et `codec.ts` font foi.

### Types d'agents

`hello.agentClass` (facultatif) et `state.nodes[i].agentClass` :

| `agentClass` | Qui | Envoie |
|---|---|---|
| `phone-wifi` | téléphone seul, puce Wi-Fi et Bluetooth internes | `pose`, `remoteid`, `detection` (source `wifi-ap` ou `remoteid`) |
| `pc-wifi` | PC avec carte Wi-Fi (interne, ou Alfa en mode moniteur) | `remoteid`, `detection` (source `wifi-ap`, `wifi-frame` ou `remoteid`), `amplitude` sur tâche |
| `sdr-wide` | PC avec HackRF ou RSA306B | `spectrum`, `detection` (source `sdr`), `amplitude`, `bearing`, `iq` |
| `sdr-narrow` | RTL-SDR (en sommeil) | comme la v1 |
| `ui` | écran de carte | rien |

Si `agentClass` est absent, le serveur le déduit : `kind` `ui` donne `ui` ; `caps.radios` sans `"sdr"` (ou `caps.sdr` = `"none"`) donne `phone-wifi` pour un `kind` `phone`, sinon `pc-wifi` ; `caps.fMaxHz` au-dessus de 2 GHz donne `sdr-wide` ; sinon `sdr-narrow`. Un téléphone qui n'envoie que sa `pose` pour un nœud apparié n'a pas de classe.

`hello.caps.radios` : liste parmi `wifi`, `wifi-monitor`, `ble`, `sdr`. `hello.caps.remoteId` : vrai si le nœud décode le Remote ID.

### Client → serveur

```json
{"type":"remoteid","nodeId":"n-3f2a","t":1765500000200,"transport":"ble4","rssiDb":-71,"mac":"aa:bb:cc:dd:ee:ff",
 "uasId":"1581F5FJD239400CS0XY","idType":"serial","uaType":2,
 "drone":{"lat":48.6930,"lon":6.1861,"altGeoM":262,"heightM":48,"heightRef":"takeoff","speedMs":6.2,"trackDeg":132},
 "pilot":{"lat":48.6921,"lon":6.1844,"source":"live"},"operatorId":"FRA-OP-1234","selfId":null,"eu":null}
```

- `rssiDb` d'un nœud Wi-Fi ou Bluetooth est en dBm (`caps.calDbm` = 0).
- `detection` gagne des champs facultatifs : `source` (`sdr`, `wifi-ap`, `wifi-frame`, `remoteid`), `mac`, `ssid`, `uasId`, `vendor`, `model`, `transport`.
- Une `detection` avec `mac` ouvre une piste par adresse MAC, et non par bande et signature.

### Serveur → client

- `state.announced[]` : un élément par drone qui s'annonce (`uasId`), avec `drone`, `pilot`, `seenBy` (nœud, RSSI, âge), `trail`, `trackId` de la piste mesurée associée, `gapM` (écart annoncé / mesuré) et `isSuspect` (écart au-delà du CEP90 de la piste).
- `state.tracks[i]` gagne `source`, `mac`, `label`, `uasId`.
- Simulation : émission `dji58`, champ `remoteId {isEnabled, transport, spoofOffsetM}` sur un émetteur, commande `setEmitterRemoteId`, et `addAgent.agentClass`.

## Phase 2 : registre des drones, ordres aux agents, jeton

Les types sont dans `protocol.ts` (`DroneRecord`, `OrderMessage`, `OrderStatusMessage`, `OrderState`, `issueOrder`, `cancelOrder`, `renameDrone`, `clearDrones`, `caps.orders`, `hello.token`, `task.mac`). Ce fichier fait foi en cas d'écart avec les exemples ci-dessous.

### Registre des drones

`state.drones[]`, un élément par drone vu depuis le démarrage, trié du plus récent au plus ancien, gardé sur disque (`sessions/registre.jsonl`) :

```json
{"droneId":"d-7","firstSeenT":1765500000000,"lastSeenT":1765500042000,"status":"actif",
 "name":"DJI Mini 3 Pro","protocolId":"dji-ocusync3","confidence":0.7,
 "identifiers":{"uasId":"1581F5FJD239400CS0XY","mac":null,"ssid":null},
 "sources":["remoteid","sdr"],"seenBy":["n-3f2a","n-77aa"],"trackIds":["k-1","m-4"],"announcedId":"1581F5FJD239400CS0XY",
 "position":{"lat":48.6930,"lon":6.1861,"kind":"mesurée","cepM":35},
 "pilot":{"lat":48.6921,"lon":6.1844},"isSuspect":false,"weaknessCount":2}
```

- `status` : `actif`, `perdu`. `position.kind` : `annoncée` ou `mesurée`.
- `protocolId` renvoie à une fiche de `catalogue-drones/catalogue.json` (protocole, ce qui se décode, faiblesses publiques connues).
- Historique complet : `GET /api/drones`. Catalogue : `GET /api/catalogue`.

### Ordres aux agents

Un opérateur lance une tâche sur un ou plusieurs agents depuis la carte. Le mot `task` reste réservé au cycle automatique de la v1.

```json
{"type":"control","command":{"action":"issueOrder","nodeIds":["n-3f2a"],"order":"captureIq","params":{"centerHz":5785000000,"rateHz":20000000,"durationMs":500}}}
{"type":"control","command":{"action":"cancelOrder","orderId":"o-12"}}

{"type":"order","orderId":"o-12","order":"captureIq","params":{...},"issuedBy":"n-ui-1","t":1765500000000}
{"type":"orderStatus","orderId":"o-12","nodeId":"n-3f2a","status":"running","progress":0.4,"result":null,"reason":null}
```

- `order` : `watchBand` (`lowHz`, `highHz`, `durationMs`), `lockChannel` (`freqHz`, `durationMs`), `followMac` (`mac`, `durationMs`), `captureIq` (`centerHz`, `rateHz`, `durationMs`), `bearingSweep` (`trackId`), `identify` (`trackId`), `decodeDroneId` (`centerHz`).
- `status` : `sent`, `accepted`, `running`, `done`, `failed`, `refused`. `result` est un objet libre, court (pas de flux I/Q : le fichier reste sur le PC, seul un résumé remonte).
- Un agent annonce les ordres qu'il sait exécuter dans `hello.caps.orders`. Le serveur refuse les autres.
- `state.orders[]` : les 50 derniers ordres avec leur état par agent.
- Tous les ordres sont passifs (écoute). Aucun ordre d'émission, de brouillage ou de désauthentification.

### Choix du serveur (12 décembre, après midi)

Champs ajoutés au contrat (tous facultatifs) :

| Ajout | Forme | Rôle |
|---|---|---|
| `amplitude.noiseFloorDb` | nombre | désormais typé et validé ; c'est le plancher du flux d'amplitude, gardé à part du plancher du spectre |
| `state.sim.emitters[i].mac`, `.uasId`, `.ssid` | chaîne ou `null` | identité simulée de l'émetteur (vérité terrain) |

Comportement :

- Les pistes ouvertes par adresse MAC ont un identifiant `m-<n>` ; les pistes par bande gardent `k-<n>`. Une piste `m-` regroupe aussi les adresses d'un même `uasId` (un DJI qui émet en BLE et en Wi-Fi). Elle est perdue après 30 s sans nouvelle et effacée après 90 s.
- Le RSSI d'une `detection` avec `mac` et celui d'un `remoteid` alimentent la même piste. Les mesures d'un nœud sont moyennées sur 8 s, gardées 60 s, et leur poids baisse avec l'âge (écart type de 8 dB au moins, plus 0,25 dB par seconde d'âge).
- Nœuds calibrés (`caps.calDbm` renseigné, donc tout nœud Wi-Fi ou Bluetooth) : la fusion ajoute un a priori sur la puissance reçue à 1 m (BLE −38 dBm ± 8 dB, Wi-Fi −28 dBm ± 10 dB). Un seul nœud suffit alors pour une estimation (un anneau autour de lui). Les nœuds calibrés et non calibrés ne sont jamais mélangés dans une même différence de puissance : le serveur garde le groupe le plus fourni.
- Association annoncé / mesuré : même `mac` ou même `uasId` d'abord ; sinon la piste par bande 2,4 ou 5,8 GHz la plus proche, à moins de max(1 km, 3 × CEP90).
- `isSuspect` : la position annoncée sort de la zone qui contient 95 % de la probabilité de la piste mesurée, avec un écart d'au moins 200 m, pendant plus de 5 s. Pour une estimation ronde, c'est « écart > rayon à 95 % ». Pourquoi 95 % et pas le CEP90 : en simulation (7 nœuds, 8 tirages de 120 s), le seuil à 90 % marquait le drone honnête suspect dans un tirage sur 8, 13 % du temps (37 % avec 6 dB d'ombrage) ; à 95 %, jamais, et l'usurpateur à 400 m est trouvé dans 7 tirages sur 8 en 20 à 35 s.
- `hello.agentClass` décide de la planification : `phone-wifi` ne reçoit aucune tâche ; `pc-wifi` reçoit `scan` et une tâche `amplitude` seulement pour une piste de signature `wifi` ; `sdr-wide` et `sdr-narrow` reçoivent les tâches des bandes qu'ils peuvent accorder. Le plan de balayage par défaut est 2,4 et 5,8 GHz ; un récepteur qui ne monte pas jusque-là garde 433 et 868 MHz.
- Confirmation d'une piste par bande : deux autres nœuds, ou tous les autres nœuds capables de l'entendre s'ils sont moins de deux. Veille tournante dès deux SDR (au plus un tiers du temps chacun avec deux SDR).
- `state.nodes[i].rssiDb` : en dBm pour un nœud calibré ; sinon ramené au plancher du spectre du nœud (plancher du spectre + marge au-dessus du plancher du flux), pour que détections et flux d'amplitude soient comparables.
- Un nœud hors ligne depuis 60 s est retiré de `state.nodes` (événement « retiré : aucune nouvelle depuis 60 s »). S'il revient, il renvoie `hello`.


### Jeton et tâche par adresse MAC

- `hello.token` : si le serveur est lancé avec un jeton (variable `JETON`), tout `hello` sans ce jeton est refusé et la connexion fermée. Les pages reçoivent le jeton par l'URL (`?jeton=...`) et le gardent. Sans variable `JETON`, rien ne change.
- `task.mac` : pour une piste ouverte par adresse MAC, la tâche `amplitude` porte l'adresse à suivre.
- Un même drone peut avoir plusieurs pistes (une par Wi-Fi ou Remote ID, une par SDR) : le registre les regroupe dans `trackIds`.

### Ajouts de l'agent téléphone (facultatifs, tolérés par le serveur)

- `remoteid.transport` peut valoir `wifi-beacon-fr` (balise française de signalement électronique).
- `remoteid.isRssiKnown` : faux quand le niveau reçu n'est pas connu (Wi-Fi NAN sur Android). Le serveur ouvre alors la piste mais n'utilise pas `rssiDb` pour localiser.
- `hello.caps` : `bleLongRange`, `wifiAware`, `wifiInformationElements`, `app`.

### Ajouts du nœud large bande (facultatifs)

- `amplitude.followedSignature` : ce que le nœud suit réellement dans la largeur demandée (`dji`, `wifi`, `unknown`). Le serveur ignore une `amplitude` dont la signature suivie contredit celle de la piste (une `amplitude` marquée `wifi` ne confirme plus une piste `dji`).
- `detection.hint`, `detection.hops` : forme du bloc (`dji-continu`, `wifi-rafales`, `wifi-continu`) et nombre de sauts de fréquence observés.
- `spectrum.bandId` : `2400` ou `5800`. Le spectre arrive une bande à la fois, en alternance.

### Choix du serveur, phase 2 (12 décembre, après-midi)

Champs ajoutés au contrat (tous facultatifs, rien de renommé ni retiré) :

| Ajout | Forme | Rôle |
|---|---|---|
| `orderCancel` (serveur → agent) | `{"type":"orderCancel","orderId":"o-12"}` | l'opérateur a annulé l'ordre : l'agent arrête et n'envoie plus d'état |
| `state.orders[i].expiresT`, `.isCancelled` | nombre (ms), booléen | fin attendue de l'ordre (durée + 20 s), ordre annulé |
| `state.announced[i].verdict`, `state.drones[i].verdict` | `"cohérent"`, `"suspect"`, `"non vérifiable"` (`null` dans le registre sans annonce) | troisième état explicite, `isSuspect` inchangé |
| `state.tracks[i].ssid` | chaîne ou `null` | SSID d'une piste ouverte par un point d'accès |
| `hello.token` | chaîne | désormais validé par le décodeur (une chaîne, ou absent) |

Comportement :

- Registre : une piste `m-` ou une annonce va au drone qui a déjà cette piste, ce `uasId` ou cette adresse. Une piste `k-` va au drone identifié cohérent le plus proche : signature compatible (pistes du drone ou fiche du catalogue ; à défaut même bande) et écart d'au plus max(150 m ; 1,5 × √(CEP90 piste² + CEP90 drone²)). Sinon, drone anonyme, absorbé plus tard si un drone identifié cohérent apparaît. `state.drones` porte les 100 plus récents, `GET /api/drones` tout l'historique.
- `sessions/registre.jsonl` : une ligne `{"kind":"drone","t","drone":{"record","customName","evidence"}}` par changement important (au plus une toutes les 30 s par drone actif sinon), `{"kind":"remove","droneId"}` après une fusion, fichier vidé par `clearDrones`, compacté au démarrage. Au rechargement : `status` `perdu`, `trackIds` vides.
- `protocolId` : fiche du catalogue la mieux notée, 3 points au moins (constructeur 3, OUI de la fiche 1, SSID 4, modèle 3, signature 2 ou 1, bande 1, transport Remote ID 1 ou 2). Égalité : première fiche du catalogue, nom affiché = constructeur. Aucune fiche : `inconnu` si le catalogue a cette fiche, sinon `null`. `weaknessCount` = nombre de faiblesses de la fiche.
- `GET /api/catalogue` : le fichier `catalogue-drones/catalogue.json` tel quel, plus `source` (`fichier` ou `secours`) et `chemin`.
- Ordres : un ordre invalide (ordre inconnu, liste d'agents vide, paramètres manquants, piste inconnue) renvoie `{"type":"error","reason":"ordre refusé : <raison>"}` et n'est pas créé. Sinon, chaque agent visé est `sent`, ou `refused` avec `reason` (`agent inconnu`, `agent hors ligne`, `l'agent ne sait pas « … »`). Un état arrivé après un état final (`done`, `failed`, `refused`) est ignoré. `result` est réduit aux valeurs simples (20 clés, textes de 200 caractères). Annulation et expiration donnent `failed` avec une raison. Pour `bearingSweep` et `identify`, le serveur ajoute `freqHz` (et `mac` si la piste en a une) aux paramètres.
- `task.mac` : une piste `m-` de signature `wifi` sur une fréquence Wi-Fi donne une tâche `amplitude` (20 MHz, `trackId` de la piste `m-`, `mac`) aux nœuds `pc-wifi` capables, en priorité sur une piste par bande ; une adresse à la fois, rotation toutes les 6 s. Les échantillons d'amplitude à 8 dB au-dessus de `noiseFloorDb` reçus sur cette tâche alimentent la piste `m-` (nœud calibré seulement).
- Jeton (`JETON`) : tout message avant un `hello` valide est refusé (`jeton requis`) ; un `hello` au mauvais jeton reçoit `jeton refusé : connexion fermée` puis la connexion est fermée. `/api/*` : 401 sans jeton (en-tête `x-jeton`, `Authorization: Bearer`, ou `?jeton=`). La page `/` reste ouverte. Le serveur écoute sur `HOTE` (défaut `0.0.0.0`) et `PORT` (défaut 8780).
- `verdict` : `non vérifiable` sans piste associée, sans estimation, sans position annoncée, ou si le CEP90 de la piste dépasse 350 m (zone à 95 % de plus de 400 m de rayon).

## Point de capture et antenne d'un poste (12 décembre, après-midi)

Un PC avec SDR n'a pas de GPS. Un opérateur se place à l'antenne avec son téléphone et « marque le point de capture » : la position du téléphone devient la position fixe du poste. Il indique aussi l'antenne branchée. Les types sont dans `protocol.ts` (`CapturePoint`, `CapturePointInput`, `CapturePointMessage`, `StationInfo`, `AntennaPreset`) et les antennes proposées dans `shared/antenna.ts` (`ANTENNA_PRESETS`).

```json
{"type":"control","command":{"action":"setCapturePoint","point":{
  "targetNodeId":"n-hk01","name":"Toit nord","lat":48.81019,"lon":7.83826,"altM":162,"accM":3.2,
  "aimAzimuthDeg":null,"antenna":{"kind":"omni","gainDbi":3,"beamwidthDeg":360,"frontBackDb":0},"antennaLabel":"MARS MA-WO-UWB (omni large bande)"}}}
{"type":"control","command":{"action":"clearCapturePoint","targetNodeId":"n-hk01"}}

{"type":"capturePoint","point":{"targetNodeId":"n-hk01","name":"Toit nord","lat":48.81019,"lon":7.83826,"markedBy":"t-4202","markedT":1797080743203}}
```

- Qui envoie : un téléphone (`phone-wifi`) ou un écran, après un `hello` accepté. Le serveur complète `markedBy` (nodeId de l'émetteur) et `markedT`.
- Effet : la position du poste visé devient celle du point (priorité sur sa propre `pose` et sur celle d'un téléphone apparié). Le cap reste celui du téléphone apparié s'il y en a un, sinon `aimAzimuthDeg` du point (antenne directive pointée une fois pour toutes). `antenna` remplace `caps.antenna` du poste pour la carte et la fusion.
- Le poste visé reçoit `capturePoint` (à l'enregistrement, à l'effacement avec `point: null`, et à chaque reconnexion). Il peut être hors ligne au moment du marquage : le point l'attend.
- Les points sont gardés sur disque (`sessions/points-de-capture.json`) et survivent au redémarrage du serveur.
- `state.nodes[i].capturePoint` : le point du poste, ou absent.
- `GET /api/stations` (jeton requis) : `StationInfo[]`, les postes radio connus (classes `sdr-wide`, `sdr-narrow`, `pc-wifi`), en ligne ou non, avec leur point.
- `GET /api/antennes` (jeton requis) : `AntennaPreset[]`.
- Refus : poste inconnu, coordonnées hors limites, nom vide. Réponse `error` avec la raison.

### Choix du serveur, point de capture (12 décembre, après-midi)

Rien de renommé ni retiré. Comportement retenu :

- Poste visé : accepté s'il est connu du serveur (en ligne, hors ligne ou pas encore oublié), ou s'il a déjà un point enregistré (poste oublié après 60 s ou serveur redémarré). Un poste jamais vu et sans point est refusé : on évite les points orphelins dus à une faute de frappe. Le poste doit donc s'être connecté au moins une fois avant le premier marquage.
- Refus : `{"type":"error","reason":"point de capture refusé : <raison>"}` avec `poste inconnu (<nodeId>)`, `latitude hors limites`, `longitude hors limites`, `nom vide`, `poste non précisé`, `antenne invalide`. Un `clearCapturePoint` sans point existant renvoie `effacement refusé : aucun point de capture pour <nodeId>`.
- Le serveur nettoie le point : nom coupé à 80 caractères, `aimAzimuthDeg` ramené entre 0 et 360, `accM` négatif ignoré, `antenna` absente ou `null` = on garde `caps.antenna` du poste.
- Un nouveau `setCapturePoint` remplace le point précédent (même pour changer seulement l'antenne) ; `markedBy` et `markedT` sont alors ceux du dernier envoi.
- Cap : téléphone apparié s'il a une pose, sinon `aimAzimuthDeg` du point, sinon le cap de la pose propre du poste s'il en envoie une.
- `state.nodes[i].caps.antenna` porte l'antenne du point quand il y en a une ; les relèvements, la fusion par puissance (pistes par bande et par adresse MAC) utilisent la position et l'antenne du point.
- `sessions/points-de-capture.json` : un tableau `[{"point":{...},"station":{"name","agentClass","sdr"}}]`. La partie `station` garde le nom du poste pour `GET /api/stations` quand il est hors ligne après un redémarrage.
- `GET /api/stations` : en ligne d'abord, puis par nom.
- Un enregistrement de session ne contient pas les points de capture : un rejeu montre les postes sans leur point.

### Ajouts du poste PC (facultatifs)

Nœud large bande (`noeud-large-bande`), source `externe` : le nœud n'ouvre pas de récepteur et relaie les détections d'un autre logiciel SDR.

- `hello.caps.sdr` : `externe` ; `hello.caps.iq` : `false` ; `hello.caps.external` : `true`. Le nœud ignore les tâches `amplitude` et `iq` (il n'a pas de récepteur) et n'envoie que des `detection`.
- `detection.external` : `true` pour une détection relayée. `detection.assumed` : liste des champs que le nœud a dû supposer faute de les avoir reçus (`bwHz`, `snrDb`, `rssiDb`, `confidence`, `t`). `detection.hint` porte le nom donné par le logiciel quand ce n'est pas exactement une valeur de `signature`.
- Le nœud garde le dernier `capturePoint` reçu dans un fichier local et, au `hello` suivant, met l'antenne du point dans `caps.antenna`. Il n'envoie pas de `pose`.

## Relevés de poste et distance estimée (12 décembre, soir)

But : qu'une captation faite par un poste radio soit visible sur la carte même quand ce poste est seul à entendre, et que la distance estimée par le logiciel du poste arrive jusqu'à l'écran.

### Ajouts à `detection` (facultatifs)

- `rangeM` : distance estimée entre le poste et l'émetteur, en mètres, calculée par le logiciel du poste (puissance reçue et modèle de propagation, recalée par un radar quand il y en a un).
- `rangeSigmaM` : incertitude à un écart-type sur cette distance, en mètres. Absente si le logiciel ne la donne pas.
- `hint`, `external`, `assumed` : déjà décrits dans « Ajouts du poste PC ».

```json
{"type":"detection","nodeId":"n-pc-toit","t":1797086920674,"freqHz":5799846102,"bwHz":10000000,"rssiDb":-72.1,"snrDb":15.2,"signature":"dji","confidence":0.7,"source":"sdr","external":true,"hint":"vidéo DJI (forme du spectre) · ≈ 154 m ± 100 m","rangeM":153.5,"rangeSigmaM":99.8}
```

### Ajout à l'état : `tracks[].reports`

Pour chaque piste, le dernier relevé de chaque poste qui l'a signalée par une `detection` :

```json
{"nodeId":"n-pc-toit","freqHz":5799846102,"bwHz":10000000,"rssiDb":-72.1,"snrDb":15.2,"signature":"dji","confidence":0.7,"hint":"vidéo DJI (forme du spectre) · ≈ 154 m ± 100 m","rangeM":153.5,"rangeSigmaM":99.8,"isExternal":true,"ageMs":420}
```

- Un relevé disparaît de la liste quand il a plus de 12 s (durée après laquelle une piste sans nouvelle est perdue).
- `rangeM` et `rangeSigmaM` valent `null` quand le poste ne donne pas de distance.
- La carte trace la distance comme un anneau centré sur le poste (de `rangeM − rangeSigmaM` à `rangeM + rangeSigmaM`), limité au lobe de l'antenne quand elle est directive et pointée. La distance n'entre pas dans la fusion de position : un seul poste donne un cercle, pas un point.

### Poste à position connue, sans téléphone

Le poste PC peut annoncer lui-même une position fixe (option `--position LAT,LON`, `--azimut` pour une antenne directive). Il envoie alors un message `pose` ordinaire à chaque connexion puis toutes les 10 s. Un point de capture marqué au téléphone garde la priorité sur cette position.

### Adaptateur hackdrone

Entrée `hackdrone` de la source `externe` : le poste lit `GET /api/state` du tableau de bord `pf-fusion` (dépôt hackdrone, `passive-fusion`), deux fois par seconde, sans rien modifier ni ouvrir de port chez lui.

| Chez hackdrone | Dans `detection` |
|---|---|
| `spectrum.emitters[].f_center_hz`, `bw_hz`, `p_dbm` | `freqHz`, `bwHz`, `rssiDb` |
| `excess_db` (dépassement sur la référence apprise) | `snrDb` |
| `signature: "dji_video"` | `signature: "dji"` |
| émetteur principal sans étiquette | `unknown` |
| autre émetteur continu | `unknown` |
| autre émetteur par salves | `wifi` (écarté par le poste sauf `--envoyer-wifi`) |
| `state.range_m`, `state.range_sigma_m` (cible principale seulement) | `rangeM`, `rangeSigmaM` |
| `state.verdict: "confirmed"` | preuve de plus pour la confiance, `hint` « confirmé par le radar » |
| émetteur `stale`, référence en cours, spectre de plus de 3 s | rien n'est envoyé |

Depuis le 12 décembre, 18 h 45, la confiance n'est plus une constante : `c = 1 − Π(1 − pᵢ)`, × 0,6 si le spectre sature, bornée à [0,05 ; 0,95]. Preuves : dépassement sur la référence (0,5 × (dépassement − 6 dB) / 14, entre 0 et 1), cible suivie par la fusion (0,25), forme DJI du spectre (0,55), analyse I/Q (0,85 × sa confiance), confirmation radar (0,6). Les poids sont un choix, pas un étalonnage. `t` des routes `/api/iq` de hackdrone est en secondes.

### Choix du serveur, relevés de poste

- `ageMs` se compte depuis la réception de la `detection` par le serveur, pas depuis son `t` : une horloge de poste décalée ne fait ni vieillir ni rajeunir un relevé.
- `rangeSigmaM` vaut `null` dès que `rangeM` est absent ou rejeté (non fini ou ≤ 0) : une incertitude sans distance n'est pas publiée. Un `rangeSigmaM` négatif ou non fini devient `null`, la distance restant publiée.
- `isExternal` est vrai si la `detection` porte `external: true` ou si le poste a annoncé `caps.external: true` à son `hello`.
- Les relevés d'une piste sont triés du plus récent au plus ancien.
- Une piste ouverte en `unknown` prend la première signature connue reçue sur sa bande et l'annonce une fois dans le journal (« Piste k-1 identifiée : DJI … ») ; elle ne revient jamais à `unknown`. Le relevé, lui, garde la signature envoyée par le poste.

## Journal de tout ce qui est entendu : `sightings` (12 décembre, fin d'après-midi)

But : garder une trace de tout ce qu'un agent Wi-Fi ou Bluetooth entend, drone ou non, pour pouvoir y revenir après coup (un drone non reconnu sur le moment, un réseau apparu au décollage).

Message agent → serveur, facultatif, envoyé en plus des `detection` et `remoteid` qui ne changent pas :

```json
{"type":"sightings","nodeId":"t-4202","t":1797090000000,
 "wifi":[{"mac":"d8:3a:dd:e2:4f:1b","ssid":"drone-pi-sensors","freqHz":2437000000,"bwHz":20000000,"rssiDb":-61,"security":"WPA2","isDrone":true},
         {"mac":"8e:bf:ea:8f:90:98","ssid":null,"freqHz":5180000000,"bwHz":80000000,"rssiDb":-78,"security":"WPA3"}],
 "ble":[{"mac":"4a:11:22:33:44:55","name":null,"rssiDb":-70,"count":12,"serviceUuids":["fffa"],"manufacturerIds":[2250],"isRemoteId":true,"isLongRange":false}]}
```

- `wifi` : tous les points d'accès d'un scan, un message par scan. `ssid` vaut `null` pour un réseau masqué. `isDrone` : l'agent l'a reconnu comme drone (il envoie alors aussi une `detection`).
- `ble` : tous les émetteurs Bluetooth entendus pendant la fenêtre (5 s sur le téléphone), regroupés par adresse : `rssiDb` est le niveau le plus fort de la fenêtre, `count` le nombre d'annonces. `serviceUuids` en forme courte (4 chiffres hexadécimaux) quand c'est un identifiant 16 bits, sinon l'UUID complet. `manufacturerIds` : identifiants de société Bluetooth des données constructeur.
- Au plus 200 entrées par liste et par message ; au-delà l'agent garde les plus fortes.
- La position n'est pas répétée : le serveur prend celle du nœud au moment de la réception.
- Le serveur ne crée ni piste ni fiche de drone à partir de `sightings` : c'est un journal. Il le garde sur disque et le montre dans une vue à part.
- Limite connue du téléphone : Android suspend l'écoute Bluetooth non filtrée quand l'écran est éteint. L'écoute Remote ID, qui est filtrée, continue.
- Ces adresses sont des données personnelles de tiers (téléphones, montres, box du voisinage) : journal derrière le jeton, purge possible, à effacer après l'événement.

## Bases de drones : constructeur, modèle et adresses tournantes (12 décembre, soir)

Le serveur consulte trois bases exportées dans `app-tactique/src/server/drones/bases/` par `catalogue-drones/bases/exporter_bases.py` : préfixes de numéros de série Remote ID (base FAA), préfixes d'adresses MAC de constructeurs de drones, règles de noms de réseau (Kismet). Aucun message des agents ne change.

### Ajouts à l'état (facultatifs, rien de renommé ni retiré)

| Ajout | Forme | Rôle |
|---|---|---|
| `state.announced[i].vendor`, `.model` | chaîne ou `null` | constructeur et modèle de l'appareil qui s'annonce |
| `state.tracks[i].vendor`, `.model` | chaîne ou `null` | constructeur et modèle d'une piste `m-` (point d'accès, trames, Remote ID) |
| `state.drones[i].vendor`, `.model` | chaîne ou `null` | constructeur et modèle retenus pour la fiche du registre |
| `state.drones[i].macs` | liste de chaînes | adresses MAC déjà vues pour ce drone, de la plus ancienne à la plus récente (20 au plus) |

```json
{"uasId":"1581F5FJD239C00DW22E","vendor":"DJI","model":"M3T","transports":["ble4"],"trackId":"m-2", "...":"..."}
```

### Choix du serveur

- Priorité : `vendor` et `model` fournis par l'agent dans `detection` (non vides et différents de `inconnu`) d'abord, puis les bases. Un modèle tiré des bases n'est retenu que s'il est du même constructeur.
- Numéro de série : le plus long préfixe connu donne constructeur et modèle ; sinon les 4 premiers caractères (code constructeur ANSI/CTA-2063-A) donnent le constructeur seul, si toutes les entrées de ce code ont le même. Casse et espaces autour ignorés.
- Adresse MAC : le plus long préfixe connu (6, 7 ou 9 chiffres) donne le constructeur, sauf adresse administrée localement (bit `0x02` du premier octet) : une adresse aléatoire ne dit rien du constructeur.
- Nom de réseau : première règle Kismet dont l'expression correspond ; si plusieurs correspondent, celle dont le préfixe MAC correspond aussi. Le préfixe MAC d'une règle (souvent une puce Wi-Fi générique) ne vaut jamais seul. Une expression invalide est écartée au démarrage.
- Ordre pour une piste : numéro de série, puis nom de réseau, puis préfixe MAC.
- Libellé d'une piste (`tracks[i].label`) : le modèle fourni par l'agent, sinon le nom de réseau, sinon constructeur et modèle des bases (« DJI M3T » pour une piste Remote ID), sinon comme avant. Le nom affiché du registre suit ce libellé.
- Adresses tournantes : deux détections au même nom de réseau non vide, dont les adresses sont toutes deux administrées localement, sont le même drone (même piste `m-` tant qu'elle n'est pas effacée, même fiche du registre, y compris après redémarrage). La piste et la fiche gardent la dernière adresse vue dans `mac` et `identifiers.mac`, la fiche garde les précédentes dans `macs`. Deux adresses universelles différentes, ou une universelle et une aléatoire, restent deux drones même avec le même nom.
- `drones[i].isSimulated` : vrai quand tous les agents qui ont vu le drone sont simulés. Le serveur se souvient de la nature de chaque agent après son retrait de `state.nodes` (avant, une fiche vue par des agents simulés retirés par la simulation passait à faux). Un agent réel vu une fois rend la fiche non simulée pour de bon.
- `sessions/registre.jsonl` : les anciennes lignes, sans `vendor`, `model` ni `macs`, se relisent ; ces champs sont complétés au rafraîchissement suivant.

### Choix du serveur, journal d'écoute

Ajouts au protocole et à l'API du serveur tactique pour `sightings` (12 décembre, soir). Rien de renommé ni retiré.

**Réception.** `sightings` est accepté de tout nœud qui a envoyé `hello` sur la même liaison, comme les autres messages. Le décodeur garde le message même si une entrée est mauvaise : il écarte une à une les entrées sans `mac`, sans `rssiDb` numérique ou, pour le Wi-Fi, sans `freqHz` numérique ; une liste absente ou d'un autre type devient une liste vide. Au plus 200 entrées par liste (les suivantes sont ignorées). Bornes : adresse 64 caractères (mise en minuscules, entrée écartée au-delà), `ssid` et `name` 64 (tronqués, caractères de contrôle retirés, chaîne vide lue comme `null`), `security` 32, 16 `serviceUuids` de 40 caractères au plus (minuscules), 16 `manufacturerIds` entiers de 0 à 65535. `count` absent ou négatif vaut 1. Aucune piste, aucune fiche du registre des drones n'est créée.

**Journal sur disque.** Une ligne JSON par message accepté dans `sessions/observations/observations-AAAA-MM-JJ.jsonl` (date locale du serveur à la réception), écrite en ajout sans bloquer la boucle :

```json
{"receivedT":1797090000412,"nodeId":"t-4202","nodeName":"Téléphone Wi-Fi","observer":{"lat":48.7152,"lon":6.2046,"accM":5},
 "t":1797090000000,"wifi":[{"mac":"d8:3a:dd:e2:4f:1b","ssid":"drone-pi-sensors","freqHz":2437000000,"bwHz":20000000,"rssiDb":-61,"security":"WPA2","isDrone":true}],"ble":[]}
```

`receivedT` est l'heure du serveur, `t` celle de l'agent, `observer` la position effective du nœud à la réception (celle du téléphone associé ou du point de capture le cas échéant), `null` si inconnue. Les listes sont celles du message après nettoyage. Plafond : 200 Mo par jour ; au-delà, plus rien n'est écrit ce jour-là et un avertissement est ajouté une fois au journal d'événements. Le script `deploiement/mise-a-jour.sh` n'envoie pas `sessions/observations` et ne l'efface pas sur le serveur.

**Index en mémoire.** Un émetteur par couple (type `wifi` ou `ble`, adresse). Il garde : première et dernière réception, nombre d'écoutes (messages qui le citent) et, en Bluetooth, nombre d'annonces (somme des `count`), dernier niveau, niveau le plus fort et position de l'observateur à ce moment-là, dernier nom non vide, fréquence, largeur, sécurité, services et sociétés Bluetooth, agents qui l'ont entendu (16 au plus). Drapeau drone et sa raison : `remote-id` (`isRemoteId`), `agent` (`isDrone`), `reseau` (règle de nom de réseau des bases), `prefixe-mac` (préfixe de constructeur de drones) ; constructeur et modèle quand les bases les donnent. Adresse aléatoire : bit `0x02` du premier octet. 5 000 émetteurs au plus, le moins récemment entendu est oublié. L'index repart vide à chaque redémarrage ; le disque n'est pas relu.

**État diffusé.** `state.heard = {"wifi":42,"ble":61,"drones":4}` (facultatif) : nombre d'émetteurs dans l'index. La liste ne passe jamais par `state` ; pendant un rejeu, ce compteur est celui de la session rejouée.

**API.** Toutes protégées par le jeton comme le reste de `/api/`.

| Route | Rôle |
|---|---|
| `GET /api/observations` | `{"summary":{"wifi","ble","drones","total","journal":{"day","file","bytes","maxBytes","isFull"}},"matching":N,"emitters":[...]}`. Paramètres : `type=wifi\|ble`, `drones=1`, `q=` (mots cherchés dans nom, adresse, constructeur, modèle), `limit` (défaut 500, au plus 5 000), `tri=derniere\|premiere\|niveau\|ecoutes` (défaut `derniere`). |
| `GET /api/observations.csv` | Même liste et mêmes filtres (tous les émetteurs par défaut), point-virgule, UTF-8 avec BOM, décimales à virgule. Une cellule de texte qui commence par `=`, `+`, `-` ou `@` est préfixée d'une apostrophe (un nom de réseau ne devient pas une formule Excel). |
| `GET /api/observations/journal?jour=AAAA-MM-JJ` | Fichier brut du jour (défaut : aujourd'hui), 400 si le jour est mal écrit, 404 s'il n'existe pas. |
| `DELETE /api/observations` | Vide l'index et efface les fichiers `observations-*.jsonl`. Répond `{"emitters":N,"files":M}` et l'annonce dans le journal d'événements. |

Un émetteur de la liste :

```json
{"kind":"wifi","mac":"02:4c:0f:00:aa:01","name":"TELLO-AB12CD","vendor":"DJI","model":"Tello","isRandomMac":true,
 "isDrone":true,"droneReason":"reseau","freqHz":2417000000,"bwHz":20000000,"security":"WPA3","serviceUuids":[],"manufacturerIds":[],
 "isLongRange":false,"firstSeenT":1797092793785,"lastSeenT":1797092793785,"count":1,"advertCount":1,"lastRssiDb":-46,"bestRssiDb":-46,
 "bestAt":{"nodeId":"phone-wifi","lat":48.7161,"lon":6.2069,"accM":4,"t":1797092793785},"heardBy":[{"nodeId":"phone-wifi","name":"Téléphone Wi-Fi"}]}
```

**Enregistrement de session.** Un `sightings` est enregistré et rejoué comme les autres messages ; au rejeu il ne touche ni l'index direct ni le journal du jour.

## Analyse du signal, captures I/Q, traces et journal (12 décembre, 18 h)

Règle inchangée : on ajoute, on ne renomme ni ne retire rien. Tout est facultatif, un agent ou un serveur plus ancien continue de marcher. Les types sont dans `app-tactique/src/shared/protocol.ts` (`SignalAnalysis`, `CaptureMessage`, `CaptureRef`, `TrackSample`, `JournalEntry`).

### A. Côté hackdrone : ce que `pf-fusion` expose en plus

Le récepteur appartient à `pf-detect`. C'est donc lui qui capture l'I/Q et l'analyse ; `pf-fusion` le sert. Noms en `snake_case`, comme le reste de hackdrone.

`GET /api/state` → `spectrum.emitters[].analysis` (absent tant qu'aucune capture n'a été analysée pour cet émetteur) :

```json
{
  "t": 1765557000.12,
  "family": "dji_ocusync",
  "label": "OFDM à 15 kHz, 18 MHz occupés : liaison vidéo de type DJI OcuSync",
  "confidence": 0.7,
  "modulation": "ofdm",
  "occupied_bw_hz": 18200000,
  "subcarrier_hz": 15000,
  "symbol_us": 66.7,
  "cp_ratio": 0.07,
  "duty_cycle": 0.93,
  "burst_ms": null,
  "burst_period_ms": null,
  "hop_rate_hz": null,
  "papr_db": 9.8,
  "video_standard": null,
  "channel": null,
  "evidence": ["corrélation du préfixe cyclique à 66,7 µs", "plateau plat de 18 MHz"],
  "sample_rate_hz": 56000000,
  "duration_ms": 20,
  "capture": "iq-20261212-180501-5800MHz"
}
```

- `family` : `dji_ocusync`, `wifi`, `analog_video`, `fhss_chirp`, `fhss_fsk`, `ofdm`, `unknown`. Une famille est une forme de signal mesurée, jamais un modèle de drone.
- `modulation` : `ofdm`, `fm_video`, `chirp`, `fsk`, `unknown`.
- Toute grandeur non mesurée vaut `null` ou est absente. `evidence` : phrases courtes en français, ce qui a été mesuré.

`GET /api/state` → `iq` (état de la capture) : `{"enabled": true, "backend": "rsa", "captures": 12, "last_t": 1765557000.12, "last_error": null}`.

Captures gardées sur le PC SDR, au format SigMF (`.sigmf-data` + `.sigmf-meta`) :

| Route de `pf-fusion` | Rôle |
|---|---|
| `GET /api/iq` | liste : `{"captures": [{"id", "t", "center_hz", "sample_rate_hz", "n_samples", "duration_ms", "bytes", "datatype", "emitter_hz", "analysis"}]}`, la plus récente d'abord |
| `GET /api/iq/{id}/data` | fichier `.sigmf-data` |
| `GET /api/iq/{id}/meta` | fichier `.sigmf-meta` |
| `GET /api/iq/{id}/clip?max_bytes=262144` | extrait pour l'envoi : JSON `{"id", "t", "center_hz", "sample_rate_hz", "format": "cs8", "duration_ms", "data_b64"}`, recentré sur l'émetteur, décimé à la largeur utile, tronqué à `max_bytes` |
| `POST /api/iq/capture` | demande une capture : `{"f_center_hz": 5800000000, "duration_ms": 20}` (les deux facultatifs : sans fréquence, l'émetteur principal) ; réponse `{"accepted": true}` |

### B. Du poste vers la plateforme

Ajouts à `detection` (voir aussi « Relevés de poste et distance estimée ») :

| Champ | Sens |
|---|---|
| `analysis` | `SignalAnalysis` : la table A en `camelCase` (`occupiedBwHz`, `subcarrierHz`, `symbolUs`, `cpRatio`, `dutyCycle`, `burstMs`, `burstPeriodMs`, `hopRateHz`, `paprDb`, `videoStandard`, `captureId`), `t` en millisecondes, `family` avec des tirets (`dji-ocusync`, `analog-video`, `fhss-chirp`, `fhss-fsk`) |
| `rangeSource` | `passive`, `radar` ou `fused` : d'où vient `rangeM` |
| `radialSpeedMs`, `radialSpeedSigmaMs` | vitesse radiale estimée, m/s, positive quand la cible s'éloigne |
| `emission` | `continuous` ou `bursty` |
| `isCalibrated` | `true` si `rssiDb` est un niveau absolu en dBm |

Correspondance famille → `signature` (inchangée dans ses valeurs) : `dji-ocusync` → `dji`, `wifi` → `wifi`, `analog-video` → `analog-video`, `fhss-chirp` → `elrs`, `fhss-fsk` et `ofdm` → `unknown`.

Nouveau message `capture` (extrait I/Q, un message par extrait, 1 Mio de données au plus) :

```json
{"type": "capture", "nodeId": "n-0b2d", "t": 1765557000120, "captureId": "iq-20261212-180501-5800MHz",
 "centerHz": 5800000000, "rateHz": 20000000, "format": "cs8", "freqHz": 5800000000, "durationMs": 6,
 "analysis": { "…": "…" }, "dataB64": "…"}
```

`captureId` : 1 à 80 caractères parmi `A-Z a-z 0-9 . _ -`. Le poste n'envoie pas plus d'un extrait par émetteur et par minute.

### C. De la plateforme vers les écrans

Ajouts à l'état :

| Champ | Sens |
|---|---|
| `tracks[].analysis` | dernière analyse la plus sûre reçue pour la piste |
| `tracks[].reports[].analysis`, `.radialSpeedMs`, `.rangeSource` | par poste |
| `tracks[].trail` | désormais rempli pour toute piste localisée, `[lon, lat][]` |
| `tracks[].speedMs`, `tracks[].courseDeg` | déplacement déduit de la trace, `null` si la piste ne bouge pas assez pour le dire |
| `tracks[].lastSeenT`, `tracks[].captureCount` | dernière détection, nombre d'extraits I/Q rattachés |

Routes (jeton exigé) :

| Route | Rôle |
|---|---|
| `GET /api/journal?since=&level=&kind=&q=&limit=` | journal persistant : `{"entries": JournalEntry[], "total": n}`, le plus récent d'abord |
| `GET /api/journal.csv` | le même en CSV |
| `GET /api/tracks/{trackId}/history` | `{"samples": TrackSample[]}` : niveaux, distances et positions dans le temps, pour les courbes |
| `GET /api/captures?trackId=` | `{"captures": CaptureRef[]}` |
| `GET /api/captures/{captureId}/data`, `/meta` | extrait I/Q et sa description SigMF |
| `DELETE /api/captures/{captureId}` | efface un extrait |

### D. Flux de spectre en continu (12 décembre, 18 h 30)

Un poste SDR envoie son spectre en continu, pas seulement une image de temps en temps. Le message `spectrum` ne change pas ; deux champs facultatifs s'ajoutent, repris tels quels dans `spectrumRelay` :

| Champ | Sens |
|---|---|
| `band` | nom court de la bande, stable pour un poste : `2g4`, `5g8`, `868`, … Un poste qui balaie plusieurs bandes envoie un message par bande à chaque balayage. Sans `band`, l'écran distingue les bandes par `centerHz`. |
| `marks` | émetteurs repérés dans cette bande au même instant : `[{"freqHz": 5800000000, "bwHz": 18000000, "label": "dji"}]`, 16 au plus |

- Cadence : jusqu'à 5 messages par seconde et par bande. 1 024 cases au plus par message, valeurs arrondies à 0,5 dB.
- Le serveur relaie sans stocker, limite à 10 messages par seconde par poste et par bande, et n'envoie un spectre qu'aux écrans qui l'ont demandé (commande de filtre existante, `nodeIds` vide = aucun).
- Côté hackdrone : le relais s'abonne au WebSocket `/ws/fft` de `pf-fusion` (repli : `GET /api/fft/snapshot`). La cadence est celle de la télémétrie de `pf-detect` (2 par seconde aujourd'hui).

### Choix du serveur, analyse, captures, localisation, journal et spectre (12 décembre, soir)

Ajouts seulement ; rien de renommé ni retiré.

**Analyse du signal (`detection.analysis`).** Le décodeur garde la `detection` même si l'analyse est mauvaise : il la retire si `family` est inconnue ou `t` n'est pas un nombre. `family` est acceptée avec des tirets ou des soulignés (`dji_ocusync` devient `dji-ocusync`). Bornes : `label` 160 caractères (vide : libellé de la famille), `modulation`, `videoStandard`, `channel` 40, `evidence` 8 phrases de 160 caractères, `confidence` ramenée entre 0 et 1, toute grandeur numérique non finie vaut `null`, `captureId` hors du motif `A-Z a-z 0-9 . _ -` (1 à 80) vaut `null`. `rangeSource`, `emission`, `isCalibrated`, `radialSpeedMs` (|v| ≤ 150 m/s) et `radialSpeedSigmaMs` (≥ 0) sont retirés s'ils sont mal formés.

- `tracks[].analysis` : la nouvelle analyse remplace la précédente si sa confiance est au moins égale, ou si la précédente a plus de 60 s. L'analyse jointe à un extrait I/Q rattaché à la piste compte aussi.
- Une piste `unknown` prend la signature de la famille (table de la partie B) quand la confiance est d'au moins 0,5 ; une entrée de journal `family-identified` l'annonce. Une famille nouvelle sur une piste déjà identifiée donne une entrée `info`, la signature ne change pas.
- `tracks[].reports[].rangeSource` vaut `null` quand `rangeM` est `null`. `radialSpeedMs` et `analysis` valent `null` quand le poste ne les donne pas.

**Extraits I/Q (`capture`).** Refusé, avec une erreur au poste, si `captureId`, `centerHz`, `rateHz` (> 0), `format` ou `dataB64` (base64 valide, 1 Mio décodé au plus) est mauvais. `note` est bornée à 160 caractères. Stockage : `sessions/captures/<captureId>.sigmf-data` (octets bruts) et `<captureId>.sigmf-meta` (SigMF 1.0.0, `core:datatype` `cu8`, `ci8` ou `ci16_le`, `core:frequency` = `centerHz`, annotation tirée de l'analyse, et la `CaptureRef` complète sous la clé `app-tactique:capture`, relue au démarrage). Plafond : 300 extraits et 300 Mo, les plus anciens (par `t`) sont effacés. Un même `captureId` renvoyé remplace le précédent.

- Rattachement : piste de la même bande que `freqHz` (à défaut `centerHz`), la plus proche en fréquence, encore vivante ou perdue depuis 15 s au plus. Sinon `trackId` vaut `null`. Aucune piste n'est créée.
- `tracks[].captureCount` : nombre d'extraits gardés rattachés à la piste.
- `GET /api/captures` (le plus récent d'abord, `?trackId=` facultatif), `GET /api/captures/{id}/data` et `/meta` (404 si inconnu, 400 si l'identifiant est mal écrit), `DELETE /api/captures/{id}` (`{"deleted": id}`, entrée `purge` au journal).
- Rejeu : l'extrait est rejoué et indexé en mémoire, rien n'est écrit sur le disque, ses routes `data` et `meta` répondent 404.

**Localisation.**

- Distance de poste : chaque relevé de moins de 12 s avec `rangeM` entre dans la fusion comme un anneau (écart en logarithme de la distance oblique, cible supposée à `fusion.assumedAltM`, écart-type `ln(1 + rangeSigmaM / rangeM)`, 0,7 sans `rangeSigmaM`, 10 % de valeurs aberrantes tolérées). Un anneau seul ne produit jamais de position : il faut un deuxième anneau, un relèvement ou deux niveaux reçus. `fusion.useRanges` (facultatif, vrai par défaut) coupe cet apport ; `estimate.inputs.ranges` compte les anneaux utilisés.
- Âge des mesures : l'incertitude d'un relèvement ou d'un anneau grandit avec son âge (cible supposée à 5 m/s). Un téléphone qui se déplace compte pour plusieurs points d'écoute : ses relevés des 20 dernières secondes sont regroupés par tranches de 60 m (distance de décorrélation de l'ombrage).
- Relèvement : écart-type au moins égal au quart de l'ouverture du lobe de l'antenne directive du poste.
- `estimate.regions` (facultatif) : `{"p50": [[lon, lat], …][], "p90": …}`, contours des zones qui contiennent 50 % et 90 % de la probabilité, calculés sur la même grille que la carte de chaleur. Six contours au plus par niveau, 97 points au plus par contour, contour fermé.
- `tracks[].trail` : position publiée, un point quand elle a bougé de 5 m au moins, 150 points au plus. La position publiée n'est pas lissée : un filtre de lissage essayé dégradait l'erreur de 5 à 30 % selon les scénarios.
- `tracks[].speedMs`, `courseDeg` : déplacement de la position sur les 20 dernières secondes (12 s au moins), donné seulement s'il dépasse à la fois 30 m et le CEP50 courant, et jamais quand la distribution a plusieurs sommets. `null` sinon.
- `tracks[].lastSeenT` : dernière détection ou dernière écoute qui entend la piste (pistes `k-`), dernier relevé (pistes `m-`).

**Rapprochement avec un drone annoncé (Remote ID).** Pour une piste `k-` vivante en 2,4 ou 5,8 GHz, une annonce est candidate si elle a une position de moins de 5 s, n'est pas suspecte, a une signature compatible (piste `dji` : constructeur DJI ou inconnu ; autre signature connue : pas DJI) et si toutes les mesures concordent : position annoncée dans la zone à 95 % de la piste (ou à moins de 200 m de l'estimation) et, pour chaque relevé avec distance, distance oblique entre le poste et la position annoncée à moins de 3 écarts-types de `rangeM`. Il faut au moins une de ces deux preuves. Une annonce va à une seule piste et une piste à une seule annonce (meilleur accord d'abord). Le rapprochement est pris après 3 secondes d'accord consécutives et lâché après 3 secondes de désaccord. La position d'une annonce devenue suspecte cesse d'être utilisée immédiatement ; le lien est défait 3 secondes plus tard.

| Ajout à `tracks[]` | Sens |
|---|---|
| `positionSource` | `mesurée` ou `annoncée` |
| `announcedUasId` | identifiant du drone annoncé rapproché, sinon `null` |

Piste rapprochée : `estimate.lat` et `lon` = position annoncée ; CEP, ellipse, contours et carte de chaleur restent ceux de la mesure (CEP50 15 m et CEP90 30 m quand la mesure seule n'a pas de position) ; `vendor` et `model` de l'annonce si la piste n'en a pas ; `speedMs` et `courseDeg` annoncés s'ils existent. La vérification d'usurpation compare toujours l'annonce à la mesure seule.

**Journal persistant.** Toute entrée du journal d'événements devient une `JournalEntry` ; `events` de l'état est inchangé. Les relèvements (`bearing`) et les demandes de flux I/Q (`iq-request`) ne sont pas gardés dans le journal persistant. Fichier `sessions/journal/journal-AAAA-MM-JJ.jsonl` (date locale), une entrée par ligne, écrit en ajout, 50 Mo par jour (au-delà, une entrée `journal-full` en mémoire et plus rien sur le disque ce jour-là). Les 20 000 dernières entrées restent en mémoire et sont relues au démarrage.

| `kind` | Quand |
|---|---|
| `track-opened`, `track-confirmed`, `track-lost`, `track-revived`, `track-forgotten` | cycle de vie d'une piste (`k-` et `m-`) |
| `signature-identified`, `family-identified` | signature tirée d'une détection, famille tirée d'une analyse |
| `model-identified` | constructeur ou modèle d'une piste connu ou changé |
| `remoteid-new`, `remoteid-suspect`, `remoteid-coherent`, `remoteid-expired` | annonces Remote ID |
| `remoteid-linked`, `remoteid-unlinked` | rapprochement d'une piste radio et d'un drone annoncé |
| `drone-first-seen`, `drone-lost`, `drone-merged`, `drone-track-attached` | registre des drones |
| `node-online`, `node-offline`, `node-forgotten` | postes |
| `capture-received` | extrait I/Q reçu |
| `target-approaching` | distance d'une piste au poste le plus proche (relevé de distance, ou estimation dont le CEP50 vaut au plus la moitié de la distance) qui passe sous 500, 250 puis 100 m, réarmée au-dessus de 1,3 fois le seuil ; ou vitesse radiale d'approche de plus de 2 m/s, réarmée quand elle repasse à 0 |
| `purge` | pistes remises à zéro, registre vidé, journal d'écoute purgé, extrait effacé |
| `general` | tout le reste (ordres, enregistrement, rejeu, points de capture) |

- `GET /api/journal` : `since` (millisecondes ou date ISO), `level` et `kind` (listes séparées par des virgules), `q` (mots cherchés, sans casse, dans le texte, le type et les identifiants), `limit` (défaut 500, au plus 5 000). `total` compte toutes les entrées qui correspondent.
- `GET /api/journal.csv` : mêmes filtres (5 000 entrées par défaut), colonnes `horodatage;t_ms;niveau;type;piste;poste;drone;texte`, point-virgule, UTF-8 avec BOM, cellule qui commence par `=`, `+`, `-` ou `@` préfixée d'une apostrophe.
- Le journal est celui du direct, même pendant un rejeu.

**Historique d'une piste.** `GET /api/tracks/{trackId}/history` : `{"samples": TrackSample[]}` du plus ancien au plus récent, 2 400 au plus, gardés 15 minutes après la disparition de la piste (404 ensuite ou si la piste est inconnue). Deux sortes d'échantillons : un niveau par poste à chaque nouveau relevé ou chaque seconde d'écoute qui entend la piste (`rssiDb`, `snrDb`, `rangeM` ; `lat`, `lon`, `errorM` à `null`), et une position par seconde avec `nodeId` = `"fusion"` (`lat`, `lon`, `errorM` ; niveaux à `null`). Pendant un rejeu, l'historique est celui de la session rejouée.

**Flux de spectre (partie D).** Le décodeur refuse un `spectrum` de plus de 1 024 cases, garde les 16 premières marques valides (`freqHz` > 0, `bwHz` ≥ 0, `label` 40 caractères) et retire une `band` hors du motif `A-Z a-z 0-9 . _ -` (1 à 16). `watchSpectrum` : `nodeIds: null` = tous les postes, liste = ces postes, liste vide = aucun ; un écran qui n'a jamais envoyé `watchSpectrum` ne reçoit rien (avant, tous les écrans recevaient tout). Limite : une image par poste et par bande toutes les 100 ms (sans `band`, la bande est repérée par `centerHz`), le surplus est jeté. À l'abonnement, l'écran reçoit aussitôt la dernière image de moins de 30 s de chaque bande des postes demandés. Rien n'est écrit sur le disque.

**Simulateur.** Les stations simulées de classe `sdr-wide` joignent à leurs `detection` une distance passive (`rangeSource: "passive"`) : vraie distance oblique multipliée par une erreur log-normale de 8 dB (facteur 2,1 à un écart-type), dont un biais fixe par couple poste-émetteur et une petite part tirée à chaque mesure. `rangeSigmaM` correspond à cette erreur.

**Déploiement.** `deploiement/mise-a-jour.sh` n'envoie ni `sessions/journal` ni `sessions/captures` et ne les efface pas sur le serveur (seuls `src`, `public`, `scripts`, `tests` et `deploiement` sont remplacés). Le code des extraits est dans `src/server/iqCaptures/` : un dossier nommé `captures` serait exclu de l'archive par la règle `--exclude captures` du script.

**Compression du WebSocket : retirée.** L'extension `permessage-deflate` a été activée le 12 décembre de 19 h 16 à 20 h 46, puis retirée : l'application Android (OkHttp 4.12) ne recevait plus qu'un message après la négociation, puis coupait la liaison au bout de 40 s faute de réponse à ses pings. Ne pas la réactiver sans un essai avec OkHttp (`pingInterval` de 20 s, 65 s de connexion au moins).

## Caméras : position et champ de vision (12 décembre, 21 h)

Des caméras fixes filment la zone (téléphones posés par l'équipe vidéo). La plateforme les place sur la carte avec leur champ de vision, et dit quelles pistes passent dans quel champ. Ajouts seulement ; rien de renommé ni retiré.

### Objet `CameraPost`

| Champ | Sens |
|---|---|
| `cameraId` | identifiant stable, 1 à 40 caractères parmi `a-z 0-9 -`. Absent à la création : tiré du nom (`iPhone 15` → `iphone-15`), suffixé `-2`, `-3`… s'il est déjà pris |
| `name` | nom affiché, 1 à 40 caractères |
| `lat`, `lon` | position WGS84, degrés décimaux |
| `heightM` | hauteur de l'objectif au-dessus du sol, mètres, ou `null` |
| `headingDeg` | azimut de l'axe optique, degrés depuis le nord géographique, sens horaire, ramené dans `[0 ; 360[`. `null` = orientation pas encore réglée |
| `hfovDeg` | angle de champ horizontal, de 1 à 179 degrés. Défaut 65 (objectif principal de téléphone tenu à l'horizontale ; environ 40 tenu à la verticale) |
| `rangeM` | portée dessinée, de 5 à 5 000 m. Défaut 150. Ce n'est pas une limite physique, seulement la longueur du secteur tracé et de la zone « dans le champ » |
| `note` | texte libre, 160 caractères au plus, ou `null` |
| `updatedT` | dernière modification, millisecondes |

32 caméras au plus.

### État et commandes

- `state.cameras` : liste des `CameraPost`, triée par nom. Envoyée à tous les écrans et aux téléphones. Ce sont toujours les caméras du direct, même pendant un rejeu.
- Commande d'écran `{"action": "setCamera", "camera": CameraInput}` : crée la caméra si `cameraId` est absent ou inconnu, sinon la remplace. Les champs facultatifs absents prennent leur défaut à la création, et gardent leur valeur à la modification.
- Commande d'écran `{"action": "removeCamera", "cameraId": "…"}`.
- Une commande refusée (champ hors bornes, 33e caméra) ne change rien et renvoie l'erreur habituelle à l'écran qui l'a envoyée.

### Routes (jeton exigé)

| Route | Rôle |
|---|---|
| `GET /api/cameras` | `{"cameras": CameraPost[]}` |
| `PUT /api/cameras` | corps `{"cameras": CameraInput[]}` : remplace toute la liste d'un coup (import de la configuration de l'équipe vidéo). 400 avec `{"error": "…"}` si une caméra est invalide, et rien n'est changé |

### Pistes dans le champ

- `tracks[].inViewOf` : `[{"cameraId": "iphone-15", "distanceM": 38, "offAxisDeg": -12}]`. `offAxisDeg` est l'écart entre l'axe de la caméra et la direction de la piste, négatif à gauche de l'axe, positif à droite. Liste vide quand aucune caméra ne voit la piste.
- Une piste est dans le champ d'une caméra si elle a une position (`estimate`), si la caméra a une orientation, si la distance au sol est au plus `rangeM` et si `|offAxisDeg|` est au plus `hfovDeg / 2`.
- Hystérésis : entrée après 2 s consécutives dans le champ, sortie après 3 s consécutives dehors.
- Journal : `camera-enter` et `camera-leave` (niveau `info`, avec `trackId`), par exemple « Piste k-2 entre dans le champ de la caméra iPhone 15 (38 m, 12° à gauche de l'axe) ». Ces deux entrées servent à retrouver l'instant dans la vidéo. Création, modification et retrait d'une caméra : type `general`.
- Limite à garder en tête : la position d'une piste est connue à 60–150 m près alors que les caméras sont à quelques dizaines de mètres les unes des autres. « Dans le champ » veut dire « à regarder dans cette vidéo », pas « visible à coup sûr ».

### Stockage

`sessions/cameras.json`, écrit de façon atomique à chaque changement, relu au démarrage. Le script de déploiement ne l'envoie pas et ne l'efface pas.

### Choix du serveur, caméras

- `PUT /api/cameras` : une caméra dont l'identifiant (donné ou tiré du nom) existait déjà garde ses champs facultatifs absents, comme `setCamera`. Réimporter la configuration de l'équipe vidéo (positions seules) n'efface donc pas les azimuts réglés à la main.
- `heightM` accepté de −100 à 1 000 m. Un `cameraId` donné mais inconnu crée la caméra avec cet identifiant.
- Une piste `lost` compte comme hors du champ (elle en sort après 3 s). Une piste qui disparaît de la liste, ou une caméra retirée, efface l'état sans entrée de journal.
- Dans `inViewOf`, `distanceM` et `offAxisDeg` sont arrondis à l'unité et donnent la dernière mesure, y compris pendant les 3 s de grâce avant la sortie.
