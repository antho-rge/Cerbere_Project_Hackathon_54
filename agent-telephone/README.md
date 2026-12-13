# Agent téléphone seul (`phone-wifi`)

Un téléphone Android, sans aucun accessoire, devient un agent de la carte. Il envoie sa position et son cap, les Remote ID qu'il capte (Bluetooth 4, Bluetooth 5 longue portée, balise Wi-Fi, Wi-Fi NAN, et la balise française de signalement) et les points d'accès des drones Wi-Fi avec leur RSSI en dBm.

## Ce qu'un téléphone a le droit de faire

Légende des sources :
- **[D]** : page Dronetag ouverte aujourd'hui ;
- **[W]** : Wikipédia ouverte aujourd'hui ;
- **[J]** : méthode présente dans le framework Android 14, vérifiée ici avec `javap` sur le jar `android-all` de Robolectric (elle existe ; ce que le système en fait n'est pas vérifié) ;
- **[06]** : étude `Documentation/06-noeud-sans-sdr`, sources ouvertes la nuit dernière par un autre worker ;
- **[M]** : de mémoire, **non revérifié**.

Cet après-midi, le réseau du Mac bloquait developer.android.com, github.com, apple.com, MDN et Termux. Je n'ai donc pas pu rouvrir la doc officielle. Les cases [M] sont à confirmer.

| Ce qu'on veut lire | Android, app native | Android, page web (Chrome) | iPhone, app native | iPhone, page web |
|---|---|---|---|---|
| Scan Wi-Fi : SSID, BSSID, canal, RSSI | **Oui.** `WifiManager.startScan()` puis `getScanResults()` [06][J]. Permissions : `ACCESS_FINE_LOCATION`, `CHANGE_WIFI_STATE`, `NEARBY_WIFI_DEVICES` (Android 13+), localisation du système allumée [06][M]. | **Non**, aucune API web de scan Wi-Fi [06]. | **Non** pour une app ordinaire. Seul `NEHotspotHelper` s'en approche, et il demande un droit spécial d'Apple [M]. | Non. |
| Cadence du scan Wi-Fi | 4 scans par 2 min au premier plan depuis Android 9, 1 par 30 min en arrière-plan [06]. L'option développeur « Limitation de la recherche Wi-Fi » (Android 10+) lève la limite [06]. Mesure à refaire sur place : un scan prend 2 à 4 s. | | | |
| Éléments d'information des balises (Remote ID en balise Wi-Fi, balise française) | **Oui depuis Android 11.** `ScanResult.getInformationElements()`, API 30 [06][J]. Même cadence que le scan. | Non. | **Non.** Dronetag : « on iOS devices, the reception of Wi-Fi RID signals is restricted, resulting in the inability to detect drones using Wi-Fi for Remote ID, such as DJI drones » [D]. | Non. |
| Wi-Fi Aware (NAN) | **Oui si le téléphone a la fonction.** Fonction `FEATURE_WIFI_AWARE`, Android 8+. Abonnement passif au service `org.opendroneid.remoteid` [J]. Pas de RSSI ni de MAC dans l'API, la puissance est donc inconnue. Permissions : localisation, ou `NEARBY_WIFI_DEVICES` sur Android 13+ [M]. | Non. | iOS 26 ajoute un framework Wi-Fi Aware, orienté appairage entre appareils. Je n'ai trouvé aucune trace d'une écoute passive d'un service arbitraire : compter **non** [M]. | Non. |
| Publicités Bluetooth (Remote ID BT4 legacy, service data 0xFFFA) | **Oui**, `BluetoothLeScanner`, en continu. Permissions : `BLUETOOTH_SCAN` **sans** `neverForLocation` (ce drapeau filtre des balises), plus la localisation [M]. Au plus 5 démarrages de scan par 30 s ; écran éteint, seuls les scans filtrés continuent [M]. | Drapeau expérimental seulement : `requestLEScan`, voir la section « Voie web » [06]. | **Oui** : Dronetag dit que l'iPhone reçoit le Remote ID en Bluetooth [D]. | Non : Safari n'a pas Web Bluetooth [M]. |
| Bluetooth 5 longue portée (coded PHY) | **Oui si la puce le fait** : `BluetoothAdapter.isLeCodedPhySupported()`, puis `ScanSettings.setLegacy(false)` et `setPhy(PHY_LE_ALL_SUPPORTED)` [J][06]. | Non. | Aucune API pour choisir le coded PHY : à considérer comme non [M]. | Non. |

**Verdict sur vos hypothèses.**
- « Une page web seule ne peut pas scanner le Wi-Fi » : **confirmé**.
- « L'iPhone ne donne rien en Wi-Fi » : **confirmé** [D].
- « Très peu en Bluetooth » : **à nuancer**. L'iPhone lit bien le Remote ID en Bluetooth 4 legacy, avec position, pilote et numéro de série [D]. Mais les DJI récents émettent surtout en Wi-Fi [06], et le Bluetooth 5 longue portée lui reste fermé.
- **Pour un téléphone seul, il faut un Android avec une app native**, et Android 11 ou plus pour le Remote ID en Wi-Fi.

Côté émission, la norme européenne prEN 4709-002 impose trois transports : Bluetooth 5 longue portée, balise Wi-Fi et NAN. Le Bluetooth 4 legacy y est facultatif [W]. Le Wi-Fi émet sur les canaux 6 (2,4 GHz) et 149 (5 GHz) [W].

## Ce qui est livré

| Brique | Chemin | État |
|---|---|---|
| Décodeur Remote ID en Kotlin, porté du décodeur Python : Basic ID, Location, Self ID, System, Operator ID, Auth, pack, service data BLE, éléments d'information, trame et service info NAN | `android/coeur/src/main/kotlin/fr/hackathon54/coeur/remoteid/` | **31 tests JUnit verts**, sur les vecteurs `noeud-wifi-ble/vecteurs/vectors.json` (copiés dans `coeur/src/test/resources`) |
| Décodeur de la balise française de signalement (OUI 6A:5C:35, type 1, TLV) | `remoteid/FrenchBeacon.kt` | testé en aller-retour seulement. **Format écrit de mémoire**, jamais confronté à une vraie balise. |
| Agrégation, limitation de débit, réponse aux tâches `amplitude`, messages du protocole, horloge, adresse serveur | `android/coeur/src/main/kotlin/fr/hackathon54/coeur/` | testé |
| App Android (Activity + service de premier plan + WebView de la carte + scan QR) | `android/app/` | **compile** contre le framework Android 14 (types vérifiés). **Aucun APK produit, jamais lancée sur un téléphone.** |
| Simulateur de N téléphones `phone-wifi` (Bun) | `simulateur/simuler.ts` | essayé contre le vrai serveur |
| Voie de secours Termux (Node, sans dépendance) | `termux/agent-termux.mjs` | essayé contre le vrai serveur, avec de fausses commandes Termux |
| Préparation et vérification locales (JDK, kotlinc, JUnit, `android-all`) | `outils/preparer.sh`, `outils/verifier.sh` | fonctionnent sur ce Mac |

### Ce que fait l'app

- **Écran** : adresse du serveur (saisie ou QR), nom de l'agent, période du scan Wi-Fi, boutons Démarrer, Arrêter, Options dév., Batterie, Carte. En dessous :
  - un état en direct : connexion, horloge, GPS, compteurs de scans acceptés et refusés, points d'accès, trames Remote ID, erreurs, drones vus ;
  - la carte de l'équipe dans une WebView, ouverte en écran de commandement (`/?agent=ecran&vue=commandement&sw=0`).
- **Lien profond** `agentdrone://connecter?serveur=<adresse>` : remplit l'adresse, par exemple depuis un QR qui le contient.
- **Écran allumé** (`FLAG_KEEP_SCREEN_ON`) et **service de premier plan** (types `location|connectedDevice`, verrou de veille partiel), pour que les scans continuent écran éteint.
- **Wi-Fi** : `startScan()` toutes les 30 s par défaut, soit 4 par 2 min. Descendez à 5 s une fois la limitation levée. Chaque résultat récent (moins de 15 s) est examiné :
  - l'élément vendeur ASTM `FA:0B:BC` est décodé comme le Remote ID ;
  - sinon l'élément de la balise française ;
  - sinon le SSID et l'OUI sont comparés à la table des drones Wi-Fi, la même que `noeud-wifi-ble`.
- **BLE** : scan continu à faible latence, filtré sur la service data `0xFFFA` qui commence par `0x0D` (ce filtre permet le scan écran éteint). Legacy et longue portée quand la puce le permet. Un paquet reçu en coded PHY est marqué `ble5lr`. Le scan redémarre toutes les 10 min, car Android dégrade les scans trop longs [M].
- **NAN** : `WifiAwareManager.attach`, puis `subscribe` au service `org.opendroneid.remoteid`. Chaque `onServiceDiscovered` passe la service info (compteur + pack) au décodeur.
- **Position** : GPS à 1 Hz, réseau en secours. Cap = azimut du haut du téléphone, tiré du vecteur de rotation et corrigé de la déclinaison magnétique (nord géographique). Tangage = élévation du haut du téléphone.

### Point de capture

Un PC avec SDR n'a pas de GPS : le téléphone lui prête sa position (`PROTOCOLE.md`, section « Point de capture et antenne d'un poste »).

