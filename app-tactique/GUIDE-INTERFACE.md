# Guide de l'interface

Visite guidée des écrans de l'app tactique. Les captures sont dans `captures/`.

## Ouvrir l'app

Lancer le serveur (`bun run demo` par exemple), puis ouvrir `http://localhost:8780`.

Au premier lancement, l'app demande ce qu'est l'appareil (voir plus bas). Ensuite :

- **Téléphone seul** : vue **opérateur**.
- **Écran de carte** : vue **commandement**.
- **PC avec carte Wi-Fi** ou **PC avec HackRF ou RSA306B** : vue **commandement** sur un écran large, vue **opérateur** sur un téléphone (le téléphone donne alors position et cap au PC).
- Le bouton **QR** affiche un QR code de l'adresse à scanner avec le téléphone. Il pointe vers la vue opérateur.

## Enregistrer l'appareil

Captures : `inscription-etat-major-1440.png`, `inscription-nuit-390.png`, `inscription-etat-major-1440-appairage-sdr.png`, `inscription-etat-major-390-appairage-wifi.png`.

L'écran « Cet appareil sur le terrain » propose quatre types, chacun avec son symbole de carte :

| Choix | Ce qu'il capte | `hello.agentClass` envoyé |
|---|---|---|
| Téléphone seul (Wi-Fi et Bluetooth) | Remote ID, points d'accès de drones | `phone-wifi` |
| PC avec carte Wi-Fi | carte interne ou Alfa en mode moniteur | rien depuis le navigateur : c'est le nœud du PC qui s'annonce |
| PC avec HackRF ou RSA306B | spectre 2,4 et 5,8 GHz, relèvements | idem |
| Écran de carte | rien | `ui` |

Le choix est gardé dans le navigateur (`localStorage`, clé `app-tactique.agent`). Pour le changer : bouton du type d'agent dans le cartouche (commandement) ou dans les réglages (opérateur). Un changement de type recharge la page.

Pour les deux types PC, l'écran suivant donne :

1. **La commande à lancer sur le PC**, avec l'adresse WebSocket du serveur, l'identifiant du nœud (`pc-xxxx` ou `sdr-xxxx`) et l'identifiant du téléphone apparié déjà remplis. Bouton **Copier**.
   - PC Wi-Fi sous Windows : `uv run noeud-rid ... ble` (Remote ID par le Bluetooth du PC). Le mode Wi-Fi de `noeud-rid` n'existe que sous macOS pour l'instant, la commande macOS est donnée en second.
   - PC SDR : `.venv\Scripts\python -m noeud.cli --source hackrf --centre 2437e6 --largeur 20e6 ...`, puis une variante `--source synthetique` pour vérifier le branchement sans matériel. Le RSA306B n'a pas encore de source dans le nœud.
2. **Un QR pour le téléphone de position.** Il ouvre la vue opérateur avec `agent=pose` et l'identifiant attendu par `--apparie`. Ce téléphone envoie sa pose sans classe d'agent. Si l'enregistrement a été fait depuis un téléphone, c'est lui le téléphone de position.

Si l'adresse du serveur est `localhost`, un avertissement rappelle qu'un autre PC ne la joindra pas : lancer `bun run lan` ou `bun run tunnel`.

Les capteurs du téléphone (GPS, boussole) exigent HTTPS ou `localhost`. Voir le README du serveur pour `bun run usb`, `bun run lan` et `bun run tunnel`.

## Paramètres d'adresse

