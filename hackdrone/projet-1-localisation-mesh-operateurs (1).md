# Projet 1 — Localisation de drone par réseau d'opérateurs SDR (mesh)

> Document de base pour la réflexion et la conception du projet, écrit lors du hackathon drone.
> Il résume la discussion d'équipe. Les **ajouts de Claude**, à vérifier, sont regroupés à la fin et signalés comme tels.

---

## 1. Contexte et question à résoudre

Le hackathon comporte **deux modules complémentaires** :

| Module | Question à laquelle il répond |
|---|---|
| **Projet 1 (ce document)** : réseau d'opérateurs SDR + nœud central | **Où est le drone ?** Quelles sont ses coordonnées GPS et à quelle distance est-il ? |
| Projet 2 : radar HackRF + RSA 306 | **Y a-t-il un drone, et à quelle distance est-il ?** Ce module fournit aussi la bande de fréquence à surveiller. |

C'est la **première étape** du projet global. Elle doit répondre aux questions suivantes :
- Est-ce qu'un drone arrive sur nous ?
- Où est-il ?
- À quelle distance est-il ?
- Quelles sont ses coordonnées GPS ?

Pour l'instant, l'objectif est la **localisation** et non le décodage du signal : on veut être sûr qu'un drone approche et savoir où il se trouve.

---

## 2. Principe général

1. **Des opérateurs sont déployés sur le terrain.** On connaît leur position GPS.
2. Ils sont **dispersés pour couvrir le terrain** et pour offrir une **diversité spatiale**. L'ensemble forme une grille, ou maillage (*mesh*), d'opérateurs localisés.
3. **Chaque opérateur porte une SDR branchée en USB sur son téléphone.**
4. Le **module 2** (HackRF + RSA 306) indique la **bande de fréquence à regarder**.
5. Chaque opérateur se cale sur cette bande et **l'analyse**.
6. Les données de tous les opérateurs remontent à un **nœud central**.
7. Le nœud central **localise le drone par triangulation** en combinant l'amplitude du signal reçue par chaque opérateur avec sa position GPS.

---

## 3. Architecture retenue

```
┌──────────────────────────┐
│  Opérateur (× N)         │
│  SDR ──USB──► Téléphone  │
│  (web app : acquisition, │
│   pré-traitement, carte) │
└────────────┬─────────────┘
             │ 5G
             ▼
┌──────────────────────────┐
│  Serveur relais          │
│  (VPS léger)             │
│  - reçoit les données    │
│  - rediffuse les         │
│    positions             │
│  - désigne qui envoie    │
│    l'IQ                  │
└────────────┬─────────────┘
             │
             ▼
┌──────────────────────────┐
│  PC de terrain (calcul)  │
│  - triangulation         │
│  - stockage / traitement │
│    des IQ                │
│  - GNU Radio             │
└──────────────────────────┘
```

Chaîne retenue : **opérateur → serveur → PC (nœud de calcul)**.

---

## 4. Détail des composants

### 4.1 Opérateur : SDR + téléphone

- La SDR est branchée en **USB** sur le téléphone. Le modèle reste à confirmer avec la liste du matériel ; les SDR de type RTL-SDR ont été évoquées.
- Le téléphone fait tourner une **application** dont les rôles sont les suivants :
  - acquisition des données de la SDR ;
  - **pré-traitement local** (voir 4.2) ;
  - envoi des données au serveur ;
  - **affichage d'une carte** : en tant que nœud, l'opérateur veut voir sa propre position, celle des autres opérateurs et celle du drone.

**Choix technique de l'application : web app (navigateur)**
- On développe une application classique avec un back-end et un front-end.
- On a choisi le **navigateur** parce qu'il « tourne partout » : Safari, Brave, PC… Il suffit de taper l'adresse de l'app.
- Un portage en natif reste possible plus tard si nécessaire, mais le navigateur est la solution à privilégier pour le hackathon.

### 4.2 Pré-traitement sur le téléphone (point clé)

Le **volume de données** est le principal problème. On ne veut **pas envoyer l'IQ brut** de tout le monde, car c'est beaucoup trop lourd.