1. Démarrez l'agent : l'envoi passe par sa connexion WebSocket. Sinon l'écran affiche « Démarrez l'agent d'abord ».
2. Allez à l'antenne du PC, touchez « Point de capture ».
3. Choisissez le poste (lu sur `GET /api/stations`) et l'antenne branchée (`GET /api/antennes`, ou une liste intégrée de trois antennes si le serveur ne répond pas). Nommez le point (« Point HH:mm » par défaut).
4. Antenne directive : alignez le haut du téléphone sur l'axe de l'antenne ; le cap moyen pendant la mesure part dans `aimAzimuthDeg`. Antenne omni : `aimAzimuthDeg` vaut `null`.
5. « Marquer ici » : 5 s immobile. Les positions sont moyennées avec un poids 1/précision², celles de plus de 30 m écartées s'il en reste de meilleures. La précision affichée est celle d'une mesure typique, pas divisée par le nombre de points, car les erreurs GPS d'une même minute sont corrélées.
6. Le téléphone envoie `setCapturePoint`, puis relit `/api/stations` : « Point enregistré pour … » avec les coordonnées du serveur, ou la raison du refus (`error`).
7. « Effacer le point » demande une confirmation, puis envoie `clearCapturePoint`.

Calcul et messages : `coeur/.../CapturePoint.kt` et `Protocol.setCapturePoint`, testés. Écran : `app/.../CapturePointActivity.kt`.

