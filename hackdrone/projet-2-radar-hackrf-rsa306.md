# Projet 2 — Radar HackRF + analyseur de spectre Tektronix RSA 306

> Document de base pour la réflexion et la conception du projet, écrit lors du hackathon drone.
> Il résume la discussion d'équipe. Les **ajouts de Claude**, à vérifier, sont regroupés à la fin et signalés comme tels. L'équipe a explicitement laissé à Claude la conception du radar.

---

## 1. Contexte et question à résoudre

Le hackathon comporte **deux modules complémentaires** :

| Module | Question à laquelle il répond |
|---|---|
| Projet 1 : réseau d'opérateurs SDR + nœud central | **Où est le drone ?** Quelles sont ses coordonnées GPS ? |
| **Projet 2 (ce document)** : radar HackRF + RSA 306 | **Y a-t-il un drone, et à quelle distance est-il ?** Ce module fournit aussi la bande de fréquence à surveiller. |

Les deux modules forment **la première étape** du projet global : détecter un drone qui approche, puis le localiser.

---

## 2. Matériel

| Équipement | Rôle |
|---|---|
| **HackRF** | **Émetteur** : il envoie le signal radar. |
| **Tektronix RSA 306** (analyseur de spectre) | **Récepteur** : il capte l'écho du signal renvoyé par le drone. |

- Le HackRF est **porté par une personne** sur le terrain.
- La liste complète du matériel du hackathon sera fournie et devra être vérifiée.

---

## 3. Principe discuté

1. Le **HackRF émet** un signal.
2. Le signal **rebondit sur le drone**.
3. Le **RSA 306 capte l'écho**.
4. **Fréquence d'émission** envisagée : **autour de 3 GHz**, parce que peu de monde utilise cette bande.
5. **Effet Doppler** : comme le drone bouge, l'écho revient **décalé en fréquence**. Le RSA 306 doit donc **savoir quelle bande de fréquence regarder** pour capter cet écho décalé.
6. **Tout est à implémenter** : émission, réception et traitement.

---

## 4. Objectifs du module

- **Détection** : répondre à « est-ce qu'il y a un drone ? ».
- **Distance** : répondre à « à quelle distance est-il ? ».
- **Bande de fréquence** : on aimerait **localiser la bande de fréquence très précisément**.
  - Ce module doit **indiquer aux opérateurs du projet 1 la bande à écouter**. Chaque opérateur cale sa SDR sur cette bande.
  - L'équipe note qu'**il faut encore définir précisément à quoi sert** ce module, et donc ce qu'on attend exactement de cette bande.

---

## 5. Lien avec le projet 1

```
[HackRF] ──émission──► drone ──écho──► [RSA 306]
                                           │
                                           ▼
                           détection, distance, bande de fréquence
                                           │
                                           ▼
                   opérateurs du projet 1 : chaque SDR se cale sur la bande
```

---

## 6. Questions ouvertes (issues de la discussion)

