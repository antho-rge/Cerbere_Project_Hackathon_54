# Application tactique (serveur, simulateur, web app)

Le serveur central du hackathon. Il reçoit les nœuds (vrais RTL-SDR, téléphones, nœuds simulés), orchestre le cycle de détection, fusionne les mesures en une position avec son incertitude et diffuse l'état aux écrans. La web app (carte, vue opérateur, vue commandement) est dans `src/client/`.

Contrat : `src/shared/protocol.ts` et `Recherche/PROTOCOLE.md` (v1 + section « Ajouts »).

## Démarrer en une commande

```bash
cd Recherche/Pocs/app-tactique
bun install && bun run demo
```

`demo` lance le scénario « mixte-24-58 » déjà en mouvement (cap du 12 décembre : 2,4 et 5,8 GHz, trois classes d'agents, Remote ID). Le terminal affiche l'adresse locale, l'adresse sur le réseau et un QR code.

| Commande | Effet |
|---|---|
| `bun run dev` | serveur sans scénario (simulation vide, prête pour un vrai téléphone ou un vrai nœud) |
| `bun run demo` | scénario « mixte-24-58 » |
| `bun run replay` | rejoue `sessions/exemple.jsonl` |
| `bun run session-exemple` | régénère `sessions/exemple.jsonl` (90 s de « mixte-24-58 », quelques secondes de calcul) |
| `bun run lan` | HTTPS avec certificat auto-signé + scénario « mixte-24-58 » |
| `bun run tunnel` | HTTPS public temporaire par cloudflared |
| `bun run usb` | téléphone Android branché en USB (`adb reverse`) |
| `bun test` | tous les tests |

Options de `src/server/main.ts` : `--scenario <id>`, `--replay <fichier>`, `--speed <x>`, `--tls`, `--port <n>` (défaut : variable `PORT`, sinon 8780), `--quiet` (sans QR). Variables d'environnement : `PORT`, `HOTE` (interface d'écoute, défaut toutes), `JETON` (accès protégé, voir plus bas).

Scénarios : `mixte-24-58`, `traversee`, `stationnaire-pilote`, `deux-drones`, `noeud-tombe`. Les quatre derniers sont ceux du 868 MHz, gardés tels quels. Zone par défaut : plateau de Malzéville, au nord-est de Nancy (48,7152 N, 6,2046 E), terrain ouvert d'environ 800 m.

## Ouvrir l'app sur un téléphone (trois chemins)

La géolocalisation et la boussole exigent un contexte sécurisé : HTTPS, ou `localhost`.