### Messages envoyés

Les messages sont identiques à ceux du simulateur et suivent `PROTOCOLE.md`, section « Ajouts du 12 décembre ».

- **`hello`** : `kind: "phone"`, `agentClass: "phone-wifi"`.
  - `caps.radios` vaut `["wifi","ble"]` selon ce qui est allumé ; `caps.calDbm` vaut 0, donc les RSSI sont en dBm ; `caps.remoteId` vaut `true`.
  - Champs ajoutés : `bleLongRange`, `wifiAware`, `wifiInformationElements`, `app`.
- **`pose`** : 1 Hz.
- **`ping`** : toutes les 10 s ; chaque `pong` donne un `clock`. Le champ `t` des messages est corrigé de cet offset.
- **`detection`** :
  - `source: "remoteid"`, avec `transport` (`ble4`, `ble5lr`, `wifi-beacon`, `wifi-beacon-fr`), `mac` et `uasId` ;
  - ou `source: "wifi-ap"`, avec `mac`, `ssid`, `vendor`, `model` et `reason`.
  - Au plus une par émetteur et par seconde. `snrDb` = RSSI + 97.
- **`remoteid`** : envoyé à chaque Location, au plus deux fois par seconde. En NAN, la puissance est inconnue : `rssiDb` vaut -100 et `isRssiKnown` vaut `false`, sans `detection`.
- **`amplitude`** : envoyé pendant une tâche `amplitude` du serveur, un échantillon par détection dans la bande demandée.