| Paramètre | Valeurs | Effet |
|---|---|---|
| `vue` | `operateur`, `commandement` | choisit la vue |
| `version` | `etat-major`, `nuit`, `instrument` | choisit la version d'interface |
| `fond` | `tactique`, `plan-ign`, `ortho`, `opentopomap` | fond de carte |
| `rendu` | `heatmap`, `ellipse`, `point`, `faisceaux`, `combine` | rendu des pistes |
| `axe` | `top`, `back` | axe de visée du téléphone |
| `nom` | texte | indicatif de l'opérateur |
| `noeud` | texte | identifiant de nœud imposé (captures, essais) |
| `verite` | `1` | affiche la vérité terrain de la simulation |
| `onglet` | `carte`, `drones`, `agents`, `taches` | feuillet ouvert (commandement). L'adresse suit le feuillet choisi, on peut donc la copier ou la recharger. Les anciennes valeurs marchent encore : `noeuds` ouvre Agents, `pistes`, `annonces`, `spectre`, `journal`, `simulation` ouvrent la Carte sur ce panneau |
| `panneau` | `pistes`, `annonces`, `spectre`, `journal`, `simulation` | panneau ouvert dans la marge de la Carte |
| `jeton` | texte | jeton d'accès quand le serveur est lancé avec `JETON`. Gardé dans le navigateur (`localStorage`, clé `app-tactique.jeton`) |
| `capteurs` | `simules` | remplace GPS et boussole par une marche simulée (essai sur ordinateur) |
| `agent` | `telephone`, `pc-wifi`, `sdr`, `ecran`, `pose` | impose le type d'agent sans passer par l'écran d'enregistrement (captures, essais, QR d'appairage) |
| `demo` | `annonces`, `registre`, ou `annonces,registre` | jeux locaux ajoutés à l'état reçu, pour voir le rendu sans serveur à jour. `annonces` : deux agents Wi-Fi, une piste Wi-Fi, une piste non résolue et deux drones annoncés dont un suspect. `registre` : un registre de drones (un par piste, plus deux drones perdus), trois ordres (en cours, terminé, terminé en partie avec un refus) et les `caps.orders` des agents. Chaque jeu ne remplit que ce que le serveur laisse vide |
| `sw` | `0` | désactive le service worker |

Les réglages choisis dans l'interface sont gardés dans le navigateur (localStorage).

## Les trois versions

Les trois versions changent la disposition et la carte, pas seulement les couleurs.

- **État-major** : feuille de papier. Carte encadrée d'un double filet, marge à droite comme une légende de carte IGN. Courbes de niveau brunes, eau en bleu, magenta réservé à la menace. Pour le jour et l'écran de commandement.
- **Nuit** : fond sombre, carte en pleine page, panneaux flottants. Les couleurs vives sont éteintes, sauf la menace. Pour la nuit et pour préserver la vision nocturne.
- **Instrument** : noir et blanc à fort contraste, lisible en plein soleil. Côté opérateur, la carte est masquée par défaut : bande de cap et grand cadran seulement. Côté commandement, marge à gauche et barre d'état noire en bas.

Le sélecteur de version est dans l'en-tête (commandement) et dans les réglages (opérateur).

## La carte

### Fonds

- **Tactique** (par défaut) : courbes de niveau calculées en direct depuis le modèle de terrain Terrarium, ombrage du relief, Plan IGN très atténué en dessous pour les routes et les noms.
- **Plan IGN** : Plan IGN v2 de la Géoplateforme.
- **Photo IGN** : orthophotos IGN.
- **OpenTopoMap** : proposé, mais le serveur de tuiles n'a pas répondu pendant les essais.

Si des tuiles manquent, un bandeau « Fond de carte incomplet » s'affiche en bas de la carte.

### Habillage

- **Quadrillage UTM** : lignes kilométriques, chiffres en bord de carte (les deux gros chiffres sont les kilomètres). En bas à gauche, la coordonnée MGRS du centre et la taille du carreau.
- **Flèche du nord** : nord géographique, nord magnétique et nord du quadrillage, avec la déclinaison et la convergence du lieu.
- **Échelle** en bas à gauche. **Légende** en bas à droite, en trois rubriques (agents, drones, fond) et sur deux colonnes en grand écran. Fermée par défaut sous 1 600 px de large pour ne pas couvrir la carte (capture `commandement-etat-major-1440-legende.png`).