Pistes discutées pour alléger les données dès le téléphone :
- **Enlever le bruit** : c'est déjà une bonne piste.
- **Implémenter des filtres** pour se concentrer sur la source intéressante et spécialiser l'analyse.
- **Ne garder que l'amplitude (puissance) du signal**, sous forme de **courbe d'amplitude** dans le temps.
  - Le contenu du signal ne nous intéresse pas pour l'instant. On ne pense d'ailleurs pas pouvoir le décoder avec des RTL-SDR.
  - **Ce qui compte, c'est l'amplitude** et la position GPS de l'opérateur qui la mesure.
  - On n'envoie plus d'IQ, seulement la courbe d'amplitude, ce qui réduit énormément le volume de données.
- Ces calculs se font **en local sur le téléphone**. On n'envoie ensuite que l'essentiel au nœud central.

### 4.3 Stratégie d'envoi des données

| Qui | Envoie quoi | Pourquoi |
|---|---|---|
| **Tous les opérateurs** | Leur **courbe d'amplitude** et leur **position GPS** | On a besoin de l'amplitude de tout le monde pour la triangulation |
| **L'opérateur qui reçoit le signal le plus fort** | En plus, les **données IQ brutes** | Pour classifier le signal ensuite ou faire d'autres traitements (« s'amuser un peu ») |

- C'est le **serveur qui désigne** l'opérateur chargé d'envoyer l'IQ.
- L'usage exact des IQ (classification, etc.) sera défini plus tard.

### 4.4 Communication téléphone → nœud central

Options passées en revue :

| Option | Verdict |
|---|---|
| Wi-Fi | Évoqué |
| Bluetooth, y compris en mesh (comme les applis utilisées en manifestation) | Portée d'environ **50 m**, jugée insuffisante (« c'est pas fou ») |
| **5G** | **Retenu** : on peut envoyer sans problème, jusqu'au « bout de la terre » |

Remarque de l'équipe : un téléphone est limité en radios (Wi-Fi, Bluetooth, réseau cellulaire). On ne dispose pas d'une infinité d'options.

Le **protocole d'envoi** reste à définir précisément (format des messages, fréquence d'envoi, etc.).

### 4.5 Serveur relais

- Un **petit VPS** est disponible, avec **2 Go de RAM et 1 cœur CPU**. Il est fait pour des tâches légères : faire passer un peu d'informations, des points GPS, etc.
- Un **Raspberry Pi** a aussi été évoqué comme nœud central.
- **Rôle du serveur** : il sert surtout de **relais** entre les téléphones et le PC.
  - Il **reçoit** l'essentiel des données.
  - Il **rediffuse la position des autres opérateurs**, pour la carte dans l'app.
  - Il **sélectionne l'opérateur qui envoie l'IQ** : celui qui reçoit le signal le plus fort.

### 4.6 PC de terrain (nœud de calcul)

- On part du principe qu'**il y a un PC de terrain**.
- **Pourquoi un PC plutôt que le VPS ou un Raspberry Pi :**
  - **Contrainte mémoire et stockage** : les données IQ représentent très vite **plusieurs gigaoctets** (RAM et stockage). L'équipe considère cette contrainte comme **très importante**.
  - Le VPS (2 Go de RAM) ne suffira pas pour traiter les IQ.
- **Travaux du PC :**
  - **triangulation** à partir des amplitudes et des positions GPS, qui donne la position du drone ;
  - réception, stockage et traitement des **données IQ** (classification, analyses supplémentaires) ;
  - utilisation prévue de **GNU Radio**.
- **Est-ce lourd en calcul ?**
  - La **triangulation seule** est peu coûteuse : un PC classique suffit.
  - Le coût vient surtout des **données IQ**, en mémoire comme en volume.

---

## 5. Contraintes identifiées

1. **Mémoire et stockage** : les IQ atteignent vite plusieurs Go. C'est la contrainte principale.
2. **Bande passante** : envoyer de l'IQ est très lourd. D'où le pré-traitement local et la règle « un seul opérateur envoie l'IQ ».
3. **Radios disponibles sur le téléphone** : Wi-Fi, Bluetooth, cellulaire. Seule la 5G offre une portée suffisante.
4. **Capacités du VPS** : 2 Go de RAM et 1 cœur, donc limité au rôle de relais.

---

## 6. Questions ouvertes (issues de la discussion)