## Construire l'APK

**Rien n'a été compilé en APK sur ce Mac.** J'ai essayé d'installer une chaîne locale dans `.outils/`. Le réseau de la machine laisse passer Maven Central et Amazon Corretto, mais bloque dl.google.com (SDK Android), maven.google.com (plugin Android de Gradle, d8, aapt2) et github.com (vers où services.gradle.org redirige pour Gradle). Il n'y a donc ni Gradle, ni SDK, ni aapt2, ni d8.

Ce qui a été fait à la place, en 15 min de calcul :
```sh
cd agent-telephone
./outils/preparer.sh
./outils/verifier.sh
```
`preparer.sh` télécharge dans `.outils/` : JDK Corretto 17, compilateur Kotlin 2.0.21, JUnit, OkHttp, ZXing, et le framework Android 14 de Robolectric (`android-all`). Ce sont environ 700 Mo, dont 190 Mo d'archive du JDK que vous pouvez supprimer après extraction. Rien n'est installé sur le système.

`verifier.sh` compile le cœur, lance les 31 tests et compile toute l'app contre le framework Android 14. Attendu : `OK (31 tests)` puis `application : compilation Kotlin réussie`. Limite : `android-all` expose aussi des API cachées. Une API cachée utilisée par erreur passerait ici et casserait dans Android Studio. Je n'en utilise pas à ma connaissance.

### Sur un PC Windows avec Android Studio (procédure retenue)

1. Installez Android Studio, version 2024.2 ou plus récente. Il embarque son JDK.
2. **File > Open**, puis choisissez le dossier `agent-telephone/android` (pas son parent).
3. Laissez la synchronisation Gradle télécharger Gradle 8.10.2, le plugin Android 8.7.3, Kotlin 2.0.21, OkHttp 4.12.0 et `zxing-android-embedded` 4.3.0. Il faut Internet, compter 5 à 15 min la première fois.
   - Si Studio propose de mettre à jour le plugin Android, acceptez.
   - Si la synchronisation se plaint de l'absence de `gradle-wrapper.jar` (je n'ai pas pu le télécharger), allez dans **Settings > Build Tools > Gradle**, mettez « Distribution » sur « Wrapper » ou « Local installation ». Vous pouvez aussi lancer `gradle wrapper` si Gradle est installé.
4. Tests du décodeur : panneau Gradle, `coeur > Tasks > verification > test`, ou `gradlew :coeur:test` dans le terminal de Studio. Attendu : 31 tests verts.
5. APK : **Build > Build App Bundle(s) / APK(s) > Build APK(s)**. Fichier produit : `android/app/build/outputs/apk/debug/app-debug.apk`.
6. Installation :
   - téléphone en USB avec le débogage USB activé, puis bouton ▶ de Studio ou `adb install -r app-debug.apk` ;
   - ou copiez l'APK sur le téléphone (câble, Drive, messagerie) et ouvrez-le, en autorisant « Installer des applis inconnues » pour l'appli qui l'ouvre.
7. Ensuite, n'importe quel PC de l'équipe peut distribuer le même APK aux autres téléphones : c'est un APK de débogage, signé avec la clé de débogage du PC.

## Réglages à faire sur chaque téléphone

