# Nœud large bande (HackRF One ou RSA306B, 2,4 et 5,8 GHz)

Un programme Python qui fait d'un PC (Windows, Linux ou macOS) équipé d'un HackRF One ou d'un Tektronix RSA306B un agent `sdr-wide` de la carte. Il balaie 2 400 à 2 483,5 MHz et 5 725 à 5 875 MHz, repère les blocs larges occupés, les classe grossièrement (vidéo DJI probable, Wi-Fi probable, vidéo analogique, inconnu) et parle le protocole de l'app (`docs/PROTOCOLE.md`) : `hello`, `ping`/`clock`, `spectrum`, `detection`, `amplitude`, `iq`, `bearing`, tâches `scan`/`amplitude`/`iq`.

**Verdict.** Tout tourne de bout en bout sans matériel (source synthétique) contre le vrai serveur de l'app : le nœud apparaît en `sdr-wide`, une piste `dji` se crée et se confirme, les tâches `amplitude` et `iq` reviennent, et le relèvement à l'antenne directive arrive sur la piste (63° et 70° trouvés pour 60° simulés). **Rien n'a été essayé sur un vrai HackRF ni un vrai RSA306B** : le Mac n'a aucun SDR. Le code matériel est écrit avec soin et testé contre de faux outils, mais les premiers essais sur place (liste en fin de page) sont obligatoires.

## Poste PC sur le terrain (12 déc., après-midi)

### Double-clic

Windows : double-cliquer `lancer-windows.cmd`. macOS ou Linux : `./lancer.sh`. Au premier lancement, quelques questions :

```
Adresse de la carte, copiée du navigateur (https://hote/?jeton=...) : https://carte.exemple.fr/?jeton=XXXX
  Serveur wss://carte.exemple.fr/ws, jeton XX…XX (24 caractères)
Nom du poste (celui qu'on choisira sur le téléphone) [PC MONPC] : Toit nord
Source (hackrf, rsa, externe) [hackrf] : externe
Entrée du logiciel de détection (udp:PORT, - ou fichier) [udp:9870] :
```

Les réponses vont dans `poste.toml` (à côté du script ; il contient le jeton, ne pas le partager, il est dans `.gitignore`), avec un `noeud_id` fixe. Le nœud démarre puis ouvre la carte dans le navigateur. Les lancements suivants ne posent plus de question. Pour tout reprendre : supprimer `poste.toml`. Pour HackRF, le préparateur cherche `hackrf_sweep` dans le `PATH` puis dans `radioconda\Library\bin` et sinon demande le dossier ; pour le RSA, il cherche la DLL à l'emplacement habituel.

Le script lance `.venv\Scripts\python.exe` s'il existe, sinon `uv run --python 3.12 python` (Internet nécessaire la première fois). Les arguments passés au script vont au nœud (`lancer-windows.cmd --verbeux`).

### Jeton

Le serveur en ligne refuse tout `hello` sans `token`. Le nœud prend le jeton, du plus fort au plus faible : `--jeton`, variable d'environnement `JETON`, clé `jeton` du TOML, `?jeton=` de l'adresse. `--serveur` accepte l'adresse de la carte telle qu'elle est dans le navigateur : `https://hote/?jeton=XXXX` donne `wss://hote/ws` et le jeton (`http://` donne `ws://`, une adresse sans schéma est prise en `https`). Les journaux n'affichent jamais le jeton en entier (`Je…26 (18 caractères)`). Refus du serveur :

```
E largebande.client : CONNEXION REFUSÉE : jeton refusé : connexion fermée. Jeton envoyé : aucun. Recopier l'adresse de la carte depuis le navigateur (https://hote/?jeton=...) dans --serveur, ou donner --jeton.
```

Après un refus, le nœud réessaie toutes les 10 s (le serveur a pu être relancé).

### Point de capture

Un PC n'a pas de GPS : un opérateur se place à l'antenne avec son téléphone, ouvre « Point de capture », choisit le poste par son nom et marque le point (voir `docs/PROTOCOLE.md`, dernière section). Côté nœud :

- Sans point connu et sans `--apparie`, le nœud le dit au démarrage puis toutes les 30 s : `En attente du point de capture : sur le téléphone, ouvrir Point de capture et choisir « Toit nord »`. Il détecte et envoie quand même : le serveur range les mesures, la position arrive avec le point.
- À la réception de `capturePoint`, il affiche le point et le garde dans `point-de-capture-<noeud_id>.json`, à côté du fichier de configuration (dossier courant sans `--config`, ou `--fichier-point`). `point: null` (point effacé sur la carte) efface le fichier et remet le message d'attente.
- Au redémarrage, il relit ce fichier (`point de capture connu : « Toit nord », 48.81019, 7.83826, altitude 160 m, précision ± 3.5 m, antenne MARS MA-WO-UWB (omni, 3 dBi)`), et l'antenne du point remplace l'antenne de la configuration dans `hello.caps.antenna` (le serveur fait déjà de même).
- `--apparie` reste valable : il sert au relèvement à l'antenne directive (le cap vient du téléphone apparié, la position du point s'il y en a un).

Sans `--position`, le nœud n'envoie pas de `pose` : c'est le serveur qui applique le point au poste.

### Poste à position connue, sans téléphone (12 déc., soir)

```bash
noeud-large-bande --position 48.81019,7.83826 --source externe --entree hackdrone --serveur "https://hote/?jeton=XXXX" --nom "PC toit"
```

- `--position LAT,LON` (degrés décimaux, avec un point) : le poste envoie lui-même sa `pose` à chaque connexion puis toutes les 10 s. Aucun téléphone, aucun appairage.
- `--azimut 90` : visée d'une antenne directive, en degrés depuis le nord géographique. `--altitude 12` : hauteur de l'antenne.
- Dans `poste.toml` : `position = "48.81019, 7.83826"`, `azimut_deg = 90.0`, `altitude_m = 12.0`. Le premier lancement (`lancer.sh`, `lancer-windows.cmd`) pose la question.
- Un point de capture marqué plus tard au téléphone garde la priorité sur cette position (règle du serveur).
- Pour lire une position : clic droit sur le point dans une carte en ligne, ou l'écran de l'app Android.

### Entrée `hackdrone` : le logiciel SDR de l'équipe (12 déc., soir)

Le dépôt hackdrone (`passive-fusion`) garde le récepteur : `pf-detect` (RSA306B ou HackRF) détecte, `pf-fusion` fusionne avec le radar et sert un tableau de bord sur le port 8000. Le poste lit ce tableau de bord, rien n'est modifié chez hackdrone et aucun port n'est partagé.

```bash
# terminal 1, dans hackdrone/passive-fusion
bash scripts/run_live.sh

# terminal 2, dans noeud-large-bande
./lancer.sh        # répondre : source « externe », entrée « hackdrone »
# ou directement
noeud-large-bande --source externe --entree hackdrone --position 48.81019,7.83826 --serveur "https://hote/?jeton=XXXX" --nom "PC toit"
```

- `--entree hackdrone` lit `http://127.0.0.1:8000/api/state` ; `hackdrone:8001` pour un autre port (`PF_HTTP_PORT`), `hackdrone:http://192.168.1.20:8000` pour un autre PC (il faut alors lancer `pf-fusion --http-host 0.0.0.0`).
- L'ordre de lancement est libre. Le poste dit où il en est, une fois par changement : `pf-fusion injoignable…`, `pf-detect apprend sa référence…`, `pf-detect armé, émetteurs relayés`, `pf-detect ne publie plus…`.
- Ce qui part au serveur, une fois par seconde et par émetteur : fréquence, largeur, niveau (`p_dbm`), dépassement sur la référence (dans `snrDb`), signature, confiance mesurée, indice lisible, rythme d'émission, calibration, analyse du signal quand hackdrone en a une, et pour la cible principale la distance fusionnée avec son origine et la vitesse radiale. En plus : le spectre en continu, une bande par message, et des extraits I/Q. Détail dans la section suivante.
- « Vidéo DJI » de hackdrone → `dji`. Émetteur large sans étiquette → `unknown`. Émetteur par salves qui n'est pas la cible principale → `wifi`, écarté sauf `--envoyer-wifi`. Quand hackdrone a analysé l'émetteur, la famille mesurée l'emporte (table plus bas).
- Le serveur n'ouvre une piste qu'à partir de 10 dB de dépassement : un émetteur que hackdrone annonce à 8 ou 9 dB n'apparaît pas encore sur la carte.
- La distance et l'incertitude viennent telles quelles de hackdrone. Sans calibration ni recalage radar, hackdrone lui-même l'annonce à un facteur 2 près.