- [ ] **À quoi sert exactement ce module ?** Détection seule, distance, fourniture de la bande aux opérateurs ?
- [ ] **Quel signal émettre** (forme d'onde) et à quelle fréquence exacte ?
- [ ] **Comment le RSA 306 sait-il quelle bande regarder**, compte tenu du décalage Doppler ?
- [ ] **Comment mesurer la distance** du drone ?
- [ ] Logiciel de pilotage : GNU Radio pour le HackRF ? SignalVu-PC ou l'API pour le RSA 306 ?
- [ ] Organisation sur le terrain : qui porte quoi, où est le PC qui pilote le RSA ?

---

## 7. Ajouts de Claude : pistes et points de vigilance (à vérifier en équipe)

> Ces points ne viennent pas de la discussion. Ce sont des propositions pour faire avancer la conception.

### 7.1 Point conceptuel important : bande du radar ≠ bande du drone
- L'**écho radar revient à la fréquence émise par le HackRF** (environ 3 GHz, plus quelques Hz de Doppler). Il **ne renseigne pas** sur la fréquence à laquelle **le drone émet** lui-même (télécommande et vidéo, souvent en 2,4 ou 5,8 GHz).
- Pour **donner aux opérateurs la bande à écouter**, le plus direct est d'utiliser le **RSA 306 en écoute passive**.
  - Il couvre environ **9 kHz à 6,2 GHz** avec environ **40 MHz de bande instantanée**, ce qui lui permet de balayer le spectre et de repérer les émissions du drone.
- On peut donc imaginer **deux rôles pour le RSA 306**, en alternance :
  1. **surveillance passive du spectre** pour trouver la bande du drone, qu'on transmet au projet 1 ;
  2. **réception radar** pour la détection et la distance.
- Si les SDR du projet 1 sont des RTL-SDR (limitées à environ 1,7 GHz), il faut vérifier que la bande trouvée leur est accessible.

### 7.2 Doppler : il donne la vitesse, pas la distance
- Le Doppler mesure la **vitesse radiale** : f_D = 2·v / λ.
- À **3 GHz**, λ = 10 cm. Un drone à 10 m/s produit donc un décalage de **f_D ≈ 200 Hz**.
- Ce **décalage est minuscule** par rapport à 3 GHz. Le RSA 306 doit donc regarder une **bande très étroite** autour de la porteuse, avec une résolution fine (bande de résolution de l'ordre de quelques Hz à quelques dizaines de Hz).
- Le Doppler a un gros avantage : il **élimine le fouillis fixe**. Les objets immobiles restent à 0 Hz, alors que le drone apparaît décalé.
- **Piste créative : la signature micro-Doppler des hélices.** Les pales en rotation créent des raies ou un étalement caractéristique autour de l'écho principal. Cette signature permet de **distinguer un drone d'un oiseau** ou d'un autre objet mobile. C'est un bon critère de détection.

### 7.3 Mesurer la distance
Trois formes d'onde possibles, de la plus simple à la plus ambitieuse :

| Forme d'onde | Ce qu'elle donne | Difficulté |
|---|---|---|
| **CW** (porteuse pure) | Détection et vitesse (Doppler), **pas de distance** | La plus simple : bon premier jalon |
| **FMCW** (chirp en rampe de fréquence) | **Distance** via la fréquence de battement, et vitesse | Il faut connaître exactement le chirp émis côté réception |
| **Impulsions ou code de phase** | **Distance** par temps de vol | Il faut un échantillonnage et une synchronisation précis |

- **Résolution en distance** ≈ c / (2·B). Avec les **20 MHz** du HackRF, elle est d'environ **7,5 m**.
- **Problème de synchronisation** : le HackRF et le RSA 306 ont des horloges séparées. Deux solutions :
  - **partager une horloge de référence à 10 MHz** : le HackRF dispose d'une entrée et d'une sortie d'horloge, et l'entrée de référence externe du RSA 306 reste à vérifier ;
  - **se servir du trajet direct** HackRF → RSA comme référence. Le signal direct arrive en premier ; on mesure le **retard de l'écho par rapport à ce signal direct** par corrélation. C'est le principe du **radar bistatique**, et il fonctionne sans câble de synchronisation.

### 7.4 Bilan de liaison et portée
- La puissance de sortie du HackRF est **faible vers 3 GHz**, de l'ordre de 0 à 5 dBm selon la documentation (à vérifier).
- La **surface équivalente radar** d'un petit drone est faible, de l'ordre de 0,01 m².
- Il faut **s'attendre à une portée courte**, probablement de quelques dizaines de mètres sans amplificateur. On peut l'estimer avec l'**équation radar** avant le terrain.
- Leviers pour gagner en portée :
  - **antennes directionnelles** (patch, Yagi, cornet) en émission et en réception ;
  - **amplificateur de puissance** en émission et **LNA** en réception ;
  - **intégration longue** (FFT longue, moyennage), qui apporte un gain de traitement.

### 7.5 Isolation émission / réception
- Le **signal direct** du HackRF vers le RSA sera **beaucoup plus fort que l'écho** et risque de saturer le récepteur.
- Remèdes :
  - **séparer physiquement** les antennes ;
  - les **orienter** de façon à limiter le couplage direct ;
  - faire un **filtrage Doppler** pour retirer la composante à 0 Hz.

### 7.6 Réglementation (à vérifier impérativement avec les organisateurs)
- **Émettre en RF est réglementé en France (ANFR).**
- Vers **3 GHz**, on trouve notamment des **radars aéronautiques** (2,9 à 3,1 GHz) et la **5G** (3,4 à 3,8 GHz).
- Il faut vérifier quelles bandes et quelles puissances sont **autorisées pendant le hackathon**.
- Les bandes ISM 2,4 et 5,8 GHz sont plus permissives, mais elles sont encombrées, notamment par les drones eux-mêmes.

### 7.7 Proposition de jalons
1. **Jalon 1 : écoute passive** du spectre avec le RSA 306, pour trouver la bande d'émission du drone et la transmettre au projet 1.
2. **Jalon 2 : radar CW Doppler** (HackRF en porteuse pure, RSA en bande étroite), pour détecter un objet en mouvement et estimer sa vitesse radiale.
3. **Jalon 3 : signature micro-Doppler**, pour distinguer un drone d'autres objets.
4. **Jalon 4 : FMCW ou bistatique avec référence par le trajet direct**, pour estimer la distance.