1. **Android 11 ou plus**, sinon le Remote ID en Wi-Fi est illisible. L'app le signale dans son état.
2. **Localisation du système allumée.** Sans elle, ni scan Wi-Fi, ni BLE, ni NAN.
3. **Wi-Fi et Bluetooth allumés**, même sans réseau Wi-Fi connecté. Les données passent par la 4G. Évitez de faire du téléphone un point d'accès (partage de connexion) : sur beaucoup de modèles, cela coupe le scan Wi-Fi et le NAN [M].
4. Au premier « Démarrer », acceptez :
   - **Position** : « exacte », « pendant l'utilisation de l'appli » ;
   - **Appareils à proximité** (Bluetooth et Wi-Fi) ;
   - **Notifications**.
5. **Lever la limitation du scan Wi-Fi.**
   - Réglages > À propos du téléphone : touchez 7 fois « Numéro de build ».
   - Puis le bouton « Options dév. » de l'app, ou Réglages > Système > Options pour les développeurs : désactivez **« Limitation de la recherche Wi-Fi »** (« Wi-Fi scan throttling »).
   - Remettez la période à **5 s** dans l'app et redémarrez l'agent.
6. **Économie d'énergie** :
   - bouton « Batterie » de l'app, choisir « Autoriser » ou « Non restreinte » ;
   - Samsung : Batterie > Limites d'utilisation en arrière-plan, ajoutez l'agent aux « Applications jamais en veille » ;
   - Xiaomi : Autostart activé et « Pas de restrictions ».
   - Coupez le mode économie d'énergie général.
7. **Adresse du serveur**, au choix :
   - `bun run dev` sur un PC du même réseau, puis saisir `192.168.x.y:8780` (le port 8780 est ajouté si absent) ;
   - `bun run tunnel` pour la 4G, puis scanner le QR du serveur ;
   - en `bun run lan`, le certificat auto-signé sera refusé par l'app : utilisez `dev` ou `tunnel`.

## Voie de secours sans construction : Termux

Pour avoir au moins les points d'accès de drones et leur RSSI sans compiler l'app.

1. Installez **Termux** et **Termux:API** depuis F-Droid. Prenez les deux sur la même source : les versions du Play Store ne vont pas ensemble.
2. Dans Termux : `pkg install nodejs-lts termux-api`. Accordez la localisation à Termux:API, puis lancez une fois `termux-location` et `termux-wifi-scaninfo` pour faire apparaître les demandes de permission.
3. Récupérez le script :
   - sur le PC : `cd agent-telephone/termux && python3 -m http.server 8000` ;
   - sur le téléphone : `curl -O http://<ip-du-pc>:8000/agent-termux.mjs`.
4. Lancez :
   ```sh
   node agent-termux.mjs --serveur ws://<ip-du-serveur>:8780/ws --nom Alpha --periode 10
   ```
   Ajoutez `--tous` pour envoyer aussi les points d'accès ordinaires (à éviter : la carte se remplit).

**Ce que cette voie ne voit pas** :
- aucun Remote ID en Bluetooth (Termux:API ne scanne pas le BLE) ;
- aucun NAN ;
- aucune position annoncée en balise Wi-Fi : sans les éléments d'information, un DJI apparaît seulement comme le point d'accès `RID-<série>`, sans sa position ni celle du pilote ;
- pas de cap (la pose n'a un `headingDeg` qu'en marchant, tiré du GPS).

Autre limite : `termux-wifi-scaninfo` lit, à ma connaissance, les **derniers résultats** du système sans déclencher de scan [M]. Pour forcer des scans fréquents, laissez l'écran Réglages > Wi-Fi ouvert : la plupart des téléphones y scannent toutes les 10 s environ.

Essai fait ici, avec de fausses commandes Termux (`AGENT_CMD_WIFI`, `AGENT_CMD_LOCALISATION`) contre le vrai serveur : le nœud apparaît en `phone-wifi` à sa position, et les pistes Tello et Anafi s'ouvrent.