### Agents (nœuds)

Chaque agent porte un symbole inspiré de l'APP-6, choisi d'après sa classe (`agentClass`, ou déduite des `caps` comme le fait le serveur quand elle manque) :

- **Arcs Wi-Fi dans un cadre simple** : téléphone seul.
- **Arcs Wi-Fi sous une bande noire** : PC avec carte Wi-Fi. La bande en haut du cadre marque un poste fixe.
- **Pic de spectre sous une bande noire** : PC avec HackRF ou RSA306B.
- **Flèche** : téléphone qui ne fait que donner position et cap.
- **Antenne en fourche, symbole pâli** : RTL-SDR, en retrait.
- cadre plein : agent réel ; cadre en tirets : agent simulé ; cadre double : central.
- **Cône gris** : direction de visée (azimut). Sa largeur suit la précision du cap ou le lobe de l'antenne.
- **Cercle clair** : précision GPS.
- **Étiquette** : nom, mode radio (SCAN, AMPL, I/Q), élévation (▲ ou ▼ si plus de 5°), âge du dernier message (`+12 s`) ou `PERDU`.
- **Cinq barres** : niveau du signal reçu.
- Un nœud perdu depuis plus de 2 minutes disparaît de la carte. La liste des nœuds le garde, repliée.
- Un SDR lié à un téléphone (SDR virtuel ou RTL-SDR apparié) est fusionné avec le symbole du téléphone. Son mode est noté `SDR AMPL`.

### Pistes (menaces)

Le losange magenta est la menace. Cinq rendus au choix :

- **Chaleur** : carte de probabilité en bandes, comme des courbes d'isoprobabilité.
- **Ellipse** : ellipse d'erreur à 90 % et cercle CEP50.
- **Point** : position estimée et sa traînée.
- **Faisceaux** : relèvements des nœuds, en secteurs.
- **Combiné** : tout à la fois, allégé.

Règle de sécurité : tant que l'incertitude dépasse 60 m (CEP50), l'app n'affiche pas de point précis. Le losange porte un « ? » en tirets et la zone à 90 % est cerclée. L'étiquette donne « zone ±N m ».

**Un seul drone en vue.** Avec six pistes, les zones se superposaient. Désormais une seule piste porte sa zone, sa chaleur, ses faisceaux et sa traînée : la piste du drone choisi dans le registre, sinon la piste choisie sur la carte, sinon la plus précise. Les autres pistes gardent leur losange et une étiquette courte (titre et précision). Côté annonces Remote ID, seul le drone en vue montre son pilote, sa traînée, son vol et l'étiquette d'écart ; les autres gardent leur symbole et leur identifiant, et le trait d'écart reste visible s'ils sont suspects. Toucher un losange ou un drone annoncé le met en vue (capture `commandement-etat-major-1440-carte-drone-en-vue.png`).

**Étiquettes sans chevauchement.** À chaque mouvement de carte, l'app place les étiquettes par ordre d'importance (drone en vue, menaces, annonces suspectes, annonces, agent choisi, agents, pilotes). Chaque étiquette essaie la droite, la gauche, le dessus puis le dessous de son symbole ; si aucune place n'est libre, elle est masquée jusqu'au zoom suivant (le symbole reste, son nom est dans l'infobulle et pour les lecteurs d'écran). L'étiquette du drone en vue n'est jamais masquée.

**Position non résolue** : au-delà de 500 m de CEP90, l'app ne dessine plus ni zone ni hachures (elles couvraient toute la carte). Le losange est barré, en pointillés, et l'étiquette dit « position non résolue ». Dans la vue opérateur, la consigne devient « Position non résolue » et invite à faire un relèvement.