1. **USB, Android** : `bun run usb`. Le script vérifie `adb devices`, fait `adb reverse tcp:8780 tcp:8780`, démarre le serveur. Sur le téléphone, Chrome à `http://localhost:8780`. Ctrl+C retire la redirection. Prérequis : débogage USB activé.
2. **Même Wi-Fi, Android ou iPhone** : `bun run lan`. Un certificat auto-signé est créé dans `.certs/` (avec l'IP locale dans le certificat). Scanner le QR code, accepter l'avertissement du navigateur une fois. Sur iPhone, Safari demande parfois d'aller dans Réglages pour faire confiance au certificat : le tunnel est alors plus simple.
3. **Tunnel public, n'importe quel réseau (4G comprise)** : `bun run tunnel`. Il faut `brew install cloudflared`. Le script lance le serveur et un tunnel `trycloudflare.com`, affiche l'adresse publique et son QR code, et la donne au serveur (`/api/public-url`, accepté seulement depuis la machine). Ctrl+C ferme les deux. Aucun tunnel ne reste ouvert.

Démo avec un seul téléphone : ouvrir l'app, autoriser GPS et boussole, puis brancher un « SDR virtuel » depuis la vue opérateur (commande `attachVirtualSdr`, côté interface dans `src/client/views/operatorView.ts`). Le serveur crée un récepteur simulé collé au téléphone, qui entend les drones simulés selon la position et l'orientation réelles du téléphone. Si le téléphone est à plus de 3 km de la zone simulée, la simulation est amenée autour de lui ; si la simulation est vide (`bun run dev`), le scénario « traversée » est chargé autour de lui. Avec l'antenne « directive », tourner sur soi fait monter et descendre le signal.

## Brancher un vrai nœud RTL-SDR

Le nœud est dans `Recherche/Pocs/noeud-rtlsdr/` (Python, protocole v1).

```bash
cd Recherche/Pocs/noeud-rtlsdr
uv venv --python 3.12 && uv pip install -e '.[rtlsdr,dev]'
.venv/bin/python -m noeud.cli --serveur ws://<ip-du-serveur>:8780/ws --nom Alpha --apparie <nodeId du téléphone>
```

Sans clé branchée, ajouter `--source synthetique --scenario elrs`. Avec `bun run lan`, utiliser `wss://` et `--tls-non-verifie`. `--apparie` lie le nœud au téléphone de l'opérateur : le serveur lui applique la position et l'orientation du téléphone. Le `nodeId` du téléphone est affiché dans la liste des nœuds.

**Essai réel de ce matin** (serveur en « traversée », un faux téléphone qui envoie une pose, le nœud Python en source synthétique ELRS, 40 s) : le nœud s'annonce, reçoit des tâches `amplitude` centrées sur 864,325 MHz ± 1,2 MHz, envoie 64 messages `amplitude`, 6 `spectrum`, 2 `detection`, entre dans `confirmedBy` de la piste, reçoit une tâche `iq` (« Flux I/Q demandé à Python ») et envoie de l'I/Q (environ 48 Ko/s), repasse en `scan` quand vient son tour de veille. Le téléphone apparié reçoit le `feed` de son nœud (65 messages). Aucun message refusé. Limite vue : la source synthétique ne connaît pas la géométrie, ses niveaux faussent la fusion des nœuds simulés ; c'est normal pour un test de protocole.

## Serveur : types d'agents et Remote ID (12 décembre)

Ce qui a été ajouté au serveur pour le cap 2,4 / 5,8 GHz. Détail du contrat : `Recherche/PROTOCOLE.md`, sections « Ajouts du 12 décembre » et « Choix du serveur ».

```
téléphone / PC Wi-Fi ──remoteid──► AnnouncementBoard ── state.announced[] (drone, pilote, seenBy, traîne)
        │                │                 ▲ association (même mac / uasId, sinon piste par bande la plus proche)
        │                └─RSSI──┐         │ écart gapM, isSuspect (hors zone à 95 % > 5 s)
        └──detection+mac────────►IdentifiedTracks ── pistes m-<n> (une par MAC), fusion RSSI asynchrone pondérée par l'âge
SDR (HackRF, RSA306B) ──detection sans mac──► Orchestrator ── pistes k-<n> (bande + signature), tâches selon la capacité
```

| Ce qui est fait | Où |
|---|---|
| `agentClass` accepté dans `hello`, sinon déduit (règle du protocole), diffusé dans `state.nodes[i].agentClass` | `src/shared/agentClass.ts`, `src/server/registry.ts` |
| `remoteid` agrégé par `uasId` (ou `mac`), drone, pilote, `seenBy`, traîne, retiré après 30 s, journal à la première annonce | `src/server/announcements.ts` |
| Une piste par adresse MAC (`source`, `mac`, `label`, `uasId`), RSSI des `detection` et des `remoteid`, mesures lentes et irrégulières pondérées par l'âge, a priori de puissance pour les nœuds en dBm (un seul nœud donne déjà un anneau) | `src/server/identifiedTracks.ts`, `src/server/fusion/likelihood.ts` |
| Association annoncé / mesuré, `gapM`, `isSuspect` et alerte au journal | `src/server/announcements.ts`, `credibleLevelAt` dans `fusion/posterior.ts` |
| Planification par capacité : rien vers `phone-wifi`, `pc-wifi` seulement pour une piste Wi-Fi, SDR selon sa plage ; balayage 2,4 + 5,8 GHz ; 868 MHz seulement pour un RTL-SDR | `src/server/capability.ts`, `src/shared/bands.ts`, `src/server/orchestrator.ts` |
| Simulateur : agents `phone-wifi` (scan Wi-Fi toutes les 3 à 30 s, Remote ID BLE), `pc-wifi` (scan 2 à 5 s, amplitude en mode moniteur sur tâche), `sdr-wide` directifs (relèvements) ; émission `dji58` ; Remote ID simulé avec décalage d'usurpation ; `setEmitterRemoteId`, `addAgent.agentClass` | `src/server/sim/wifiListener.ts`, `sim/beacon.ts`, `sim/agent.ts`, `sim/world.ts` |
| Scénario `mixte-24-58` : DJI 5,8 GHz avec Remote ID honnête, Parrot Anafi en Wi-Fi sans Remote ID, drone 2,4 GHz qui annonce une position décalée de 400 m ; 4 téléphones, 1 PC Wi-Fi, 2 stations SDR directives | `src/server/sim/scenarios.ts` |
| Nœud déconnecté retiré après 60 s | `registry.forgetSilent` |
| `rssiDb` d'un nœud à la même échelle pour les détections et l'amplitude ; plancher du flux d'amplitude séparé du plancher du spectre | `registry.noteSignalLevel` |

Ce qu'on voit avec `bun run demo` (mesuré en simulation, 60 s) : 3 pistes SDR confirmées en moins de 5 s (Wi-Fi 2,4 GHz, DJI 2,4 GHz, DJI 5,8 GHz), relèvements des deux stations directives, 3 pistes `m-` (Anafi, deux balises Remote ID), 2 drones annoncés. L'usurpateur passe suspect vers 25 à 35 s (écart mesuré 280 à 370 m pour 400 m de décalage réel), le DJI honnête reste à 60 à 200 m et n'est jamais suspect.

Essai de bout en bout avec le nœud Python (fait le 12 décembre, serveur sur le port 8791, sans matériel) :

```sh
bun run src/server/main.ts --port 8791
cd ../noeud-wifi-ble && uv run noeud-rid --serveur ws://localhost:8791/ws simule --duree 20 --usurpation
```

Résultat constaté dans `state` : le nœud est classé `pc-wifi` ; trois drones annoncés (`1581F5FJD239C00DW22E` en BLE, `PA0123456789ANAFI` en balise Wi-Fi, `FAKE0000000000000001`) ; quatre pistes `m-` (les trois balises et le Tello vu comme point d'accès) ; `FAKE0000000000000001` passe `isSuspect` avec une alerte « position annoncée à 853 m de la position mesurée », les deux autres restent cohérents (écarts 207 et 238 m, dans la zone à 95 %). Avec un seul nœud, la piste mesurée est un anneau autour de lui : c'est la distance seule qui trahit l'usurpateur. Si `uv run` cherche à télécharger `bleak` sans réseau, lancer `.venv/bin/python -m noeud.cli ...` à la place.

Ordre de grandeur honnête : avec les seuls RSSI des téléphones (4 à 5 nœuds sur 600 m), la position mesurée d'une balise est à 100 à 250 m près. Un décalage de 400 m est donc à la limite : 7 tirages sur 8 le détectent, le huitième non (biais d'ombrage dans le même sens que le décalage). Le test sans bruit de mesure détecte un décalage de 600 m ; sur le terrain, il faudra le vérifier. Pour mieux, il faut des relèvements (station SDR directive) sur la même émission.

## Serveur phase 2 : registre des drones, catalogue, ordres, jeton (12 décembre, après-midi)

Contrat : `Recherche/PROTOCOLE.md`, section « Phase 2 » et « Choix du serveur, phase 2 ».

```
pistes k- (SDR) ─┐                         ┌─ state.drones[] (100 plus récents)
pistes m- (MAC) ─┼─► DroneRegistry ────────┼─ GET /api/drones (tout l'historique)
state.announced ─┘     │  catalogue.json   └─ sessions/registre.jsonl (rechargé au démarrage)
                       └─► protocolId, weaknessCount (règle lisible, identifyProtocol.ts)

écran ──issueOrder──► OrderBook ──order──► agents qui annoncent caps.orders
      ◄── state.orders[] ◄── orderStatus ◄──┘   (refus motivé pour les autres, expiration, annulation)
```

**Registre des drones** (`src/server/drones/`). Un enregistrement par drone vu depuis le démarrage. Regroupement, dans cet ordre :
1. une piste `m-` (adresse MAC ou `uasId`) et une annonce Remote ID vont au drone qui a déjà cette piste, sinon au drone qui a ce `uasId` ou cette adresse (un drone « perdu » est repris tel quel, même après un redémarrage) ;
2. une piste SDR `k-` est rattachée au drone identifié le plus proche si elle est **cohérente** : signature compatible (celle des pistes du drone ou celle de sa fiche du catalogue ; si aucune n'est connue, même bande) et estimation à moins de max(150 m ; 1,5 × √(CEP90 piste² + CEP90 drone²)). La position de référence du drone est sa position mesurée (piste `m-`), sinon sa position annoncée si elle n'est pas suspecte ;
3. une piste `k-` sans drone cohérent (après avoir une estimation, ou 15 s d'existence) crée un drone anonyme, absorbé plus tard si un drone identifié cohérent apparaît.

Position retenue : la position annoncée, sauf si l'annonce est suspecte (alors la mesurée) ; sans annonce, la mesurée. `confidence` = 0,2 + 0,15 par type de source + 0,2 si la fiche est sûre (0,1 si plusieurs fiches font jeu égal) + 0,1 si le drone s'annonce, plafonné à 0,95. Écriture sur disque sobre : une ligne quand un champ important change (état, nom, protocole, identifiants, pistes, suspicion), sinon toutes les 30 s pour un drone actif ; le fichier est compacté au démarrage. Au rechargement, les `trackIds` sont vidés (les numéros de piste repartent de 1 à chaque démarrage). Commandes : `renameDrone` (nom gardé sur disque, nom vide = nom automatique) et `clearDrones` (vide aussi le fichier).

Constaté sur « mixte-24-58 » (60 s, graine 12, test `droneRegistry.test.ts`) : 3 drones, chacun avec sa piste SDR et sa piste MAC (DJI 5,8 GHz : `m-3` + `k-3` ; usurpateur DJI 2,4 GHz : `m-1` + `k-1`, verdict `suspect`, position mesurée ; Parrot : `m-2` + `k-2`, fiche `parrot-anafi`). C'est ce qui manquait en phase 1.

**Catalogue** (`src/server/catalogue/`). Chargé au démarrage depuis `../catalogue-drones/catalogue.json` (26 fiches à 10 h 40), servi sur `GET /api/catalogue` avec `source` (`fichier` ou `secours`) et `chemin`. Absent ou invalide : catalogue de secours embarqué (`dji-ocusync`, `parrot-wifi`, `remote-id`, `inconnu`, sans faiblesses détaillées). Règle de choix de la fiche (`identifyProtocol.ts`), points par indice :

| Indice | Points |
|---|---|
| constructeur reconnu (OUI d'une fiche du catalogue, ou préfixe `1581` d'un `uasId` = DJI) | 3 |
| OUI listé dans la fiche elle-même | 1 |
| SSID qui suit un motif de la fiche | 4 |
| modèle (`model` d'une détection) cité dans `modeles` | 3 |
| signature SDR de la fiche (2 si spécifique comme `dji`, 1 pour `wifi`) | 2 ou 1 |
| une fréquence vue dans une bande de la fiche | 1 |
| transport Remote ID de la fiche (2 pour une fiche de la famille `remote-id`) | 1 ou 2 |

Il faut 3 points. Égalité : première fiche du catalogue, et le nom affiché devient le constructeur (« DJI 500X ») pour ne pas promettre une version. Limite honnête : à partir des seules empreintes passives, OcuSync 2, 3 et O4 font jeu égal ; seule une mesure de largeur de bande ou le décodage DroneID les départagerait.

**Ordres aux agents** (`src/server/orders/`). `issueOrder` vérifie l'ordre et ses paramètres (durée par défaut 10 s, 120 s au plus ; capture I/Q 10 s et 60 MHz au plus ; `bearingSweep` et `identify` reçoivent `freqHz` et `mac` de la piste), envoie `order` aux agents qui l'annoncent dans `caps.orders` et marque les autres `refused` avec la raison (agent inconnu, hors ligne, ne sait pas faire). Un ordre invalide renvoie `{"type":"error","reason":"ordre refusé : ..."}`. `cancelOrder` envoie `{"type":"orderCancel","orderId"}` et marque `failed` « annulé par l'opérateur ». Sans fin reçue 20 s après la durée prévue : `failed` « expiré ». `state.orders` garde les 50 derniers. Journal : envoi, fin, refus, échec, annulation, expiration. Aucun ordre d'émission.

Agents simulés : `sdr-wide` sait `watchBand`, `lockChannel`, `captureIq`, `bearingSweep`, `identify`, `decodeDroneId` ; `pc-wifi` sait `followMac`, `watchBand`, `identify` ; `phone-wifi` sait `followMac`. Ils passent `accepted` (0,3 s), `running` avec progression chaque seconde, puis `done` avec un résultat tiré du simulateur : niveau moyen et pic pour `watchBand`, nombre de trames et niveau pour `followMac`, azimut pour `bearingSweep`, fiche candidate pour `identify`, taille de capture pour `captureIq`, numéro décodé pour `decodeDroneId`.

**Tâche par adresse MAC.** Une piste `m-` Wi-Fi (signature `wifi`, fréquence Wi-Fi) donne aux nœuds `pc-wifi` qui peuvent l'accorder une tâche `amplitude` avec `mac` (canal de 20 MHz, une adresse à la fois, rotation toutes les 6 s s'il y en a plusieurs). Elle passe avant une piste par bande. Les amplitudes reçues sur cette tâche (échantillons à 8 dB au-dessus du plancher) alimentent la piste `m-`. Une piste Remote ID en Bluetooth seul ne donne pas de tâche (une carte Wi-Fi ne l'entend pas).

**Jeton.** Avec la variable `JETON`, un `hello` sans `token` égal reçoit `{"type":"error","reason":"jeton refusé : connexion fermée"}` puis la connexion est fermée ; tout autre message avant un `hello` valide est refusé. Les routes `/api/*` répondent 401 sans le jeton (en-tête `x-jeton`, `Authorization: Bearer`, ou paramètre `?jeton=`). La page `/` et les fichiers statiques restent ouverts (le jeton arrive par l'URL). `/api/public-url` reste réservé à la machine locale. Sans `JETON`, rien ne change. Le terminal affiche l'adresse avec `?jeton=` dans le QR code.

**Verdict sur une annonce Remote ID** (`announced[i].verdict`, repris dans `drones[i].verdict`) : `suspect` si `isSuspect` ; `non vérifiable` s'il n'y a pas de piste mesurée associée, pas d'estimation, pas de position annoncée, ou si le CEP90 de la piste dépasse 350 m (la zone à 95 % fait alors plus de 400 m de rayon : un décalage de 400 m passerait inaperçu) ; `cohérent` sinon. `isSuspect` ne change pas.

Essai réel (serveur sur le port 8796 avec `JETON`, scénario « mixte-24-58 », 40 s) : `curl /api/drones` sans jeton → 401 ; avec → 3 drones (`Anafi a71e` `parrot-anafi` `m-1`+`k-1` ; `DJI 069X` `dji-ocusync2` `m-2`+`k-2` `suspect` position mesurée ; `DJI 500X` `m-3`+`k-3`) ; `/api/catalogue` → `source: fichier`, 26 fiches. Client WebSocket : `watchBand` 5,8 GHz à SDR Est et PC Wi-Fi, `followMac` du Parrot au PC Wi-Fi, `captureIq` au PC Wi-Fi ; vu `accepted` → `running` 0,26 / 0,52 / 0,77 → `done` ; résultats `meanDb −31,8 dB, pic 5 745 MHz` (SDR), `heard false` (PC Wi-Fi, normal sur 5,8 GHz sans point d'accès), `frames 30, −70,7 dBm` ; `captureIq` refusé au PC Wi-Fi « l'agent ne sait pas « capturer de l'I/Q » » ; `captureIq` sans `rateHz` → erreur « ordre refusé : captureIq : rateHz attendu ». Un client sans jeton : « jeton requis » puis « jeton refusé : connexion fermée », et son `clearDrones` n'a eu aucun effet.

### Déploiement sur un VPS (Debian ou Ubuntu)

Dossier `deploiement/`. Depuis le poste de l'équipe (accès SSH avec `sudo` sans mot de passe, ou `root`) :

```bash
cd Recherche/Pocs/app-tactique
./deploiement/mise-a-jour.sh root@203.0.113.10
```

Le script envoie le code par `rsync` dans `/opt/app-tactique/app-tactique` (et `catalogue.json` dans `/opt/app-tactique/catalogue-drones`), sans `node_modules`, sans le registre ni les sessions du serveur, puis lance `installer.sh` sur le VPS. L'installeur est idempotent (on peut le relancer à chaque mise à jour) : paquets, Bun 1.4.2 dans `/opt/bun`, Caddy (dépôt officiel), utilisateur `tactique`, `/etc/app-tactique/app-tactique.env` créé depuis `app-tactique.env.exemple` avec un jeton aléatoire, pare-feu `ufw` (22, 80, 443), Caddyfile (HTTPS automatique, le proxy passe les WebSocket), `bun install`, service systemd `app-tactique`. Sans `DOMAINE`, il prend `<ip-avec-tirets>.sslip.io` (adresse IPv4 publique lue sur `api.ipify.org`, sinon `hostname -I`). À la fin, il affiche l'adresse à ouvrir avec `?jeton=`.

| Fichier | Rôle |
|---|---|
| `deploiement/installer.sh` | installation complète et idempotente, à lancer en root sur le VPS |
| `deploiement/mise-a-jour.sh` | `rsync` du code puis installeur, depuis le poste de l'équipe |
| `deploiement/Caddyfile.modele` | `__DOMAINE__` → `reverse_proxy 127.0.0.1:__PORT__` |
| `deploiement/app-tactique.service` | unité systemd (utilisateur `tactique`, redémarrage automatique) |
| `deploiement/app-tactique.env.exemple` | `DOMAINE`, `PORT`, `HOTE=127.0.0.1`, `JETON`, `ARGUMENTS` (par exemple `--quiet --scenario mixte-24-58`) |

Non essayé : je n'ai pas de VPS. Vérifié seulement `bash -n` et `shellcheck -S warning` (aucun avertissement ; deux remarques d'information SC2029 voulues : la commande distante est construite côté poste). Points à surveiller au premier passage : le certificat sslip.io (limites de Let's Encrypt sur un domaine partagé ; regarder `journalctl -u caddy`), et la taille mémoire si le VPS a 512 Mo (Bun construit l'interface au démarrage). Journal du serveur : `journalctl -u app-tactique -f`.

## Ce que fait le serveur

```
nœuds (WebSocket /ws) ──► Hub ──► Engine (direct) ───────┬─► state 4 Hz ─► écrans ui
  sdr, central, phone      │        ├ NodeRegistry       │   state 2 Hz ─► téléphones
  ui (écrans)              │        ├ Orchestrator       ├─► spectrumRelay (≤ 2 Hz par nœud)
                           │        │   scan → détection → amplitude à tous → confirmée
                           │        │   → iq au plus fort, veille tournante
                           │        ├ TrackFusion (grille bayésienne par piste, 1 Hz)
                           │        └ SimWorld (nœuds sim, émetteurs, réseau 4G simulé)
                           ├──► Recorder (JSONL)
                           └──► ReplayRun ──► Engine (horloge virtuelle)
```

| Fichier | Rôle |
|---|---|
| `src/server/main.ts` | ligne de commande, QR code |
| `src/server/server.ts` | `Bun.serve` : `/` (web app par les routes HTML de Bun, page d'attente sinon), `/ws`, `/api/info`, `/api/state`, `/api/sessions`, `/api/drones`, `/api/catalogue`, `/api/qr.svg`, statiques de `public/` ; jeton sur `/api/*` |
| `src/server/access.ts` | jeton : comparaison à temps constant, lecture dans l'en-tête ou l'URL |
| `src/server/drones/` | registre des drones : regroupement (`droneRegistry.ts`), calcul d'un enregistrement (`droneRecord.ts`), indices (`droneEvidence.ts`), fichier JSONL (`droneStore.ts`) |
| `src/server/catalogue/` | lecture du catalogue, catalogue de secours, règle de choix de la fiche |
| `src/server/orders/` | ordres aux agents : vérification des paramètres, envoi, états, expiration |
| `src/server/sim/orderRunner.ts`, `sim/sensing.ts` | exécution simulée des ordres et mesures qui les nourrissent |
| `src/server/hub.ts` | connexions, rôles, diffusion, commandes, enregistrement, rejeu |
| `src/server/engine.ts` | un « monde » : registre, orchestrateur, fusion, simulateur, vérité terrain |
| `src/server/orchestrator.ts` | cycle de détection et tâches |
| `src/server/fusion/` | vraisemblance, postérieur sur grille, fusion par piste |
| `src/server/identifiedTracks.ts` | pistes par adresse MAC (Wi-Fi, Remote ID) |
| `src/server/announcements.ts` | drones annoncés par Remote ID, association, suspicion |
| `src/server/capability.ts` | qui peut mesurer quelle bande, groupes de mesures comparables |
| `src/server/sim/` | émissions, propagation, agents, scénarios, trajectoires |
| `src/server/recording.ts` | JSONL et rejeu |
| `src/server/iqPower.ts` | amplitude déduite d'un bloc I/Q |

Fusion (alignée sur `Recherche/Pocs/sim-localisation/ALGORITHME.md`) : grille de 10 m (121 cellules par côté au plus), différences de RSS avec puissance d'émission marginalisée, hauteur de l'émetteur marginalisée sur {1,5 ; 40 ; 100} m, nœuds qui n'entendent rien comptés comme bornes (censure), relèvements en mélange robuste (10 % de relèvements faux tolérés), antenne directive prise en compte par son diagramme. Lissage temporel : flou de mouvement (15 m/s), vraisemblance tempérée (0,15) car l'ombrage est le même d'une seconde à l'autre, oubli vers un a priori large centré sur les nœuds. Point affiché : moyenne locale autour du pic. CEP50 et CEP90 calculés sur toute la masse, `isMultimodal` si moins de 60 % de la masse est près du point.

Simulateur : chaque émetteur émet des paquets (ELRS 868 avec saut sur 13 canaux, Crossfire, DJI 2,4 GHz continu, Wi-Fi Parrot), les mêmes paquets pour tous les récepteurs ; puissance reçue par log-distance (exposant 2,1 en vol, 2,7 au sol), ombrage log-normal corrélé dans l'espace (4 dB, 60 m), évanouissement rapide 2,5 dB, erreur de calibration par nœud (2 dB), diagramme d'antenne, plancher de bruit, brouilleurs LoRaWAN à 868,1/868,3/868,5 MHz ; pertes (2 %) et latence (80 ± 40 ms) type 4G ; biais de boussole par nœud (8°). Un RTL-SDR ne voit pas le 2,4 GHz.

## Résultats mesurés en simulation

Sur les quatre scénarios, 3 graines, 60 s chacun (mesure toutes les 2 s après 12 s) :

| Réglage de fusion | Erreur médiane | 80 % des erreurs sous | Vérité dans le CEP90 |
|---|---|---|---|
| tempérage 0,5, σ 5 dB | 144 m | 463 m | 61 % (trop sûr de lui) |
| tempérage 0,25, σ 7 dB | 227 m | 466 m | 83 % |
| **tempérage 0,15, σ 6 dB (retenu)** | 219 m | 460 m | 84 % |

Ordre de grandeur honnête : avec 5 nœuds omni sur 600 m et 4 dB d'ombrage, le RSS seul localise à 150 à 250 m près. Les relèvements d'une antenne directive resserrent beaucoup (test : trois relèvements à 8° donnent moins de 60 m).

## Pièges trouvés en route (à dire à l'équipe)

- **Nœuds sur un cercle = position miroir.** Si tous les récepteurs sont à peu près sur un cercle autour de la zone, les différences de RSS ont une seconde solution exacte hors du cercle (inversion par rapport au cercle : le rapport des distances est le même pour tous les nœuds). Sans bruit, l'estimation tombait à 440 m de la vérité. Il suffit d'un nœud vers le milieu (le PC central par exemple) pour lever l'ambiguïté. Test : `tests/server/fusion.test.ts`.
- **Plus personne ne balaie une fois la piste ouverte.** Toutes les tâches `amplitude` partent sur la piste, donc un second drone n'est jamais vu. D'où la veille tournante (un nœud à la fois repasse en `scan` 4 s).
- **Une tâche centrée au milieu de la bande rate le DJI.** La bande 2,4 GHz fait 83,5 MHz, un HackRF n'en voit que 20 : il faut centrer sur la fréquence détectée.
- Le nœud Python n'envoie que de l'`iq` en mode `iq` : sans amplitude déduite, il disparaissait de la confirmation.

## Tests

`bun test` : 149 tests (serveur, partagés et client) lors de cette mise à jour ; le décompte du client bouge, un autre worker y travaille.

- `tests/server/droneRegistry.test.ts` : Remote ID + piste MAC + piste SDR cohérente = un drone, signature incompatible non rattachée, piste SDR vue avant l'identité puis fusionnée, drone perdu puis repris, annonce suspecte (position mesurée), renommer et vider, scénario mixte (3 drones reliés, un suspect).
- `tests/server/droneStore.test.ts` : persistance, écriture sobre, rechargement (`perdu`, nom gardé, `trackIds` vidés), reprise par identifiant, vidage, ligne abîmée ignorée.
- `tests/server/catalogue.test.ts` : catalogue absent, invalide, présent, vrai catalogue de l'équipe, règle de choix.
- `tests/server/orders.test.ts` : cycle complet avec refus motivés, paramètres invalides, annulation, expiration, historique de 50, exécution réelle par les agents simulés.
- `tests/server/taskMac.test.ts` : `task.mac` aux PC Wi-Fi, amplitude qui nourrit la piste MAC, pas de tâche pour une piste BLE seule, simulateur qui suit l'adresse.
- `tests/server/token.test.ts` : jeton refusé ou accepté par WebSocket, `/api/*` avec et sans jeton, sans `JETON` rien ne change.
- `tests/server/verdict.test.ts` : `non vérifiable` (piste floue, pas de piste), `cohérent`, `suspect`.
- `tests/shared/codecPhase2.test.ts` : `hello.token`, `orderStatus`.

- `tests/shared/agentClass.test.ts` : classe déclarée et déduite, codec des nouveaux champs, plan de balayage 2,4 + 5,8 GHz.
- `tests/server/remoteid.test.ts` : agrégation par `uasId`, transports, `seenBy`, traîne, une seule entrée au journal, expiration à 30 s, clé par MAC sans numéro de série.
- `tests/server/wifiTracks.test.ts` : une piste par MAC (et non par bande), RSSI des `remoteid` dans la piste, fusion de mesures lentes et asynchrones, suspicion à 600 m (après 5 s, une alerte), drone honnête jamais suspect.
- `tests/server/planning.test.ts` : aucune tâche vers un téléphone, `pc-wifi` seulement sur piste Wi-Fi, RTL-SDR hors 2,4 GHz, retrait après 60 s, même échelle de `rssiDb`.
- `tests/server/mixed.test.ts` : scénario mixte (classes, trois pistes SDR dont 5,8 GHz, relèvements, pistes `m-`, deux annonces, usurpateur suspect, honnête jamais), `setEmitterRemoteId`, `addAgent.agentClass`.

- `tests/server/fusion.test.ts` : émetteur retrouvé sans bruit (pic à moins de 15 m, point affiché à moins de 60 m), avec 4 dB d'ombrage (erreur médiane sous 150 m, vérité dans le CEP90 au moins 3 fois sur 4), triangulation par relèvements, relèvement faux, pas d'estimation sans données, piège du cercle.
- `tests/server/cycle.test.ts` : les quatre scénarios (confirmation en moins de 8 s, un seul nœud en `iq`, DJI confirmé seulement par des récepteurs 2,4 GHz, nœud perdu puis revenu), toutes les commandes de simulation dont `attachVirtualSdr` sur un téléphone à Lyon et sur une simulation vide (scénario chargé autour du téléphone, `feed` reçu), premier `task` d'un vrai nœud, enregistrement puis rejeu.
- `tests/server/e2e.test.ts` : démarre le serveur, connecte 5 faux nœuds RTL-SDR et un faux écran par WebSocket, attend une piste confirmée et localisée.
- `tests/shared/codec.test.ts`, `tests/server/iq.test.ts` : messages du protocole, base64, décodage I/Q.

`bunx tsc --noEmit` passe sur `src/server`, `src/shared`, `tests/server`, `tests/shared` et les scripts serveur.

## Limites connues

- Remote ID et Wi-Fi n'ont été essayés qu'avec des nœuds simulés (simulateur du serveur et `noeud-rid simule`). Aucun téléphone, aucune carte Alfa, aucun SDR branché sur le Mac. À faire sur place : un vrai drone DJI avec Remote ID et un nœud `noeud-rid ble` ou un téléphone, puis vérifier `state.announced` et l'écart.
- L'a priori de puissance (BLE −38 dBm à 1 m, Wi-Fi −28 dBm) est une hypothèse. À mesurer demain : RSSI d'un DJI posé à 10 m et à 50 m, vu par deux téléphones différents (les téléphones diffèrent souvent de 5 dB entre eux). Corriger `BLE_PRIOR` et `WIFI_PRIOR` dans `identifiedTracks.ts`.
- Une piste `m-` et la piste SDR du même drone restent deux pistes, mais le registre les relie (`drones[i].trackIds`). L'association annoncé / mesuré préfère la piste `m-`. Deux drones DJI sur la même bande ne font qu'une piste `k-` : elle va au plus proche.
- Une tâche `amplitude` sur la bande 2,4 GHz alimente toutes les pistes de cette bande (DJI et Wi-Fi mélangés si le Wi-Fi tombe dans la fenêtre).
- Avec deux stations SDR et trois pistes, chaque station partage son temps entre pistes et veille : le nœud I/Q change de temps en temps.
- Une piste par bande et par signature : deux drones ELRS sur 868 MHz se mélangent en une piste (cas « stationnaire + pilote » : la piste suit surtout le pilote, qui émet 16 fois plus de paquets).
- Les niveaux d'amplitude d'un vrai nœud doivent être dans la même échelle que son `noiseFloorDb`. L'amplitude déduite de l'I/Q suppose une FFT de 256 points pour se ramener à l'échelle du spectre : à vérifier avec le vrai nœud.
- Le nœud Python n'envoie pas `clock` : son décalage d'horloge n'est pas affiché.
- Sans `JETON`, pas d'authentification : n'importe qui qui atteint `/ws` peut envoyer des commandes. Avec `JETON`, l'interface web doit envoyer `hello.token` et `?jeton=` sur `/api/*` (côté client, travail en cours d'un autre worker).
- Le registre est un fichier par dossier `sessions/` : deux serveurs lancés depuis le même dossier écrivent dans le même `registre.jsonl`, et le second à démarrer le compacte. Sur la machine de dev, un seul serveur à la fois de préférence.
- `bun run tunnel` n'a pas pu être essayé ici (cloudflared absent, accès réseau limité) ; seul le message d'erreur a été vérifié. `bun run usb` vérifié jusqu'au message « aucun téléphone ».
- Le port 8765 de l'exemple du protocole est déjà pris sur la machine de dev : défaut 8780.
- La session d'exemple (« mixte-24-58 », 90 s) pèse environ 1,8 Mo (spectres et I/Q compris).
- Le certificat auto-signé est valable 30 jours et régénéré si l'IP locale change.