## Voie web : la page Web Bluetooth vaut-elle d'être intégrée ?

**Non, pas dans le produit.** La page `noeud-wifi-ble/web/index.html` sert de démonstration, rien de plus :
- elle ne voit que le BLE legacy, jamais le Wi-Fi ni le BLE longue portée ;
- elle demande un drapeau expérimental de Chrome, une page en HTTPS au premier plan, l'écran allumé et un geste de l'utilisateur à chaque lancement ;
- le scan web n'avance plus depuis des années [06] ;
- elle ne marche pas sur iPhone.

L'app native couvre tout cela et plus. Si l'équipe n'arrive pas à construire l'APK, ajoutez au mieux un lien « Essai Bluetooth (Chrome Android) » dans la vue opérateur, affiché seulement si `navigator.bluetooth?.requestLEScan` existe.

Pour l'activer sur un téléphone :
1. Chrome Android : ouvrez `chrome://flags/#enable-experimental-web-platform-features`, mettez **Enabled**, puis **Relaunch**.
2. Servez la page en HTTPS : par exemple, copiez-la dans le dossier `public/` de l'app et passez par `bun run tunnel`.
3. Allumez la localisation et le Bluetooth. Autorisez Chrome pour les « Appareils à proximité ».
4. Touchez « Lancer le scan » et acceptez la demande. Gardez l'écran allumé, page au premier plan.

## Simulateur de téléphones

```sh
cd agent-telephone
bun run simulateur/simuler.ts --serveur ws://localhost:8780/ws --telephones 4 --duree 30 --periode-wifi 30
```

Options : `--lat`, `--lon` (défaut : plateau de Malzéville), `--rayon` (distance des téléphones au centre, 250 m par défaut), `--silencieux`.

Chaque téléphone se promène autour de sa place. Il envoie les mêmes messages que l'app : `hello`, `pose` 1 Hz, `ping`/`clock`, `detection`, `remoteid`, et des `amplitude` s'il reçoit une tâche. Le monde simulé contient :
- un drone en BLE legacy qui tourne en rond ;
- un drone en balise Wi-Fi, vu au rythme des scans ;
- un drone en BLE longue portée qui **annonce une position décalée de 700 m vers le nord** (usurpation) ;
- un Tello, vu comme point d'accès.

RSSI : log-distance, exposant 2,2, avec 4 dB de bruit ; un téléphone trop loin ne voit rien.

**Essai de bout en bout fait** contre le vrai serveur, lancé avec `bun run src/server/main.ts --port 8795 --quiet` : 4 téléphones pendant 35 s, scan Wi-Fi toutes les 10 s.
- Envoyés : 4 `hello`, 140 `pose`, 286 `detection`, 270 `remoteid`, 16 `ping`, 16 `clock`. Reçus : 4 `welcome`, 16 `pong`, 244 `state`.
- **Aucune erreur serveur.**
- Les 4 nœuds figurent dans `state` avec `agentClass` `phone-wifi`.
- 4 pistes confirmées : trois `remoteid` et un `wifi-ap` Tello.
- 3 drones annoncés, chacun vu par 4 téléphones. **Le drone usurpateur est marqué `isSuspect: true`**, les deux autres non.
- Aucune tâche `amplitude` reçue : le serveur actuel n'en envoie pas aux pistes ouvertes par MAC.
- Entre deux essais, le serveur de test s'est arrêté seul, sans message dans son journal ; un autre worker modifiait l'app au même moment. Relancé, un second essai (3 téléphones, 20 s) a donné le même résultat. Le serveur a ensuite été arrêté, le port 8795 est libre.

## Ce qui n'a pas été essayé sur un vrai téléphone