**Pistes Wi-Fi** : une piste ouverte par adresse MAC prend pour titre son nom (`label`, par exemple le SSID `TELLO-5A21C3`) ou, à défaut, « Wi-Fi » suivi de la MAC. La MAC s'affiche sous l'étiquette sur la carte (masquée sur téléphone). Le panneau Pistes donne la source (SDR, point d'accès Wi-Fi, trames Wi-Fi, Remote ID), la MAC, l'identifiant Remote ID et les agents qui la voient.

### Positions annoncées (Remote ID)

Captures : `commandement-etat-major-1440-annonces.png` (serveur, scénario « mixte-24-58 »), `commandement-etat-major-1440-annonces-demo.png` (jeu local `demo=annonces`).

Ce qu'un drone dit de lui-même ne se confond pas avec ce que les agents mesurent :

| | Mesuré | Annoncé |
|---|---|---|
| Forme | losange plein (ou tireté s'il est imprécis) | rond creux, croix de rotors |
| Étiquette | signature et fréquence, ou nom Wi-Fi | « annoncé » en italique, identifiant UAS, hauteur, vitesse, écart |
| Pilote | non montré | carré « P », relié au drone par des tirets encre |

- **Trait d'écart** : tirets magenta fins de la position annoncée à la position mesurée de la piste associée (`trackId`). Au-delà de 150 m, la valeur s'affiche au milieu du trait.
- **Suspect** (`isSuspect`) : trait plein épais sur un liseré clair, étiquette pleine « écart N m, suspect », anneau du drone en tirets épais et pastille « Suspect ». Dans la marge, sous la menace, un bandeau « Annonce suspecte : identifiant ».
- **Panneau Annonces** (feuillet Carte) : une fiche par drone, les suspects d'abord (filet magenta épais), puis les cohérents (filet vert) et les annonces sans mesure. Vol, écart, pilote, exploitant, agents qui captent avec leur RSSI, dernier contact. Toucher une fiche centre la carte sur le drone.

Attention à la lecture : le serveur ne déclare une annonce suspecte que si l'écart dépasse le CEP90 de la piste. Avec une piste non résolue (CEP90 de 700 m), un usurpateur décalé de 400 m reste « cohérent ». C'est voulu : on ne crie pas à l'usurpation sans mesure assez précise.

Avec la vérité terrain (`verite=1` ou bouton dans le panneau Simulation), le vrai drone apparaît en symbole creux, relié à l'estimation par un trait, avec l'erreur en mètres.

## Vue opérateur (téléphone)

De haut en bas en état-major :

1. **Bandeau** : état de la liaison, puces **GPS ±N m** et **Cap ±N°** (cadre vert si le capteur est accordé, rouge s'il est refusé ou absent ; toucher GPS relance la demande, toucher Cap ouvre la calibration), bouton réglages.
2. **Bannière d'alerte** : apparaît quand une nouvelle menace est confirmée. Son et vibration si activés.
3. **Carte** centrée sur l'opérateur, bouton **Me suivre**.
4. **Gonio** : cadran tourné dans le sens de la marche (cap en haut). L'arc magenta montre la direction de la menace et sa largeur d'incertitude. Au centre, le niveau du signal en dB et le rapport signal sur bruit. « sans radio » si aucun récepteur n'est lié au téléphone.
5. **Consigne** en gros : « À droite, 40° », « Droit devant » (moins de 10°), « Tu es dans la zone ». Dessous, la distance, l'azimut et la taille de la zone.
6. **S-mètre** de 24 segments et ligne de visée (azimut, élévation, axe).
7. **Actions** :
   - **Activer les capteurs** : demande GPS et boussole (obligatoire sur iPhone, par un toucher).
   - **Relèvement** : mesure de direction par balayage.
   - **Calibrer** : écran de calibration de la boussole.
   - **SDR virtuel** : lie au téléphone un récepteur simulé à antenne directive. Le bouton devient « Détacher le SDR virtuel ».

En version **nuit**, le cadran passe en haut et la carte en dessous. En version **instrument**, une bande de cap remplace la carte, et un bouton **Carte** la fait revenir.

### Relèvement

1. Tenir le téléphone devant soi.
2. Toucher **Démarrer le balayage** et tourner sur soi lentement, un tour en 20 secondes environ.
3. Le diagramme polaire se remplit. Le trait magenta est le maximum.
4. L'app donne le maximum, la largeur à −3 dB et la couverture du tour.
5. **Envoyer le relèvement** le transmet au serveur, qui l'ajoute à la fusion.

Il faut un récepteur lié au téléphone (SDR virtuel ou RTL-SDR apparié).

### Calibration

- Un huit animé montre le geste à faire pour calibrer le magnétomètre.
- La qualité de la boussole est affichée en clair (Stable, Moyen, Instable), avec la dispersion du cap.
- **Axe de visée** : « Haut du téléphone » (le téléphone pointe comme une flèche) ou « Dos du téléphone » (comme un appareil photo).
- **Lissage** : de nul à fort. Plus fort, le cap est plus stable mais réagit plus tard.
- **Alignement sur un repère** : viser un repère dont on connaît l'azimut sur la carte, puis corriger par pas de 1° ou 5°. La correction s'ajoute à la déclinaison magnétique, calculée automatiquement.

### Réglages

Indicatif, type d'agent, version, vue, rendu, fond de carte, suivi de position, son, QR code.

## Vue commandement (grand écran)

- **Cartouche** en haut (en bas en instrument) : titre, état de la liaison et écart d'horloge, choix de la vue, de la version, QR, puis les **feuillets**.
- **Feuillets** : Carte, Drones, Agents, Tâches, comme les intercalaires d'un classeur de cartes. Le feuillet ouvert est dans l'adresse (`onglet=`). Au clavier : Tab pour atteindre la rangée, flèches gauche et droite (ou Début et Fin) pour changer. Le chiffre à côté du nom compte les drones actifs, les agents en ligne et les ordres en cours. Sur téléphone, les quatre feuillets se partagent la largeur.
- **Carte** : rendus et fonds au-dessus, à gauche.
- **Menace** : en tête de la marge, titre de la piste principale, CEP50 et CEP90 (ou « position non résolue »), nombre de pistes, et le bandeau des annonces suspectes. Sans piste : « Bandes surveillées : 2,4 et 5,8 GHz, Remote ID ». Le 868 MHz et les RTL-SDR sont en retrait (cap du 12 décembre) : toujours affichés s'ils sont là, mais pâlis et rangés à la fin.
- **Feuillet Carte** : la carte et sa marge. La lecture « Menace » donne le drone ou la piste en vue et porte le bouton **Lancer une tâche sur ce drone**. Panneaux de la marge (`panneau=`) :
  - **Pistes** : chaque piste avec titre, statut, CEP50, CEP90, source, MAC, Remote ID, agents qui la voient et précision (précise, zone seulement, non résolue).
  - **Annonces** : drones qui s'annoncent par Remote ID (voir plus haut).
  - **Spectre** : spectre et cascade du nœud choisi.
  - **Journal** : événements du serveur.
  - **Simulation** : tout le pilotage du simulateur (voir plus bas).

### Feuillet Drones

Captures : `commandement-etat-major-1440-drones.png`, `commandement-nuit-1440-drones.png`, `commandement-etat-major-390-drones.png`, `commandement-nuit-390-drones-fiche.png`.

Le registre (`state.drones`) : chaque drone vu depuis le démarrage du serveur, gardé sur disque par le serveur.

- **Tri** : dernière vue (par défaut, le plus récent en haut), première vue, nom, état (actifs d'abord, suspects en tête).
- **Filtre** : texte (nom, numéro de série, MAC, SSID, protocole, identifiant), **Actifs seulement**, **Suspects seulement**.
- **Une ligne par drone** : heure de dernière vue en gras, heure de première vue dessous, et une **bande de temps** : le trait montre quand le drone a été vu sur la durée de la session (encre si actif avec un bout vert, gris si perdu, magenta si suspect). Puis nom, protocole et identifiants (n° de série, MAC, SSID), état (`actif`, `perdu`, pastille `suspect`), sources (Remote ID, Wi-Fi, SDR) et nombre de nœuds, position (`annoncée` ou `mesurée ±N m`), nombre de faiblesses publiques connues.
- **Vider le registre** : demande une confirmation (« Effacer les N drones du registre, y compris sur le disque du serveur ? »), puis envoie `clearDrones`.
- **Fiche du drone** (toucher une ligne, ou Entrée au clavier ; sur téléphone la page descend jusqu'à la fiche) : tout ce qu'on sait (heures, protocole, confiance, identifiants, sources, agents qui l'ont vu, pistes, position et coordonnées, pilote, bande), **Voir sur la carte** (ouvre la Carte, recentre et met ce drone en vue), **Lancer une tâche sur ce drone**, **Renommer** (`renameDrone`).
- **Fiche du protocole** : lue dans `GET /api/catalogue` (le catalogue de `Pocs/catalogue-drones`). Nom, statut (actuel, ancien, abandonné), modèles, ce qui se décode avec l'outil et le niveau de vérification, chiffrement, faiblesses publiques avec versions, conséquence, correction et lien vers la source. Si le catalogue ne répond pas, la fiche le dit (« Catalogue indisponible ») et le reste s'affiche normalement ; un nouvel essai est fait 15 s plus tard.

### Feuillet Agents

Captures : `commandement-etat-major-1440-agents.png`, `commandement-nuit-1440-agents.png`, `commandement-etat-major-390-agents.png`.

Agents groupés par classe (PC SDR, PC Wi-Fi, téléphones seuls, téléphones de position, RTL-SDR en retrait, écrans), avec le symbole et le nombre. Pour chacun :

- ce qu'il capte (radios, bandes, Remote ID oui ou non ; « supposé » quand l'agent n'a pas envoyé ses `caps`) et son identifiant ;
- sa **tâche en cours** : l'ordre qu'il exécute avec son avancement, sinon son mode radio (SCAN, AMPL, I/Q) et la fréquence accordée ;
- les **ordres connus** (`caps.orders`), ou « n'annonce aucun ordre » ;
- le niveau, le dernier contact, et **Lancer une tâche** (ouvre Tâches avec cet agent coché et un ordre qu'il sait faire).

Toucher une ligne ouvre la Carte et la centre sur l'agent.

### Feuillet Tâches

Captures : `commandement-etat-major-1440-taches.png`, `commandement-nuit-1440-taches.png`, `commandement-etat-major-390-taches.png`, `commandement-etat-major-1440-tache-depuis-drone.png`.

À gauche (en haut sur téléphone), **Lancer un ordre** :

| Ordre | Champs | Valeurs proposées |
|---|---|---|
| Surveiller une bande (`watchBand`) | bas, haut (MHz), durée (s) | la bande de la piste ou du drone (2,4 ou 5,8 GHz), sinon 2,4 GHz, 60 s |
| Rester sur un canal (`lockChannel`) | fréquence (MHz), durée (s) | fréquence de la piste, 30 s |
| Suivre une adresse MAC (`followMac`) | MAC, durée (s) | MAC du drone ou de la piste, 60 s |
| Enregistrer de l'I/Q (`captureIq`) | centre (MHz), débit (Méch/s), durée (ms) | fréquence de la piste, 20 Méch/s, 500 ms |
| Relèvement (`bearingSweep`) | piste | piste du drone choisi |
| Identifier (`identify`) | piste | piste du drone choisi |
| Décoder le DroneID (`decodeDroneId`) | centre (MHz) | fréquence de la piste |

- Le contexte (drone choisi dans le registre, sinon piste choisie sur la carte) est rappelé au-dessus des champs. **Reprendre les valeurs proposées** les remet après une saisie.
- **Agents** : les capables en premier et cochables ; les autres sont grisés avec la raison (« ne sait pas faire cet ordre », « n'annonce aucun ordre », « hors ligne »). **Cocher tous les capables**.
- **Lancer l'ordre** envoie `issueOrder`. Un champ manquant est signalé au lieu d'envoyer.
- Depuis un drone (fiche ou lecture « Menace »), l'ordre proposé est **Suivre une adresse MAC** si le drone a une MAC, sinon **Rester sur un canal**, avec les agents capables qui ont vu ce drone déjà cochés.

À droite (en dessous sur téléphone), **Ordres lancés** (`state.orders`, le plus récent en haut) : type, état global (envoyé, accepté, en cours, terminé, terminé en partie, échoué, refusé) avec un filet de couleur, identifiant, heure, paramètres, jauge de progression, puis une ligne par agent avec son état, sa jauge, son résultat ou la raison du refus. **Annuler** (`cancelOrder`) tant qu'un agent n'a pas fini.

### Jeton d'accès

Si le serveur est lancé avec `JETON=...`, il refuse tout appareil sans jeton. Ouvrir l'adresse affichée au lancement (elle se termine par `?jeton=...`). L'app garde le jeton, l'envoie dans `hello.token` et dans chaque appel `/api/*` (paramètre `jeton` et en-tête `x-jeton`). Le QR, le lien du téléphone de position et la commande `noeud-rid` du PC Wi-Fi (`--jeton`) le reprennent. Si le serveur refuse, un bandeau rouge le dit sous les feuillets (en haut de l'écran en vue opérateur) : « Le serveur refuse cet appareil : jeton absent ou faux. Ouvre le lien complet donné au lancement du serveur ». La commande du nœud SDR (`noeud.cli`) ne prend pas encore de jeton.

### Panneau Simulation

- **Scénario** : charger un scénario. « mixte-24-58 » (2,4 et 5,8 GHz, Remote ID, usurpateur), quand le serveur le propose, est placé en tête sur toute la largeur.
- **Simulation active** et **Amener la simulation ici** (recentre sur la position du téléphone, sinon sur le centre de la carte).
- **Outils** : Déplacer, + Téléphone seul, + PC Wi-Fi, + PC HackRF, + PC HackRF directif, + Drone, + Pilote (commande `addAgent` avec `agentClass`). Toucher la carte pour poser. En mode Déplacer, les agents et drones simulés se glissent à la souris.
- **Émission** : DJI 2,4 GHz (par défaut), DJI 5,8 GHz, Wi-Fi Parrot, puis les émissions 868 et 433 MHz marquées « en retrait ».
- **En retrait : RTL-SDR et 868 MHz** (repli fermé) : + RTL-SDR omni et directif. Rien n'est supprimé, tout est à l'écart.
- **Sélection** (toucher un agent ou un drone) : cap, altitude, vitesse, Trajectoire (toucher les points sur la carte puis terminer), Faire tomber ou Relever, Supprimer.
- **Remote ID** (drone choisi) : « Émet son Remote ID », transport (Bluetooth 4 ou 5, balise Wi-Fi, Wi-Fi NAN) et « Décalage annoncé (usurpation) » de 0 à 1 500 m. Chaque changement part en `setEmitterRemoteId`.
- **Paramètres** de simulation et de fusion (curseurs), choix des mesures utilisées (RSS, relèvements).
- **Vérité terrain** et erreur en mètres.
- **Enregistrement et rejeu** : démarrer, arrêter, rejouer un fichier de session, remettre les pistes à zéro.

## Application installable (PWA)

- Le manifeste et le service worker rendent l'app installable (« Ajouter à l'écran d'accueil »).
- L'app est mise en cache au premier chargement (réseau d'abord, cache en secours).
- Les tuiles de carte vues sont gardées en cache (jusqu'à 3000). Pour préparer une zone hors ligne, la parcourir avant de partir, à plusieurs niveaux de zoom.
- `bun run build` produit `dist/` (bundle minifié) et les icônes PNG.