- [ ] **Liste du matériel** : quel modèle de SDR, combien d'unités, quelles antennes ?
- [ ] **Protocole d'envoi** vers le serveur : format des messages, fréquence, WebSocket ou autre ?
- [ ] **Que fait le nœud central** en plus de la triangulation ?
- [ ] **Quel pré-traitement exactement** sur le téléphone : quels filtres, quelle fenêtre d'amplitude ?
- [ ] **Critère de choix** de l'opérateur « le plus fort » qui envoie l'IQ, et règles de bascule.
- [ ] **Quantité d'IQ** à envoyer : en continu, ou par fenêtres sur événement ?
- [ ] **Usage futur des IQ** : classification du drone, identification du modèle ?
- [ ] **Interface entre les projets 1 et 2** : comment la bande de fréquence est-elle transmise aux opérateurs ?
- [ ] Vérifier si des moyens supplémentaires sont disponibles (« on verra demain s'il y a des modes qui sont revenus »).

---

## 7. Ajouts de Claude : points de vigilance techniques (à vérifier en équipe)

> Ces points ne viennent pas de la discussion. Ce sont des remarques pour orienter la suite.

### 7.1 Couverture en fréquence des SDR
- Une **RTL-SDR** classique couvre en gros **24 MHz à 1,7 GHz**.
- Beaucoup de liaisons drones grand public sont en **2,4 GHz** et **5,8 GHz** (télécommande et vidéo). Certaines télécommandes longue portée utilisent 433, 868 ou 915 MHz, et certaines vidéos analogiques 1,2 ou 1,3 GHz.
- **Si les SDR sont des RTL-SDR, elles ne verront pas le 2,4 ou le 5,8 GHz** sans convertisseur de fréquence. **Il faut le vérifier en priorité dans la liste du matériel.**

### 7.2 Web app et SDR en USB
- L'accès à une SDR USB depuis un navigateur passe par **WebUSB**. Il fonctionne sur **Chrome et Edge (Android et PC)**, mais **pas sur Safari ni sur iOS**.
- Conséquence : les opérateurs devraient avoir des **téléphones Android avec Chrome** et un câble ou adaptateur **USB OTG**. Prévoir aussi la consommation de batterie de la SDR.
- Des pilotes RTL-SDR en JavaScript ou WebAssembly existent et peuvent servir de point de départ.

### 7.3 Localisation à partir de l'amplitude
- Le terme exact est plutôt **trilatération ou multilatération par puissance reçue (RSSI)**.
- La **précision est limitée** : multitrajets, orientation du drone, gain des antennes, écarts de calibration entre SDR.
- Méthodes possibles, de la plus simple à la plus fine :
  1. **barycentre pondéré** par la puissance (rapide, robuste) ;
  2. **moindres carrés** avec un modèle de perte en espace libre ou log-distance ;
  3. **filtrage dans le temps** (Kalman ou particulaire) pour suivre la trajectoire.
- Il faut **calibrer les SDR entre elles** : même signal de référence, même gain fixe, AGC désactivée.
- Pour aller plus loin :
  - **TDOA** (différence de temps d'arrivée), beaucoup plus précis, mais qui demande une synchronisation très fine entre récepteurs, difficile avec des RTL-SDR ;
  - **AoA** (angle d'arrivée), avec des antennes directionnelles.

### 7.4 Horodatage
- Pour combiner les courbes d'amplitude de plusieurs opérateurs, il faut des **horodatages cohérents** : heure GPS ou réseau du téléphone, avec chaque échantillon d'amplitude daté.

### 7.5 Ordres de grandeur du volume IQ
- RTL-SDR à 2,4 Méch/s, IQ sur 8 bits : environ **4,8 Mo/s**, soit à peu près **38 Mbit/s**.
- **1 minute ≈ 290 Mo, 10 minutes ≈ 2,9 Go**, ce qui confirme la contrainte mémoire.
- Pistes pour réduire ce volume :
  - envoyer l'IQ **par courtes fenêtres déclenchées** quand la puissance dépasse un seuil ;
  - **décimer et filtrer** autour du signal avant envoi.
- Une courbe d'amplitude à 10 points par seconde ne pèse que quelques **Ko par minute**.