Essais du 12 déc. (Mac, `pf-fusion` + `pf-detect --source sim` + `pf-sim --only radar` du dépôt hackdrone) : vers 15 h 56 contre un serveur privé, puis vers 16 h 05 contre le serveur du VPS. Poste placé à sa position fixe, 2 lignes lues par seconde, 1 détection envoyée par seconde, aucune ligne illisible, aucun événement « perdu », aucune tâche de mesure reçue. Sur le site : piste `dji` ou `unknown` à 5,800 GHz, relevé du poste avec sa distance (par exemple 114 m ± 34 m, 33 m ± 19 m), anneau tracé autour du poste, mention « confirmé par le radar » quand le radar simulé accroche.

### Entrée `hackdrone` : détections enrichies, spectre en continu, extraits I/Q (12 déc., 18 h 30)

Contrat : `PROTOCOLE.md`, section « Analyse du signal, captures I/Q, traces et journal », parties A (ce que `pf-fusion` expose), B (ce qui part à la plateforme) et D (flux de spectre). Un hackdrone d'aujourd'hui, sans `analysis` ni `iq`, marche comme avant : seules les lignes qu'il ne peut pas remplir manquent.

**Ce qui part pour un émetteur**

| Champ de `detection` | Avant | Maintenant |
|---|---|---|
| `freqHz`, `bwHz`, `rssiDb`, `snrDb` | `f_center_hz`, `bw_hz`, `p_dbm`, `excess_db` | inchangé |
| `signature` | forme du spectre (`dji_video` → `dji`), salves secondaires → `wifi`, sinon `unknown` | idem, sauf si l'analyse donne une famille qui identifie (table ci-dessous) |
| `confidence` | constantes 0,7 / 0,5 / 0,4 / 0,3, + 0,2 si radar | formule sur les mesures, voir plus bas |
| `hint` | « vidéo DJI (forme du spectre) · ≈ 154 m ± 100 m » | « OFDM 15 kHz de type DJI OcuSync · 18 MHz · ≈ 120 m ± 40 m (radar + passif) · s'approche à 4 m/s, arrivée dans 29 s » |
| `rangeM`, `rangeSigmaM` | cible principale, si le passif la voit | inchangé |
| `rangeSource` | absent | `passive`, `radar` ou `fused` |
| `radialSpeedMs`, `radialSpeedSigmaMs` | absents | `v_radial_mps`, `v_sigma_mps` de hackdrone, cible principale seulement |
| `emission` | absent | `continuous` ou `bursty` (`kind` de l'émetteur) |
| `isCalibrated` | absent | `spectrum.calibrated` |
| `analysis` | absent | `emitters[].analysis` en `camelCase` |

- **Signe de la vitesse.** Dans hackdrone, `v_radial_mps` est la dérivée de la distance (`kalman.py` : « v = dR/dt, négative quand la cible s'approche »). C'est déjà la convention de la plateforme (positive quand la cible s'éloigne) : la valeur part telle quelle. Elle part même quand hackdrone ne la juge pas significative (`approaching` à `null`), avec son incertitude ; l'indice ne parle de mouvement que si `approaching` vaut `true` ou `false`.
- **Origine de la distance.** `range_m` est la distance filtrée de hackdrone. `fused` quand `sources` contient `rsa` et `radar` et que `passive_range_m` et `radar_range_m` sont présents ; `radar` quand seul le radar donne une distance ; `passive` sinon. La distance ne part toujours que pour la cible principale et quand le passif la voit (`rsa` dans `sources`).
- **Analyse.** `snake_case` → `camelCase`, `t` en millisecondes, famille avec des tirets, `capture` → `captureId`. Les grandeurs absentes ou `null` restent `null`. Une analyse sans `t` ou sans `label` est ignorée ; une famille inconnue devient `unknown`.
- **Signature d'après l'analyse** : `dji-ocusync` → `dji`, `wifi` → `wifi`, `analog-video` → `analog-video`, `fhss-chirp` → `elrs`. `fhss-fsk`, `ofdm` et `unknown` ne changent pas la signature tirée du spectre : une analyse qui dit seulement « OFDM » ne retire pas l'étiquette `dji` donnée par la forme du spectre.
- **Indice.** Nature du signal (phrase construite à partir de la famille et des grandeurs mesurées, jamais un nom de modèle), largeur occupée, distance avec son origine, mouvement, « confirmé par le radar », « spectre saturé ». 120 caractères au plus : les derniers morceaux tombent s'il le faut.

**Confiance.** Chaque mesure apporte une preuve `p` entre 0 et 1, les preuves se combinent comme des indices indépendants, la saturation pénalise, le tout est borné :

```
c = 1 − Π (1 − pᵢ)          puis × 0,6 si spectrum.overrange          puis borné à [0,05 ; 0,95]

dépassement sur la référence   p = 0,50 × clamp((excess_db − 6) / 14, 0, 1)      0 à 6 dB, plein à 20 dB
cible suivie par la fusion     p = 0,25 si primary
forme du spectre DJI           p = 0,55 si signature dji et hackdrone dit dji_video
analyse du signal              p = 0,85 × analysis.confidence si l'analyse donne la même signature
confirmation radar             p = 0,60 si verdict confirmed (cible principale)
```

Ordres de grandeur, sur les états enregistrés : émetteur principal sans étiquette à 9 dB → 0,33 ; vidéo DJI à 15 dB, passif seul → 0,77 ; vidéo DJI à 22 dB confirmée par le radar → 0,93 ; OcuSync analysée à 0,7, confirmée → 0,95 ; la même en saturation sans radar → 0,55. Les poids sont un choix, pas un étalonnage : à revoir avec de vraies mesures.

**Spectre en continu (partie D).** Le relais s'abonne au WebSocket `/ws/fft` de `pf-fusion` et relaie chaque nouveau spectre dès qu'il arrive (2 par seconde aujourd'hui, la cadence de la télémétrie de `pf-detect`). Un message `spectrum` par bande (`band` : `2g4`, `5g8`…), découpé aux trous de la grille de fréquences, 1 024 cases au plus (maximum par groupe de cases), valeurs arrondies à 0,5 dB, `noiseFloorDb` = médiane de la référence apprise sur la bande, `marks` = émetteurs non périmés de la bande avec leur signature. Si `/ws/fft` n'existe pas ou tombe : repli sur `GET /api/fft/snapshot` à la même cadence et nouvel essai du WebSocket toutes les 10 s ; un spectre manqué n'arrête jamais le relais. Le spectre vient d'un fil à part et part même pendant la référence.
- `--flux-spectre-hz N` : au plus N spectres par seconde et par bande (défaut : la cadence de la source, plafonnée à 5). `--sans-flux-spectre` coupe le flux.
- Le bilan toutes les 5 s compte les spectres envoyés par bande et dit d'où ils viennent (`par WebSocket` ou `par instantanés`).
- La plateforme d'aujourd'hui garde le dernier spectre de chaque poste : avec deux bandes, l'écran alterne entre 2,4 et 5,8 GHz tant qu'il ne range pas les spectres par `band`. Rien n'a été changé côté plateforme.

**Extraits I/Q.** Quand `/api/state` contient `iq.enabled: true`, le relais relit `GET /api/iq` à chaque changement de `iq.captures` ou `iq.last_t`. Pour chaque nouvelle capture (de moins de 120 s), il demande `GET /api/iq/{id}/clip?max_bytes=262144` et envoie un message `capture` (`captureId`, `centerHz`, `rateHz`, `format`, `freqHz` = `emitter_hz`, `durationMs`, `analysis`, `dataB64`).
- Au plus un extrait par émetteur (pas de 5 MHz) et par minute, le plus récent d'abord.
- Budget global : après un extrait de N octets (base64), le suivant attend N / budget secondes. Budget réglé par `--budget-iq` (défaut 150 000 octets/s, soit un extrait de 256 Kio toutes les 2,3 s au plus).
- Un extrait écarté (même émetteur dans la minute, budget, illisible, plus d'1 Mio) n'est pas repris plus tard : la capture complète reste sur le PC SDR.
- hackdrone sans champ `iq`, capture désactivée, ou `/api/iq` absent : une ligne de journal, rien d'autre ; les routes absentes sont réessayées toutes les 5 min.
- `capture` est sacrifiable dans la file d'envoi, comme `spectrum` et `iq` : une liaison lente perd des extraits avant de perdre des détections.

**Santé.** Une ligne par changement d'état : récepteur muet pour `pf-fusion` (`health.rsa.age_s` absent ou de plus de 5 s), radar muet (même règle sur `health.radar`), spectre saturé (`spectrum.overrange`), erreur de capture I/Q (`iq.last_error`). Le retour à la normale fait aussi une ligne. La référence en cours était déjà signalée (« pf-detect apprend sa référence »).

**Essayer sans hackdrone.** `faux_pf_fusion.py` sert `/api/state`, `/ws/fft`, `/api/fft/snapshot`, `/api/iq` et `/api/iq/{id}/clip` à partir de `tests/donnees/hackdrone-etats-analyse.jsonl` (états écrits à la main d'après la partie A), avec une nouvelle capture toutes les 5 s. `--ancien` retire `iq` et `analysis` (hackdrone d'aujourd'hui), `--sans-flux` refuse le WebSocket.

```bash
.venv/bin/python faux_pf_fusion.py --port 8796 --duree 82
.venv/bin/python serveur_bouchon.py --hote 127.0.0.1 --port 8795 --jeton essai --sans-scenario --attendus hello,detection,spectrum,capture --duree 78
.venv/bin/noeud-large-bande --source externe --entree hackdrone:8796 --serveur ws://127.0.0.1:8795/ws --jeton essai --position 48.81019,7.83826 --id n-essai
```

Essai du 12 déc. vers 18 h 34 (Mac, 76 s, les trois commandes ci-dessus, jeton exigé) : bilan du bouchon `OK`, 0 message invalide ; 153 `detection` (dji 76, analog-video 38, unknown 39 ; wifi écarté faute de `--envoyer-wifi`), toutes avec `emission` et `isCalibrated`, 114 avec `analysis`, 76 avec `rangeSource` (39 `fused`, 37 `passive`) et `radialSpeedMs` ; 306 `spectrum` (153 en `2g4`, 153 en `5g8`, soit 2 par seconde et par bande, par WebSocket, 157 poussés par le faux `pf-fusion`) ; 6 `capture` (1 171 Kio) pour 16 captures créées, aucune à moins d'une minute d'une autre sur le même émetteur. Le faux `pf-fusion` passe d'un état à l'autre toutes les 2 s : les lignes « radar muet » et « spectre saturé » reviennent donc toutes les 4 s, une par changement réel.

Sous macOS, `pf-detect` s'arrête à la fin de sa référence (`OSError: [Errno 40] Message too long`) : son paquet de spectre dépasse la taille maximale d'un datagramme UDP de macOS (9 216 octets, `sysctl net.inet.udp.maxdgram`). Sous Linux le paquet passe. Sur un Mac : `sudo sysctl -w net.inet.udp.maxdgram=65535` avant de lancer hackdrone.

### Kit pour le PC SDR : `relais-sdr.zip`, tout en un (12 déc., 17 h 45)

Un dossier autonome pour le PC qui porte le récepteur : le paquet `largebande`, un lanceur unique, une copie de secours de `passive-fusion`, une notice et un prompt complet pour Claude.

```bash
./construire-kit.sh https://hote-de-la-plateforme 48.810193,7.838235 /chemin/du/depot/hackdrone
cp dist/relais-sdr.zip ../app-tactique/telechargements/   # puis déployer : servi sur /api/relais-sdr.zip, jeton exigé
```

- Le kit ne contient jamais le jeton (une adresse avec `jeton=` est refusée). La plateforme et la position de l'antenne sont écrites dans `relais.env`, et dans la notice et le prompt (`{{SERVEUR}}`, `{{POSITION}}` de `kit/`). Le prompt prêt à transmettre est aussi écrit dans `dist/PROMPT-CLAUDE.md`.
- Sur le PC SDR : `./demarrer.sh` lance hackdrone (`scripts/run_live.sh`, ou `demo_sim.sh --loop` avec `--source sim`) puis le relais, préfixe leurs journaux (`[hackdrone]`, `[relais]`), les garde dans `journaux/`, et arrête les deux sur Ctrl-C ou dès que l'un des deux s'arrête. Si le tableau de bord répond déjà sur `PORT_TABLEAU`, seul le relais démarre.
- hackdrone est cherché dans `DOSSIER_HACKDRONE`, `../passive-fusion`, `../hackdrone/passive-fusion`, `~/hackdrone/passive-fusion`, puis dans la copie du kit. La bibliothèque Tektronix n'est pas dans le kit (propriétaire, absente du dépôt).
- `./relais-hackdrone.sh` reste le relais seul. Jeton : variable `JETON`, sinon `jeton.txt`, sinon demandé une fois en saisie masquée et écrit dans `jeton.txt` (droits 600, ignoré par git).

Essais du 12 déc. vers 17 h 40 (Mac) : 70 tests du kit réussis dans un dossier vide ; `./demarrer.sh --source sim` lance les deux, le relais suit la référence puis signale l'arrêt de `pf-detect` (limite UDP de macOS), arrêt propre sur `TERM` ; avec une chaîne hackdrone déjà lancée, 31 détections et 5 `pose` reçues par le serveur bouchon, aucun message invalide ; commande de téléchargement du prompt jouée contre le VPS (archive identique, `jeton.txt` en 600, jeton jamais affiché) ; poste « SDR hackdrone » vu en ligne à sa position sur la plateforme. Jamais essayé sous Linux, ni avec un vrai RSA306B ou HackRF.

### Source `externe` : relayer un autre logiciel de détection

Un récepteur ne s'ouvre que par un programme à la fois. Avec `--source externe`, le nœud n'ouvre aucun récepteur : il lit des lignes JSON (une détection par ligne) écrites par un autre logiciel et les envoie en `detection`.

```bash
# UDP local (défaut udp:9870, écoute sur 127.0.0.1 seulement)
noeud-large-bande --source externe --entree udp:9870 --serveur "https://hote/?jeton=XXXX" --nom "Toit nord"
python detecteur_exemple.py --udp 9870

# entrée standard
python detecteur_exemple.py | noeud-large-bande --source externe --entree - --serveur ...

# fichier suivi en continu (lit les lignes ajoutées ; --depuis-debut pour relire tout)
noeud-large-bande --source externe --entree C:\detecteur\detections.jsonl --serveur ...
```

Format d'entrée : un objet JSON par ligne (ou une liste d'objets). Seule la fréquence est obligatoire.

| Champ | Clés acceptées | Unité | Si absent |
|---|---|---|---|
| fréquence centrale | `freqHz`, `freq_hz`, `centerHz` (Hz) ; `freq_khz` ; `freq_mhz`, `center_mhz` ; `freq_ghz` ; `freq`, `frequency`, `center`, `fc` (unité devinée : < 100 → GHz, < 100 000 → MHz, sinon Hz) ; un texte `"5.8 GHz"`, `"2437,5 MHz"` est lu | Hz | ligne illisible |
| largeur | `bwHz`, `bw_hz`, `bandwidth_hz` ; `bw_khz` ; `bw_mhz` ; `bw`, `bandwidth`, `width`, `span` (< 1 000 → MHz, sinon Hz) | Hz | selon la signature : `dji` 10 MHz, `wifi` 20, `analog-video` 6, `elrs` 0,5, `crossfire` 0,25, sinon 1 MHz |
| niveau | `rssiDb`, `rssi`, `rssi_dbm`, `power`, `power_db`, `power_dbm`, `level`, `dbm`, `db`, `peak_db` | dB ou dBm | plancher (−100 dB par défaut) + SNR |
| plancher | `noiseFloorDb`, `noise_floor`, `noise`, `noise_dbm`, `floor` | dB ou dBm | sert à calculer le SNR s'il manque |
| rapport signal sur bruit | `snrDb`, `snr_db`, `snr` | dB | niveau − plancher, sinon 15 dB |
| nom ou type | `signature`, `type`, `label`, `name`, `class`, `kind`, `protocol`, `classification` | texte | `unknown` |
| confiance | `confidence`, `conf`, `score`, `probability`, `prob` | 0 à 1 (ou 0 à 100) | 0,6 si signature connue, 0,3 sinon |
| horodatage | `t`, `time`, `timestamp`, `ts`, `time_ms`, `epoch`, `date` | s, ms, µs, ns Unix, ou ISO 8601 | heure de réception ; aussi si l'écart dépasse 10 min |
| recopiés tels quels | `mac`, `ssid`, `uasId` (`uas_id`), `vendor`, `model` | texte | — |

Le nom devient `signature` s'il désigne une valeur du protocole (`dji`, `wifi`, `elrs`, `crossfire`, `analog-video`, `unknown`), aux alias près (`Wi-Fi`, `ExpressLRS`, `TBS Crossfire`, `analog`…) ; un nom qui contient `dji`, `ocusync`, `lightbridge` ou `droneid` donne `dji`. Le texte d'origine va dans `hint` dès qu'il n'est pas exactement la valeur du protocole (`"DJI OcuSync 3"` → `signature: dji`, `hint: "DJI OcuSync 3"` ; `"FHSS non classé"` → `unknown`, `hint`). Une enveloppe `"type": "detection"` est ignorée.

Exemples valides :

```json
{"freqHz": 2444500000, "bwHz": 9000000, "rssiDb": -55, "snrDb": 28, "signature": "dji", "confidence": 0.8, "t": 1765500000123}
{"freq_mhz": 2420.25, "bw_khz": 500, "power_dbm": -71, "noise_dbm": -98, "type": "elrs", "score": 74, "timestamp": "2026-12-12T14:52:47Z"}
{"frequency": "5.785 GHz", "width": 20, "level": -80, "name": "FHSS 5.8 non classé"}
{"freq": 2412, "label": "wifi", "mac": "60:60:1f:aa:bb:cc", "ssid": "TELLO-AABBCC"}
```

Message envoyé au serveur (extrait réel) : `{"type":"detection","nodeId":"n-hk01","t":…,"freqHz":5785000000,"bwHz":20000000,"rssiDb":-78.0,"snrDb":15.0,"signature":"unknown","confidence":0.3,"source":"sdr","external":true,"hint":"FHSS 5.8 non classé","assumed":["snrDb","confidence","t"]}`. `assumed` liste les champs que le nœud a dû supposer.

Règles du relais :
- Lignes vides et lignes commençant par `#` ignorées. Une ligne illisible est comptée et citée (les 5 premières, puis une sur 50), jamais fatale ; le bilan toutes les 5 s le dit : `relais externe, UDP 127.0.0.1:9870 | lignes 31, illisibles 4 (dernière : fréquence absente …), regroupées 8, wifi écartées 0`.
- Une même signature à moins de 5 MHz près part au plus une fois par seconde (`detections_par_s`), le reste est « regroupé ».
- Comme pour le balayage interne, `wifi` sans `mac` n'est pas envoyé sauf `--envoyer-wifi`. Avec `mac`, la détection ouvre une piste par adresse.
- Les tâches `amplitude` et `iq` du serveur sont ignorées (signalé une fois) : le nœud n'a pas de récepteur. Conséquence : un poste externe peut ouvrir une piste mais ne la confirme pas par des amplitudes. `caps.sdr` vaut `externe`, `caps.iq` `false`.
- Le niveau est pris tel quel. Si le logiciel donne de vrais dBm, ajouter `--cal-dbm 0`.
- Entrée standard fermée (le logiciel s'est arrêté) : le nœud s'arrête. Fichier suivi : attendu s'il n'existe pas encore, relu depuis le début s'il est tronqué.

`detecteur_exemple.py` sert de modèle à l'adaptateur : il émet des DJI qui sautent, des ELRS et un signal inconnu, sur la sortie standard ou en UDP (`--udp 9870`, `--avec-erreurs` pour glisser des lignes abîmées). Un adaptateur se résume à : pour chaque détection du logiciel, `print(json.dumps({"freqHz": f, "bwHz": bw, "rssiDb": p, "snrDb": snr, "label": nom}), flush=True)`, ou le même texte envoyé en UDP sur `127.0.0.1:9870`.

### Essai de bout en bout (12 déc., 14 h 50, Mac, serveur bouchon sur 8793)

`serveur_bouchon.py --port 8793 --jeton … --point "48.81019,7.83826,Toit nord"` exige le jeton et envoie un `capturePoint` après chaque `hello`.

- Sans jeton : `!! hello n-hk01 refusé : jeton absent ou faux` côté bouchon, `CONNEXION REFUSÉE` côté nœud.
- Avec `--serveur "http://127.0.0.1:8793/?jeton=…"` : `hello` accepté, point reçu et gardé dans le fichier, bilan du bouchon `OK` (`hello`, `ping`, `clock`, `detection`, `amplitude`, `iq`, `spectrum`). Le jeton n'apparaît dans aucun journal du nœud (`grep -c` → 0).
- Redémarrage contre un bouchon sans point, en `--source externe --entree udp:9871` alimenté par `detecteur_exemple.py --udp 9871 --avec-erreurs` : point relu du disque, détections `dji`, `elrs`, `unknown` reçues par le bouchon, 5 lignes abîmées comptées, aucune fatale.
- `detecteur_exemple.py | noeud-large-bande --source externe --entree -` : 16 détections envoyées en 7 s, arrêt propre à la fin de l'entrée. 3 messages perdus : ceux lus avant que la connexion soit ouverte.
- `./lancer.sh` avec réponses au clavier : `poste.toml` écrit, nœud lancé, carte ouverte sur `http://127.0.0.1:8793/?jeton=…` ; second lancement sans question, point relu.

## En une commande, sans matériel

```bash
cd noeud-large-bande
uv venv --python 3.12 && uv pip install -e '.[dev]'

# contre le vrai serveur de l'app (terminal 1)
cd ../app-tactique && bun run src/server/main.ts --port 8793
# nœud synthétique (terminal 2) : drone DJI à 2,4 GHz qui saute + Wi-Fi ambiant
.venv/bin/python -m largebande.cli --serveur ws://127.0.0.1:8793/ws --nom LB1 --apparie n-91bc
```

Sans le serveur de l'app : `.venv/bin/python serveur_bouchon.py --port 8765 --duree 30` puis le nœud avec `--serveur ws://127.0.0.1:8765/ws`. Le bouchon joue `scan` → `amplitude` 4 s → `iq` 4 s → `scan` et affiche un bilan (code 0 si tout est reçu et valide).

Scénarios synthétiques (`--scenario`) : `dji24` (défaut, bloc de 9 MHz qui saute toutes les 6 s sur 2 414,5 / 2 429,5 / 2 444,5 / 2 459,5 / 2 474,5 MHz), `dji58` (bloc de 18 MHz sur 5 756,5 à 5 836,5 MHz), `wifi` (Wi-Fi seul : ne doit rien sortir de `dji`), `calme` (bruit seul).

## Ce qu'on doit voir

Journal du nœud (extrait réel, source synthétique) :

```
I largebande.moteur : bloc 2414.5 MHz, 9.0 MHz de large, occupation 100 %, SNR 30 dB, sauts 4 → dji (0.75, video-continue-hors-grille)
I largebande.moteur : bloc 2462.0 MHz, 17.0 MHz de large, occupation 40 %, SNR 33 dB, sauts 0 → wifi (0.60, wifi-rafales)
I largebande.moteur : bloc 5795.0 MHz, 34.0 MHz de large, occupation 20 %, SNR 16 dB, sauts 0 → wifi (0.60, wifi-rafales)
I largebande.moteur : tâche t-25 : amplitude 2414.500 MHz ± 10.0 MHz pendant 8000 ms
I largebande.client : mode amplitude | 10.0 balayages/s | envoyés : amplitude 62, detection 10, iq 4, spectrum 12 | perdus 1 | horloge +0 ms | détection : dji 2414.5 MHz SNR 29 dB conf 0.75
```

Côté serveur bouchon (extrait réel) :

```
<< hello n-0b2d « Alpha » kind=sdr agentClass=sdr-wide pairedWith=n-91bc caps={"sdr": "synthetique", "fMinHz": 1000000, "fMaxHz": 6000000000, "maxRateHz": 20000000, "iq": true, ...}
<< detection n-0b2d dji (video-continue-hors-grille) 2414.5 MHz largeur 8.5 MHz snr 31.3 dB conf 0.75 occupation 1.0 sauts 0
>> tâche t-2 amplitude sur 2414.5 MHz
<< amplitude n-0b2d 3 × 99.47 ms sur 2414.5 MHz, max -59.4 dB, plancher -91.7 dB
>> tâche t-3 iq sur 2414.5 MHz
<< iq n-0b2d seq 0 22500 éch. cs8 à 11.25 MS/s (2.0 ms, 59 Ko en base64)
<< amplitude n-0b2d 3 × 99.33 ms sur 2459.6 MHz, max -55.6 dB, plancher -91.2 dB      ← le drone a sauté, le nœud le suit
  RÉSULTAT : OK, tous les types reçus et valides, détection dji vue
```

Sur la carte : le nœud apparaît avec la classe `sdr-wide`, une piste « DJI 2,4 GHz » s'ouvre à la première détection.

## Essai de bout en bout contre le vrai serveur (12 déc., vers 10 h 15)

Serveur lancé sans toucher à son code : `bun run src/server/main.ts --port 8793`. Trois nœuds synthétiques (`--id n-lb01..03 --graine 1..3`) et un client `ui` espion (`espion.py`) pendant 45 s :

- `hello` accepté, `state.nodes[].agentClass` = `sdr-wide` pour les trois, `clockOffsetMs` renseigné.
- Événements du serveur : « Détection DJI 2,414 GHz par LB2 (SNR 31 dB). Vérification demandée à tous. », puis « Piste k-1 CONFIRMÉE : DJI 2,4 GHz, vue par 2 nœuds », puis « Flux I/Q demandé à LB1 (signal le plus fort) ».
- Tâches reçues : `scan` avec `scanPlanHz`, `amplitude` sur 2 414,5 MHz ± 10 MHz (le serveur borne la largeur à `caps.maxRateHz` = 20 MHz), `iq`.
- 328 messages `feed` relayés en 45 s, 68 `spectrumRelay`. Aucun message refusé.

Relèvement : un téléphone simulé (`telephone_simule.py`, cap qui tourne à 12 °/s) apparié au nœud en `--releve auto --releve-observateur --rotation 12 --azimut-drone 60`. Le téléphone a reçu 444 `feed` du nœud, et le serveur a journalisé « Relèvement Releveur : 63° ± 9° » (vrai : 60°). La piste porte `bearings: 1`.

## Les sources

| `--source` | Comment | Spectre | I/Q | Essayé ici |
|---|---|---|---|---|
| `synthetique` | Wi-Fi ambiant (canaux 1, 6, 11, 149, 157-40 MHz en rafales) et un bloc vidéo DJI continu qui saute | oui | oui | oui |
| `hackrf` | `hackrf_sweep` en sous-processus, lu ligne à ligne ; `hackrf_transfer -r -` pour les extraits I/Q, ou SoapySDR si `--iq-hackrf soapy` | oui | oui | contre de faux `hackrf_sweep`/`hackrf_transfer` (test automatique), jamais contre un HackRF |
| `rsa` | API Tektronix par `ctypes` : `RSA_API.dll` (Windows) ou `libRSA_API.so` (Linux). Trace `SPECTRUM_*` en dBm par pas de 40 MHz, blocs `IQBLK_*` | oui, en dBm | oui | contre un faux module (test automatique), jamais contre un RSA |
| `rejeu` | rejoue un `.csv` produit par `hackrf_sweep` ou un `.jsonl` enregistré par `--enregistrer` | oui | non | oui |
| `externe` | n'ouvre aucun récepteur : relaie les détections d'un autre logiciel (lignes JSON sur UDP local, entrée standard ou fichier suivi) | non | non | oui, avec `detecteur_exemple.py` |

Le HackRF est semi-duplex et ne fait qu'une chose à la fois : pendant un extrait I/Q, `hackrf_sweep` est arrêté puis relancé. Compter environ une seconde de trou à chaque fois (non mesuré). C'est pourquoi les extraits I/Q sont rares (au plus un toutes les 3 s).

## Ce que fait le nœud

```
hackrf_sweep / RSA / synthétique ──► balayage (cases de 250 kHz, 2,4 + 5,8 GHz)
        │
        ├─► spectrum : un message par bande à chaque balayage, ≤ 300 points, moyenne + max-hold,
        │             5 par seconde et par bande au plus (--flux-spectre-hz, --sans-flux-spectre)
        │
        └─► fenêtre glissante de 2 s par bande
              plancher = 10e centile (sur la bande) du 20e centile (dans le temps) de chaque case
              occupation de chaque case = part des balayages à plus de plancher + 8 dB
              blocs « continus » (occupation ≥ 50 %) et blocs « en rafales », largeur ≥ 4 MHz
                    │
                    ▼
              classement grossier (tableau ci-dessous), mémoire de 30 s pour compter les sauts
```

| Indice | Vidéo DJI | Wi-Fi |
|---|---|---|
| occupation ≥ 60 % | +0,35 | 0 |
| occupation < 40 % (rafales) | 0 | +0,30 |
| largeur ~10 MHz | +0,25 | 0 |
| largeur ~20 / 40 / 80 MHz | +0,10 / +0,05 / 0 | +0,25 |
| centre hors grille Wi-Fi (±1,2 MHz à 2,4 GHz, ±2,5 MHz à 5,8 GHz) | +0,15 | 0 (sur grille : +0,25) |
| a sauté de fréquence dans les 30 s | +0,15 | 0 |

Signature retenue si le score atteint 0,45. Confiance plafonnée : `dji` 0,75, `wifi` 0,60, `analog-video` 0,55 (bloc continu de 4 à 7,5 MHz dans la Raceband), `unknown` 0,30.

**Fiabilité, honnêtement.** C'est un tri d'énergie, pas une reconnaissance de forme d'onde.
- Un drone Wi-Fi (Parrot Anafi, DJI Tello, Mini SE) qui diffuse sa vidéo donne un bloc de 20 MHz **sur** la grille Wi-Fi et continu : il sort `wifi` avec l'indice `wifi-continu`. Le nœud ne sait pas le distinguer d'un PC qui télécharge. Pour ces drones, l'agent `pc-wifi` (SSID, adresse MAC) est le bon outil.
- Un DJI en 20 MHz posé par hasard près d'un canal Wi-Fi perd 0,15 : il reste `dji` s'il est continu, à 0,60.
- `hackrf_sweep` ne regarde chaque case que quelques centaines de microsecondes par balayage. L'occupation mesurée est un sondage, pas une mesure de rapport cyclique. Un Wi-Fi très chargé peut passer « continu ».
- Les sauts ne sont comptés que pour des blocs continus de même largeur. Pendant un saut, le bloc perd sa signature environ 1 s.
- Seuils (8 dB, 4 MHz, 2 s) calés sur le synthétique seulement. À recaler sur place avec `--enregistrer`.

Choix faits pour ne pas polluer la carte :
- Les détections `wifi` ne sont **pas** envoyées par défaut (`--envoyer-wifi` pour les envoyer). Sinon chaque point d'accès ouvrirait une piste « Wi-Fi 2,4 GHz » et déclencherait des tâches à tous les nœuds.
- Les `unknown` partent avec une confiance de 0,30, une fois toutes les 5 s : le serveur les ignore (il demande 0,4), mais elles restent visibles dans un enregistrement.
- Le serveur envoie dans `scanPlanHz` aussi 433 et 868 MHz (le HackRF sait les accorder). Le nœud ne garde que ce qui est au-dessus de 2 GHz, sauf `--toutes-bandes`.

## Le protocole côté nœud

- `hello` : `kind` `sdr`, `agentClass` `sdr-wide`, `pairedWith` si `--apparie`. `caps` : `sdr` (`hackrf`, `rsa306b`, `synthetique`, `rejeu`), `fMinHz`, `fMaxHz` (1 MHz à 6 GHz pour le HackRF, 9 kHz à 6,2 GHz pour le RSA), `maxRateHz` = bande vue d'un coup (20 MHz HackRF, 40 MHz RSA : le serveur s'en sert pour la largeur des tâches), `iq`, `iqFormat`, `calDbm` (0 pour le RSA, qui mesure en dBm ; `null` pour le HackRF), `antenna` (`kind`, `gainDbi`, `beamwidthDeg`, `frontBackDb`), `radios: ["sdr"]`, et en plus `bandsHz`, `rbwHz`, `gainDb`, `refLevelDbm`, `bearingMode`.
- `spectrum` : un message par bande à chaque balayage (règle de la partie D du protocole), ≤ 300 points arrondis à 0,5 dB, avec `maxDb`, `rbwHz`, `band` (`2g4`, `5g8`, `868`…) et `marks` (blocs classés de la bande : fréquence, largeur, signature, 16 au plus). Cadence : celle des balayages, 5 par seconde et par bande au plus ; `--flux-spectre-hz` la baisse, `--sans-flux-spectre` coupe. Avant le 12 déc. au soir : une bande à la fois en alternance, 2 messages par seconde en tout, champ `bandId`.
- `detection` : `source` `sdr`, plus `hint`, `dutyCycle`, `hops`, `wifiGridOffsetHz`, `widthClassMhz`, `scores`.
- `amplitude` : **puissance intégrée sur la largeur du bloc suivi**, un point par balayage (environ 100 ms en synthétique, à mesurer sur le HackRF), envoi toutes les 250 ms. `noiseFloorDb` est le plancher intégré sur la même largeur, pour que la marge de 8 dB du serveur ait un sens. Si un bloc DJI est vu dans la bande, le nœud le suit même s'il saute : `freqHz` devient le centre suivi (toujours dans la même bande, donc la même piste côté serveur) et `followedHz` le redit.
- `amplitude.followedSignature` dit ce qui a été mesuré : `dji` (bloc vidéo suivi), `wifi` ou `unknown` (aucun bloc DJI vu, c'est le bloc qui contient le centre de la tâche), ou `null` (rien, fenêtre de 20 MHz autour du centre). **Défaut constaté à l'essai** : un nœud qui ne voit que du Wi-Fi, chargé d'une tâche `amplitude` sur 2 414,5 MHz ± 10 MHz, mesure les rafales du canal Wi-Fi 1 (2 412 MHz) ; le serveur compte « 3 échantillons à 8 dB au-dessus du plancher » et le range parmi les nœuds qui confirment la piste DJI. Le serveur devrait ignorer, pour une piste `dji`, les amplitudes dont `followedSignature` vaut `wifi`. Non corrigé côté serveur (pas mon périmètre).
- `iq` : extraits de 2 ms autour du bloc suivi (débit ≈ 1,25 × largeur, au plus 20 MS/s), au plus un toutes les 3 s et 150 ko/s (`--budget-iq`). `cs8` pour le HackRF, `cs16` pour le RSA avec un champ `scale` (le RSA rend des volts : échantillon réel = valeur × `scale`). Entre deux extraits, le nœud continue d'envoyer `amplitude` : le serveur garde le nœud dans le calcul.
- `ping` au démarrage puis toutes les 10 s, `clock` après chaque `pong`. Tous les `t` sont en horloge serveur.

## Mode relèvement (antenne directive)

### Ce que fait le serveur aujourd'hui (lu dans `app-tactique/src/server`)

- `engine.ts` : chaque `amplitude` reçue produit un `feed` (`t0`, `dtMs`, `freqHz`, `samplesDb`, `noiseFloorDb`).
- `hub.ts`, `relayFeed` : le `feed` part vers les écrans `ui` **et vers le téléphone dont le `nodeId` est le `pairedWith` du nœud**.
- `client/views/bearingSweep.ts` : la fenêtre « Relèvement » du téléphone associe chaque niveau reçu au cap du téléphone, cherche le maximum et envoie `bearing` (`method: "sweep"`, `nodeId` du téléphone).
- `orchestrator.ts`, `onBearing` : un `bearing` est rangé sur **toutes les pistes de la même bande** (`bandOfFrequency(freqHz)`), gardé 25 s, positionné par la `pose` effective du nœud (celle du téléphone apparié pour un nœud `sdr`), puis passé à la fusion.

Le maillon manquant était côté nœud : sans tâche, un nœud reste en `scan` et n'envoie pas d'`amplitude`, donc aucun `feed`. Le mode relèvement corrige ça.

### Ce que fait le nœud

`--releve auto` (ou `--releve 2444500000`) : le nœud ignore les tâches du serveur, cherche le bloc DJI le plus fort, le suit et envoie une `amplitude` toutes les 100 ms (`releve_envoi_ms`). Le `feed` arrive alors en continu au téléphone apparié. `--releve` passe aussi l'antenne en `directive` dans `caps` (9 dBi, 60°, 15 dB par défaut ; `--gain-antenne`, `--ouverture`, `--avant-arriere` pour corriger).

Deux façons d'obtenir le relèvement, utilisables ensemble :

1. **Par le téléphone** (déjà dans l'app) : ouvrir la fenêtre « Relèvement », tourner, « Envoyer le relèvement ». Elle prend le maximum.
2. **Par le nœud** (`--releve-observateur`) : le nœud ouvre une seconde connexion en `ui`, lit dans `state` le cap (`aimAzimuthDeg`) du téléphone apparié, l'associe à ses propres amplitudes par l'horodatage, et quand 85 % du tour est couvert il calcule le relèvement par la méthode des −3 dB et envoie lui-même `bearing` (`method: "antenna"`, avec `leftDeg`, `rightDeg`, `beamwidth3dBDeg`, `coverage`, `dynamicDb`). Plus précis que le maximum seul, mais il coûte un flux `state` (4 par seconde) sur la 4G.

### Marche à suivre sur le terrain

1. Fixer l'antenne directive et le téléphone ensemble, l'axe de l'antenne aligné sur le haut du téléphone (ou le dos, selon `aimAxis` choisi dans l'app). Un écart de montage de 10° donne 10° d'erreur sur chaque relèvement.
2. Lancer le nœud : `... --source hackrf --apparie n-XXXX --releve auto --releve-observateur`. Attendre « relèvement automatique : suivi du bloc dji à ... MHz ».
3. S'éloigner de tout métal (voiture, grillage) et des autres opérateurs.
4. **Balayer** : tourner sur soi lentement et régulièrement, un tour en 20 à 30 s, antenne à l'horizontale. Faire deux tours.
5. **Relever les deux azimuts à −3 dB** : de part et d'autre du maximum, les deux caps où le niveau est tombé de 3 dB. Le nœud le fait seul et l'écrit : « RELÈVEMENT 63° ± 9° (−3 dB à 47° et 80°, dynamique 32 dB, tour couvert à 92 %) ».
6. **Prendre le milieu** de ces deux azimuts : c'est le relèvement. Le milieu est plus stable que le maximum, qui est plat et bruité au sommet du lobe.
7. Contrôles : dynamique ≥ 10 dB (sinon trop près du drone, saturation, ou réflexions), largeur à −3 dB proche de l'ouverture de l'antenne (sinon multitrajets : recommencer ailleurs). Faire un deuxième relèvement à 100 m de côté : deux droites qui se croisent valent mieux qu'une.

Si le HackRF sature (dynamique faible, plancher qui monte quand on pointe le drone) : baisser `--lna` de 8 dB, couper `--ampli`, ou ajouter un atténuateur. Entrée maximale du HackRF : −5 dBm (étude 04).

## Installation sous Windows, pas à pas

Ce qui est marqué « non vérifié » n'a pas pu être ouvert cette nuit (GitHub et zadig.akeo.ie ne répondaient pas depuis le poste de travail). À contrôler en premier.

### 1. Python avec uv (vérifié)

Dans PowerShell (commande copiée de la page officielle d'installation d'uv) :

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Fermer et rouvrir PowerShell, puis copier le dossier `noeud-large-bande` sur le PC.

### 2. HackRF : outils `hackrf_sweep`, `hackrf_transfer`, `hackrf_info`

- La documentation HackRF (page « Installing HackRF Software ») dit : « Windows users can use radioconda to get the required binaries installed », et que des binaires sont aussi disponibles comme artefacts de compilation dans l'onglet « Actions » du dépôt GitHub (connexion GitHub nécessaire). **Vérifié.**
- Voie conseillée : installer radioconda (installateur Windows sur la page GitHub `ryanvolz/radioconda`), puis lancer le nœud depuis l'invite « radioconda » où `hackrf_sweep` est dans le `PATH`. Sinon, passer `--dossier-hackrf` vers le dossier qui contient `hackrf_sweep.exe`. Dossier probable : `C:\Users\VOUS\radioconda\Library\bin` (**non vérifié**).
- Les versions publiées sur la page « Releases » du dépôt `greatscottgadgets/hackrf` contiennent-elles des `.exe` ? **Non vérifié.**

### 3. HackRF : pilote USB

- Sous Windows, libusb a besoin du pilote WinUSB. Usage courant : Zadig (`https://zadig.akeo.ie/`), « Options → List All Devices », choisir « HackRF One », pilote « WinUSB », « Install Driver ». **Non vérifié cette nuit** (site injoignable ; la page d'installation HackRF ne parle pas de Zadig). Radioconda installe peut-être déjà ce qu'il faut : essayer d'abord `hackrf_info` sans Zadig.
- Contrôle : `hackrf_info` doit afficher « Found HackRF » et un numéro de série.

### 4. RSA306B : API Tektronix

- Installer l'« RSA API » 64 bits de Tektronix (téléchargement sur tek.com, nécessite peut-être un compte). L'étude 04 indique la version 3.11 pour Windows et des exemples Python dans le dépôt GitHub `tektronix/RSA_API`.
- Dossier de la DLL supposé : `C:\Tektronix\RSA_API\lib\x64\RSA_API.dll`, c'est celui que le nœud cherche par défaut. **Non vérifié** : si ce n'est pas là, chercher `RSA_API.dll` dans l'explorateur et passer `--dossier-rsa` (ou la variable `RSA_API_DIR`).
- Fermer SignalVu-PC avant de lancer le nœud : hypothèse de l'étude 04, deux programmes ne peuvent pas ouvrir l'appareil en même temps.
- Brancher sur un vrai port USB 3 (bleu).
- Noms de fonctions utilisés, à confronter à `RSA_API.h` sur place : `DEVICE_Search`, `DEVICE_Connect`, `DEVICE_Run`, `DEVICE_Stop`, `DEVICE_Disconnect`, `DEVICE_GetAPIVersion`, `DEVICE_GetErrorString`, `CONFIG_Preset`, `CONFIG_SetCenterFreq`, `CONFIG_SetReferenceLevel`, `SPECTRUM_SetEnable`, `SPECTRUM_SetDefault`, `SPECTRUM_GetSettings`, `SPECTRUM_SetSettings`, `SPECTRUM_AcquireTrace`, `SPECTRUM_WaitForTraceReady`, `SPECTRUM_GetTrace`, `IQBLK_SetIQBandwidth`, `IQBLK_SetIQRecordLength`, `IQBLK_GetIQSampleRate`, `IQBLK_AcquireIQData`, `IQBLK_WaitForIQDataReady`, `IQBLK_GetIQDataDeinterleaved`. Écrits de mémoire de l'API v3 : **non vérifiés**. Points fragiles : l'ordre et les types des champs de `Spectrum_Settings` (`largebande/recepteurs/rsa.py`), et `SPECTRUM_WaitForTraceReady` (le nœud essaie aussi `SPECTRUM_WaitForDataReady` si le premier nom n'existe pas). Si `getattr` échoue sur un nom, le message d'erreur le dit.

Sous Linux : API Linux de Tektronix (`libRSA_API.so` et `libcyusb_shared.so` dans le même dossier, d'après l'étude 04), `--dossier-rsa /chemin`. Le nœud charge `libcyusb_shared.so` avant `libRSA_API.so`. La règle udev et le fichier de configuration cyusb décrits par l'enveloppe NTIA `tekrsa-api-wrap` sont sans doute nécessaires : **non vérifié**.

### 5. Lancer

Une commande, depuis le dossier `noeud-large-bande` (uv crée l'environnement et installe numpy et websockets au premier lancement, il faut Internet ce jour-là) :

```powershell
uv run --python 3.12 noeud-large-bande --source hackrf --serveur wss://SERVEUR/ws --nom "HackRF Alpha" --apparie ? --tls-non-verifie
```

`--apparie ?` demande au clavier le `nodeId` du téléphone (affiché dans l'app). Pour le RSA : `--source rsa`. Raccourci : double-cliquer `lancer-windows.cmd` (questions au premier lancement, voir « Poste PC sur le terrain »). Tout peut aussi aller dans un fichier : `--config config.exemple.toml`.

Variante sans `uv run` (celle essayée ici) : `uv venv --python 3.12`, `uv pip install -e .`, puis `.venv\Scripts\noeud-large-bande.exe --source hackrf ...`.

`uv run` n'a pas pu être essayé sur le Mac (pas de réseau pour résoudre les versions) ; `uv venv` + `uv pip install` oui.

### 6. Diagnostic

```powershell
uv run --python 3.12 diagnostic-large-bande --source hackrf
uv run --python 3.12 diagnostic-large-bande --source rsa
```

Il répond à trois questions : le récepteur est-il vu (`hackrf_info`, ou recherche d'appareil par l'API RSA) ; quel niveau de bruit par case de 250 kHz entre 2,43 et 2,45 GHz et entre 5,79 et 5,81 GHz (médiane, 90e centile, max) ; combien de balayages par seconde pour 2,4 seule, 5,8 seule et les deux. Sortie réelle en source synthétique :

```
2. Bruit par case de 250 kHz, antenne branchée, sans émetteur proche (dB (non étalonné))
   fenêtre               médiane   90e centile   max
   2,43 à 2,45 GHz        -106.0       -105.0  -103.8
   5,79 à 5,81 GHz        -106.0       -105.0  -103.7
3. Cadence de balayage sur 2 s
   2,4 GHz seule     49.9 balayages/s, 334 cases par balayage
```

### Erreurs courantes

| Message | Cause probable | Que faire |
|---|---|---|
| `hackrf_sweep introuvable` | outils pas dans le `PATH` | invite radioconda, ou `--dossier-hackrf` |
| `hackrf_sweep arrêté (... hackrf_open() failed ...)` | HackRF absent, pilote, ou déjà pris (SDR#, GQRX, autre nœud) | `hackrf_info` ; fermer l'autre logiciel ; Zadig |
| `hackrf_sweep muet` | câble USB ou port qui ne fournit pas assez | autre câble, port USB direct |
| spectre 5,8 GHz vide alors que 2,4 GHz marche | `hackrf_sweep` ne prend qu'un `-f` | `--plage-unique` |
| `API RSA introuvable. Cherché : ...` | DLL ailleurs | `--dossier-rsa` |
| `aucun RSA trouvé` | USB 2, SignalVu-PC ouvert, alimentation | port USB 3, fermer SignalVu-PC |
| `RSA ... : erreur N (...)` | code d'erreur de l'API, texte de Tektronix entre parenthèses | lire le texte ; vérifier le nom de fonction |
| `serveur injoignable ou perdu` | URL, certificat, réseau | `ws://IP:8780/ws` en local ; `--tls-non-verifie` en `wss` auto-signé |
| aucune `detection` alors que le drone vole | seuil, gain trop bas, drone à 5,8 GHz | `diagnostic`, `--lna 32`, regarder le spectre sur la carte |

## Fichiers

| Fichier | Rôle |
|---|---|
| `largebande/recepteurs/hackrf.py` | analyse des lignes `hackrf_sweep`, assemblage des balayages, sous-processus, I/Q par `hackrf_transfer` ou SoapySDR |
| `largebande/recepteurs/rsa.py` | API Tektronix par `ctypes`, spectre par pas de 40 MHz, blocs I/Q |
| `largebande/recepteurs/synthetique.py` | monde simulé : Wi-Fi en rafales, DJI qui saute, antenne virtuelle qui tourne |
| `largebande/recepteurs/rejeu.py` | rejeu `.csv` (sortie de `hackrf_sweep`) ou `.jsonl`, enregistrement |
| `largebande/detection.py` | plancher, occupation, blocs, classement, sauts |
| `largebande/releve.py` | relèvement par les −3 dB, association cap / amplitude |
| `largebande/moteur.py` | tâches `scan`, `amplitude`, `iq`, mode relèvement, suivi du bloc |
| `largebande/client.py` | WebSocket, reconnexion, horloge, observateur de cap |
| `largebande/protocole.py` | construction et validation des messages |
| `largebande/acces.py` | adresse de la carte → WebSocket et jeton, masquage du jeton |
| `largebande/point_capture.py` | point de capture reçu, gardé sur disque, relu |
| `largebande/externe.py`, `entrees.py`, `relais.py` | source externe : conversion des lignes, lecteurs (UDP, entrée standard, fichier suivi), relais |
| `largebande/hackdrone.py` | entrée `hackdrone` : lecture du tableau de bord `pf-fusion`, émetteurs, distance, vitesse, confiance, indice, santé |
| `largebande/hackdrone_flux.py`, `hackdrone_spectre.py` | spectre de hackdrone en continu : `/ws/fft` ou `/api/fft/snapshot`, un message par bande |
| `largebande/hackdrone_iq.py` | suivi des captures I/Q de hackdrone, extraits, limites par émetteur et budget |
| `largebande/analyse.py` | analyse du signal : `snake_case` → protocole, famille → signature, phrase lisible |
| `largebande/flux_spectre.py` | règles communes du flux de spectre : nom de bande, 1 024 cases, 0,5 dB, repères, cadence par bande |
| `largebande/position.py` | position fixe du poste (`--position`), message `pose` |
| `largebande/poste.py` | questions du premier lancement, écriture de `poste.toml` |
| `lancer-windows.cmd`, `lancer.sh` | double-clic : préparation au premier lancement, nœud, carte |
| `demarrer.sh`, `relais-hackdrone.sh`, `relais.exemple.env`, `construire-kit.sh`, `kit/` | kit du PC SDR : lanceur unique, relais seul, réglages, construction de `relais-sdr.zip`, notice et prompt |
| `detecteur_exemple.py` | détecteur factice au format d'entrée de la source externe |
| `largebande/diagnostic.py` | récepteur vu, bruit, cadence |
| `serveur_bouchon.py`, `espion.py`, `telephone_simule.py` | essais sans l'app, lecture de `state`, téléphone qui tourne |
| `faux_pf_fusion.py` | faux tableau de bord hackdrone (partie A du protocole) pour les essais du relais |
| `tests/` | 168 tests `pytest` |

Tests : `.venv/bin/python -m pytest -q` → 168 réussis en 37 s (dont un faux `pf-fusion` avec WebSocket et routes I/Q, un bout en bout de 16 s contre le bouchon, un bout en bout jeton + point de capture + source externe UDP, et un essai des sous-processus HackRF avec de faux outils).

## Ce qui n'a pas été essayé

- Aucun vrai HackRF, aucun vrai RSA306B, aucun Windows. Les commandes `hackrf_sweep` et `hackrf_transfer`, le pilote, la DLL et toutes les signatures de l'API Tektronix sont non essayés.
- Format de sortie de `hackrf_sweep` : vérifié dans la documentation (`date, time, hz_low, hz_high, hz_bin_width, num_samples, dB, dB, ...`, une date par balayage). L'assemblage ne suppose pas que les lignes arrivent dans l'ordre des fréquences.
- Plusieurs `-f` dans une même commande `hackrf_sweep` : la documentation montre une seule plage `-f freq_min:freq_max`. Le nœud passe un `-f` par bande. Si `hackrf_sweep` refuse ou ne balaie que la dernière bande, ajouter `--plage-unique` : un seul `-f 2400:5875`, les cases hors bandes sont jetées (à 8 GHz/s annoncés, environ 0,5 s par balayage). La cadence réelle (balayages par seconde) est inconnue : c'est elle qui fixe la résolution temporelle de l'`amplitude` et du relèvement.
- SoapySDR (`--iq-hackrf soapy`) : écrit, jamais exécuté.
- Classement sur de vrais signaux DJI et Wi-Fi : jamais fait.
- `uv run` et `lancer-windows.cmd` : non lancés (pas de Windows ici ; le `.cmd` est relu ligne à ligne, ASCII, fins de ligne CRLF). `lancer.sh` essayé sur macOS.
- Détections enrichies, flux de spectre et extraits I/Q de l'entrée `hackdrone` : essayés seulement contre `faux_pf_fusion.py` et la fixture écrite d'après le contrat. Le code de hackdrone qui produit `analysis`, `iq` et `/api/iq` n'existait pas encore : noms et formes viennent de la partie A, rien n'a été vérifié contre lui. `/ws/fft` et `/api/fft/snapshot` sont lus dans le vrai code de `pf-fusion` (`src/pf/ui/server.py`, `fft_api.py`) mais n'ont pas été appelés sur un vrai `pf-fusion`.
- Message `capture` et champs `band`/`marks` contre le vrai serveur : non essayés. Le décodeur du serveur lu le 12 déc. à 18 h ne connaît pas encore `capture` : il répondra sans doute par une erreur (« type inconnu »), que le nœud écrit dans son journal sans couper.
- Flux de spectre des sources directes (`hackrf`, `rsa`) : la règle « un message par bande à chaque balayage » n'a tourné qu'en synthétique ; jusqu'à 2 × 5 messages par seconde d'environ 4 ko, soit 40 ko/s vers le serveur.
- Entrée `hackdrone` : essayée contre le vrai code du dépôt hackdrone en simulation (`pf-detect --source sim`), jamais contre `pf-detect --source rsa` ou `hackrf` avec un vrai récepteur, ni sur le PC Linux de l'équipe. Les émetteurs par salves et les émetteurs secondaires n'ont été vus que dans les tests, la simulation n'en produit pas.
- Jeton et point de capture contre le vrai serveur : seulement contre `serveur_bouchon.py`, qui imite les messages décrits dans `PROTOCOLE.md`.
- Latence cap / amplitude en vrai : le téléphone envoie sa `pose` à quelques Hz, l'observateur la lit dans `state` (4 Hz). À 12 °/s, 300 ms de décalage font 4° d'erreur. Le milieu des −3 dB ne corrige pas ce biais (les deux flancs glissent du même côté). **Tourner une fois dans chaque sens et faire la moyenne** l'annule.

## Essais à faire en premier sur place

1. **HackRF vu** (10 min). `diagnostic-large-bande --source hackrf`. Attendu : « OUI », un numéro de série, des niveaux et une cadence. Si « NON » : Zadig, autre câble.
2. **Cadence réelle** (5 min). Noter les balayages par seconde pour 2,4, 5,8 et les deux. Si moins de 5 par seconde sur les deux bandes : passer `--bin 500000` ou ne balayer que la bande du drone.
3. **Gain** (15 min). Sans drone, `--lna` 16, 24, 32 : garder le plus haut gain où le plancher reste stable. Drone allumé à 3 m : le pic ne doit pas dépasser le plancher de plus de 60 dB ni faire monter le plancher (sinon −8 dB de LNA).
4. **Ambiance sans drone** (10 min). `noeud-large-bande --source hackrf --serveur ... --enregistrer ambiance.jsonl`. Attendu : uniquement `wifi` et `unknown` dans le journal, aucune `dji`. Décision : seuils.
5. **Drone DJI allumé, au sol puis en vol à 100 m** (20 min), `--enregistrer dji.jsonl`. Attendu : un bloc de 10 ou 20 MHz continu, `dji` à plus de 0,6, sauts comptés. Noter les fréquences et largeurs vues. Ces deux fichiers se rejouent ensuite au calme : `--source rejeu --fichier dji.jsonl`.
6. **RSA306B** (30 min) : `diagnostic-large-bande --source rsa`. Si une fonction manque : ouvrir `RSA_API.h`, corriger le nom dans `rsa.py`. Comparer le plancher en dBm au HackRF.
7. **Relèvement** (20 min) : antenne directive, drone à 200 m dans une direction connue (repère au sol, boussole), deux tours dans chaque sens. Attendu : écart inférieur à 15° et relèvement visible sur la carte. Décision : garder la méthode −3 dB du nœud, ou le maximum du téléphone.
8. **I/Q** (5 min) : en tâche `iq`, vérifier dans le journal du serveur la taille des messages (environ 60 ko pour le HackRF) et que `hackrf_sweep` repart après chaque extrait.

## Sources

Ouvertes et vérifiées cette nuit :
- `hackrf_sweep`, options (`-f freq_min:freq_max` en MHz, `-l` 0 à 40 dB par pas de 8, `-g` 0 à 62 dB par pas de 2, `-a`, `-d`, `-w` de 2445 à 5 000 000 Hz, `-1`, `-N`, `-B`) et format de sortie texte : https://hackrf.readthedocs.io/en/latest/hackrf_tools.html
- HackRF, installation du logiciel (radioconda pour Windows, artefacts de l'onglet Actions) : https://hackrf.readthedocs.io/en/latest/installing_hackrf_software.html
- uv, installation (commande PowerShell) : https://docs.astral.sh/uv/getting-started/installation/
- Code du serveur de l'app lu directement : `app-tactique/src/server/engine.ts`, `hub.ts`, `orchestrator.ts`, `src/shared/bands.ts`, `codec.ts`, `protocol.ts`, `src/client/views/bearingSweep.ts`.

Reprises des études 04 et 05 (vérifiées par leurs auteurs), non rouvertes ici :
- Entrée maximale −5 dBm du HackRF, 8 GHz/s de balayage : https://hackrf.readthedocs.io/en/latest/hackrf_one.html
- API Tektronix, exemples Python, version Windows 3.11 : https://github.com/tektronix/RSA_API
- Enveloppe Python Linux de l'API et ses défauts connus : https://github.com/NTIA/tekrsa-api-wrap
- Fiche RSA306B : https://assets.testequity.com/te1/Documents/pdf/tektronix/RSA306B-Datasheet.pdf
- Fréquences DroneID (2 399,5 à 2 459,5 MHz et 5 756,5 / 5 776,5 / 5 796,5 MHz, liste partielle) : https://github.com/proto17/dji_droneid. Le scénario synthétique s'en inspire sur une grille de 15 MHz à 2,4 GHz et de 20 MHz à 5,8 GHz ; 2 474,5, 5 816,5 et 5 836,5 MHz sont ajoutés par hypothèse, pour faire sauter le bloc.

Non vérifiés (GitHub et zadig.akeo.ie injoignables deux fois depuis le poste, à 10 h et 10 h 40) : nombre maximal de `-f` dans `hackrf_sweep.c`, sortie `-r -` et option `-n` de `hackrf_transfer` (prises de `noeud-rtlsdr`, non essayées), page des versions GitHub du HackRF, Zadig, radioconda (emplacement d'installation, pilote inclus ?), SoapyHackRF (clé `hackrf`, gains `LNA`/`VGA`/`AMP`), emplacement de la DLL Tektronix, noms et structures de l'API RSA, étapes Linux de `tekrsa-api-wrap`.