Tout le code Android :
- permissions et leurs refus ;
- service de premier plan sous Android 14 ;
- comportement de `startScan()` et de la limitation ;
- présence réelle de l'élément vendeur ASTM dans `getInformationElements()` sur un DJI ;
- filtre BLE sur service data écran éteint ;
- coded PHY ;
- NAN : rappel de `onServiceDiscovered` à chaque mise à jour de la service info, non garanti ;
- cap tiré du vecteur de rotation ;
- WebView de la carte ;
- scan QR ZXing.

S'y ajoutent :
- la voie Termux sur un vrai Termux, en particulier les noms de champs de `termux-wifi-scaninfo`, lus avec tolérance : `rssi` ou `level`, `frequency_mhz` ;
- le décodeur de la balise française face à une vraie balise.

## Essais à faire en premier sur place

| # | Matériel | Durée | Attendu | Décision |
|---|---|---|---|---|
| 1 | Un Android 11+, l'APK | 5 min | L'état affiche « Serveur : connecté », un GPS à moins de 10 m, un cap qui suit la rotation. Le nœud apparaît sur la carte en `phone-wifi`. | Si le cap est faux de plus de 20°, réglez l'axe dans l'app web ou ignorez le cap. |
| 2 | Même téléphone, limitation active puis levée | 2 × 2 min | Avec la limitation : environ 4 scans acceptés par 2 min, les autres refusés. Sans elle, à 5 s : refusés reste à 0. | Si la limitation ne se lève pas (option absente chez certains fabricants), gardez 30 s. |
| 3 | Un second téléphone en point d'accès nommé `DRONE-TEST` | 10 min | Une piste `wifi-ap` « drone jouet Wi-Fi » apparaît. Le RSSI baisse en s'éloignant (10, 50, 100, 200 m). | Notez la portée et l'écart de RSSI entre deux téléphones côte à côte : c'est l'erreur de calibration de la fusion. |
| 4 | Un drone Remote ID (DJI C1/C2), plus l'app OpenDroneID ou Drone Scanner comme témoin sur un autre Android | 15 min | « Drones : <numéro de série> » dans l'état. Sur la carte, drone annoncé et pilote. Transport `wifi-beacon` pour un DJI. | Si le témoin voit le drone et pas l'agent, consultez « Remote ID décodés » et « erreurs », et rapportez le modèle de téléphone. |
| 5 | Même drone, écran du téléphone éteint | 10 min | Les compteurs BLE et Wi-Fi continuent de monter. | Sinon, revoyez l'économie d'énergie (réglage 6) ou gardez l'écran allumé. |
| 6 | Portée : un opérateur s'éloigne du drone posé moteur coupé, Remote ID actif | 15 min | Notez la distance du dernier message par transport (BLE, Wi-Fi). | Placez les téléphones pour couvrir la zone selon cette portée. |
| 7 | Un Parrot Anafi (signalement français) s'il y en a un | 5 min | Transport `wifi-beacon-fr` avec la position. | Si rien n'est décodé alors que le SSID est vu, corrigez `FrenchBeacon.kt` : son format est à vérifier. |

## Référence

- opendroneid/receiver-android (Apache 2.0), l'app de référence, lisait les éléments d'information des balises, le NAN et le BLE de la même façon (voir l'étude 06). Je n'ai pas pu rouvrir son code aujourd'hui : github.com et son miroir gitee étaient bloqués. Le portage Kotlin suit donc le décodeur Python de `noeud-wifi-ble`, lui-même vérifié contre opendroneid-core-c.
- Dronetag, limites de réception : https://help.dronetag.com/drone-scanner (ouvert aujourd'hui). Cette page renvoie à la liste des téléphones testés : https://github.com/opendroneid/receiver-android/blob/master/supported-smartphones.md (non ouverte, réseau bloqué). **À consulter avant de choisir les téléphones.**
- Wikipédia, Remote ID, transports et canaux : https://en.wikipedia.org/wiki/Remote_ID (ouvert aujourd'hui).
