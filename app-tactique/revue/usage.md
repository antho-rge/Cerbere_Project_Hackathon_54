# Revue d'usage — app tactique

Relecteur : usage et accessibilité (le visuel est traité à part). Sources : captures de `captures/`, code de `src/client/`, `GUIDE-INTERFACE.md`. Contrastes calculés sur les jetons de `styles/tokens.css` (formule WCAG 2.2).

Gravité : **bloquant** (la démo ou la tâche échoue), **gênant** (ralentit, fait douter, se lit mal dehors), **confort**.

Règle pour la refonte (Satoshi, rétro militaire, moins de gros rectangles) : garder `--cible` à 44 px minimum partout sur téléphone, garder le contour de focus `:focus-visible` de `styles/base.css`, et ne pas remplacer les cadres de boutons par du texte seul sans zone tactile. Un bouton sans cadre doit garder sa hauteur de 44 px.

---

## 1. Le jury, dix secondes devant l'écran de commandement

Capture : `commandement-etat-major-1440.png`, `commandement-etat-major-1440-annonces-demo.png`.

**Ce qu'il comprend** : c'est une carte, il y a des capteurs (symboles noirs avec cônes) et des cibles en magenta. Le titre « Menace » en haut à droite en gros magenta attire l'œil.

**Ce qu'il ne comprend pas** : le message central, annoncé contre mesuré. Il n'est visible que si on ouvre le panneau Annonces, et sur la carte il se confond avec le reste.

| # | Constat | Écran / composant / fichier | Gravité | Correction |
|---|---|---|---|---|
| 1.1 | Le message de la démo n'est pas à l'écran par défaut. La marge ouvre sur **Pistes** (liste de CEP), pas sur **Annonces**. Le chiffre « écart 300 m » n'est lisible que dans la marge, en corps 14 gris. | Commandement / marge / `views/commandView.ts`, `ui/announcedList.ts` (ou équivalent), `ui/threatHeader` | **bloquant** pour la démo | Ajouter sous le titre « Menace » un bloc unique, très gros : « Annonce : X · Mesure : Y · **Écart 300 m** » avec le verdict (« ne colle pas » / « cohérent »). Si une annonce suspecte existe, ouvrir la marge sur Annonces par défaut. Corps 32 px minimum pour l'écart. |
| 1.2 | Sur la carte, le trait d'écart (annoncé → mesuré) est un trait magenta fin de même couleur que les zones, les hachures, les losanges et les cônes. Avec 2 suspects, deux longs traits traversent toute la carte sans valeur visible (la valeur au milieu du trait est masquée par le placement d'étiquettes ou absente). | Carte / `map/announcedLayer.ts` | **bloquant** | Toujours afficher la valeur de l'écart sur le trait du drone en vue (priorité d'étiquette égale à celle du drone en vue, jamais masquée). Donner au trait d'écart un style propre que rien d'autre n'utilise (double trait ou trait encre avec flèches aux bouts) et les mots « annoncé » / « mesuré » aux deux extrémités. |
| 1.3 | Trop d'objets de même poids : 6 à 8 losanges magenta avec « zone ±N m », numéros de série tronqués « 1581F5…50500X », 7 agents avec badge SCAN/AMPL et 5 barres. L'œil ne sait pas où aller (Von Restorff : tout est souligné, donc rien). | Carte / `map/tracksLayer.ts`, `map/agentsLayer.ts` | gênant | Mode « présentation » (paramètre `presentation=1` ou touche) : n'afficher que le drone en vue, son annonce, son trait d'écart et les agents en symboles sans étiquettes de mode ni barres. Les autres pistes en points pâles. |
| 1.4 | Des commandes de réglage restent visibles en permanence pour le jury : 9 boutons de rendu et de fond sur la carte, 4 groupes dans l'en-tête (Écran, Opérateur/Commandement, Version, QR). Ce sont des réglages de préparation. | En-tête `ui/header.ts`, réglages carte `map/mapView.ts`, `styles/map.css` `.carte-reglages` | gênant | Ranger rendu, fond, version et choix de vue dans un seul menu « Réglages » repliable. Garder visible : onglets, état de liaison, QR. |
| 1.5 | La couleur rose de la carte de chaleur couvre un tiers de la carte et attire plus que l'annonce suspecte. | Carte / rendu Chaleur et Combiné / `map/heatmapImage.ts` | gênant | Rendu par défaut en démo : Ellipse ou Point. Réserver la chaleur à l'explication. |
| 1.6 | « 6 piste[s] », « CEP50 94 m CEP90 180 m » sous le titre : jargon et pluriel bricolé. | Marge / en-tête de menace | gênant | « Zone de ±94 m (1 chance sur 2) » ou simplement « précision ±94 m ». Accorder : « 6 pistes ». |

---

## 2. Parcours critiques

### 2.1 Enregistrer un agent (`/`)

Captures : `inscription-etat-major-1440.png`, `inscription-nuit-390.png`, `inscription-etat-major-1440-appairage-sdr.png`.

1. L'écran « Cet appareil sur le terrain » propose quatre lignes cliquables. Clair, un seul geste. ✔
2. Pour les PC : la commande à copier et un QR d'appairage.

| # | Constat | Fichier | Gravité | Correction |
|---|---|---|---|---|
| 2.1.a | Les quatre choix sont des lignes sans cadre ni flèche : rien n'indique qu'elles se touchent (affordance). La refonte « moins de gros rectangles » risque d'aggraver ça. | `views/registrationView.ts`, `styles/registration.css` | gênant | Ajouter un chevron « › » à droite et un état survol/appui ; garder toute la ligne cliquable, hauteur ≥ 64 px. |
| 2.1.b | Le choix est gardé en `localStorage` et le changer recharge la page. Sur la démo, un téléphone mal enregistré oblige à trouver le bouton d'agent caché dans les réglages. | `ui/agentButton.ts` | gênant | Rappeler en tête de vue opérateur, une fois, « Cet appareil : Téléphone seul · changer ». |
| 2.1.c | Titres orientés matériel (« PC avec HackRF ou RSA306B ») : bons pour l'équipe, mais « Écran de carte » ne dit pas qu'il s'agit du poste du chef. | `views/registrationView.ts` | confort | « Écran du chef (carte de commandement) ». |
| 2.1.d | La commande PC contient l'adresse `localhost` si le serveur est lancé ainsi ; l'avertissement existe, vérifier qu'il est au-dessus de la commande et pas en dessous. | idem | confort | Placer l'avertissement avant le bouton Copier. |

### 2.2 Trouver un drone dans le registre et ouvrir sa fiche (`onglet=drones`)

Capture : `commandement-etat-major-1440-drones.png`.

1. Onglet Drones (le compteur « 3 » en magenta indique les actifs). ✔
2. Recherche « Nom, n° de série, MAC, SSID », filtres Actifs / Suspects, tri. ✔
3. Clic sur une ligne → fiche à droite. ✔

| # | Constat | Fichier | Gravité | Correction |
|---|---|---|---|---|
| 2.2.a | Les lignes sont des `<tr tabindex=0>` avec `click` et `keydown` (vérifié : `droneRegister.ts:63`, `trackList.ts:59`, `agentRoster.ts:81`, `announcedList.ts:54`) ✔. Reste : un `<tr>` focalisable n'a pas de rôle de bouton pour les lecteurs d'écran. | `ui/droneRegister.ts:42-63` | confort | Mettre le nom du drone dans un `<button>` ou ajouter `role="button"` sur la cellule du nom. **Garder ces `keydown` dans la refonte.** |
| 2.2.b | La pastille texte « suspect » existe (`droneRegister.ts:56`) ✔, mais le tri par défaut (« Dernière vue ») ne met pas les suspects en tête ; dans la capture aucun suspect n'est visible au premier regard. | `ui/droneRegister.ts` | gênant | Tri « suspects d'abord, puis dernière vue » par défaut ; ligne suspecte avec filet gauche épais. |
| 2.2.c | Colonne « Faibl. » : abréviation obscure, expliquée seulement par `title` (survol, invisible au toucher). | `ui/droneRegister.ts:60,94` | gênant | « Failles connues » en entier, ou retirer la colonne du tableau et garder l'info dans la fiche. |
| 2.2.d | La fiche montre des identifiants internes : « d-1 actif simulé », « Pistes m-1, k-1 », « Confiance 70 % » sans dire de quoi. | `ui/droneSheet.ts` | confort | Masquer les identifiants internes ; « Confiance d'identification : 70 % ». |
| 2.2.e | « Vider le registre » est en rouge en haut, près du titre, à portée de clic. La confirmation existe (bien), mais l'action est trop visible pour une action rare. | `ui/droneRegister.ts:164` | confort | Déplacer dans un menu « … » ou en bas de la liste (« cacher le siège éjectable »). |
| 2.2.f | Heures affichées « 10: 44: 36 » avec un espace après les deux-points (B612 Mono + espacement ou formatage). Lecture hachée. | `ui/format*.ts` ou CSS `.mono` | confort | Vérifier le formatage ; pas d'espace dans une heure. |

### 2.3 Lancer une tâche sur un drone

Capture : `commandement-etat-major-1440-tache-depuis-drone.png`.

1. Depuis la fiche drone ou la marge : « Lancer une tâche sur ce drone ». ✔ (raccourci contextuel, bon)
2. Bascule sur l'onglet Tâches, formulaire pré-rempli (MAC, durée), agents capables cochés. ✔
3. Bouton « Lancer l'ordre ».

| # | Constat | Fichier | Gravité | Correction |
|---|---|---|---|---|
| 2.3.a | Trois mots pour la même chose : onglet « **Tâches** », bouton « Lancer une **tâche** sur ce drone », titre « Lancer un **ordre** », colonne « Ordres lancés », bouton « Lancer l'**ordre** ». | `ui/tabs` (libellés), `ui/orderForm.ts:70-74`, `ui/orderList.ts`, `ui/droneSheet.ts` | gênant | Un seul mot partout : « Tâche » (plus parlant pour le jury). |
| 2.3.b | Le bouton « Lancer l'ordre » est sous la liste des agents, hors de l'écran à 900 px de haut. Après le clic dans la fiche, l'utilisateur voit un formulaire sans bouton d'action. | `ui/orderForm.ts`, `styles/sheets.css` | gênant | Bouton collant en bas de la colonne (`position: sticky; bottom: 0`) avec le résumé « 5 agents · 60 s ». |
| 2.3.c | La colonne de droite « Ordres lancés » est vide et prend 2/3 de l'écran ; la colonne utile est étroite (380 px). | `views/commandView.ts`, `styles/sheets.css` | confort | Inverser les largeurs tant qu'aucun ordre n'existe, ou formulaire au centre. |
| 2.3.d | Le contexte « Valeurs proposées pour le drone Anafi a71e » est un encadré à filet bleu facile à rater ; si on change d'ordre dans la liste, on ne sait plus pour quel drone on travaille. | `ui/orderForm.ts` | confort | Titre du formulaire : « Tâche sur Anafi a71e » ; lien « changer de drone ». |
| 2.3.e | La liste des ordres affiche un statut texte par ordre ✔ mais n'a ni `aria-live` ni `role="status"` : le changement « envoyé → en cours → terminé / refusé » n'est pas annoncé, et à l'œil il arrive dans la colonne de droite, loin du bouton. | `ui/orderList.ts:34-39` | gênant | Message de confirmation juste sous le bouton (« Tâche envoyée à 5 agents ») en `role="status"`, plus `aria-live="polite"` sur la liste. |

### 2.4 Lire l'écart annoncé / mesuré

Voir 1.1 et 1.2. En plus :

| # | Constat | Fichier | Gravité | Correction |
|---|---|---|---|---|
| 2.4.a | Dans le panneau Annonces, « Écart : écart 300 m » répète le mot ; « Vol : h 40 m 2,0 m/s » est codé (h = hauteur). | `ui/announced*.ts` | gênant | « Écart 300 m », « Hauteur 40 m · 2,0 m/s ». |
| 2.4.b | Le suspect est signalé par un fond rose et un texte magenta ; le cohérent par un filet vert. La phrase « Suspect : la position annoncée ne colle pas à la mesure » porte l'information en texte : bien. Le filet vert seul ne dit rien aux daltoniens, mais la phrase « Cohérent avec la mesure » compense. ✔ | — | — | Garder la phrase dans la refonte. |
| 2.4.c | La règle « suspect seulement si l'écart dépasse le CEP90 » (guide) n'est pas visible : un écart de 400 m affiché « cohérent » surprendra le jury. | Panneau Annonces | gênant | Afficher le seuil : « Écart 400 m, sous le seuil de doute (700 m) : mesure trop imprécise pour conclure ». |
| 2.4.d | Le numéro de série (`1581F5FJD0840984069X`) sert de titre de carte ; illisible à voix haute. | Annonces, carte | confort | Titre = modèle ou nom court (« DJI 069X »), série en sous-ligne (le registre fait déjà ça). |
| 2.4.e | RSSI en liste « PC Wi-Fi -81 dBm, Tel Bravo -84 dBm, … » coupée en milieu de valeur (« -95 / dBm »). | Annonces | confort | Une ligne par agent, ou `white-space: nowrap` par couple agent-valeur. |

### 2.5 Relèvement au téléphone (`/?agent=telephone`, bouton Relèvement)

Captures : `operateur-etat-major-390.png`, `operateur-releve-390.png`.

1. Bouton « Relèvement » en bas à gauche, grand. ✔
2. Fenêtre : consigne « Tiens le téléphone devant toi et tourne… 20 secondes ». ✔ Bonne consigne.
3. Diagramme polaire, « Mesure en cours », « Maximum au 061°, largeur ±5°, couverture 14 % ».
4. « Arrêter », « Envoyer le relèvement », « Fermer ».

| # | Constat | Fichier | Gravité | Correction |
|---|---|---|---|---|
| 2.5.a | Hiérarchie des boutons inversée : **Arrêter** est plein (principal), **Envoyer le relèvement** est en contour. Le but de l'opérateur est d'envoyer. | `views/bearingSweep.ts`, `styles/dialogs.css` | gênant | Envoyer = principal et pleine largeur, en bas (zone du pouce) ; Arrêter et Fermer secondaires. |
| 2.5.b | On peut envoyer avec 14 % de couverture : rien n'avertit qu'un demi-tour n'a pas été fait. | `views/bearingSweep.ts` | gênant | Barre de progression du tour (0–100 %), bouton Envoyer actif à partir de ~70 % ou avec avertissement « tour incomplet ». Retour haptique (`navigator.vibrate`) au tour complet : l'opérateur ne regarde pas l'écran en tournant. |
| 2.5.c | Pendant le tour, l'opérateur ne voit pas l'écran (il tourne, bras tendu, antenne dans l'autre main). La seule information est visuelle. | idem | gênant | Bip ou vibration de fin, et chiffre du maximum en très gros (≥ 40 px) quand c'est fini. |
| 2.5.d | Les cercles du polaire sont en `--trait` (#c5cab4) : **1,46:1** sur le fond. Invisibles au soleil. | `views/bearingSweep.ts`, `--trait` | gênant | Cercles en `--encre-2` (5,7:1) fins ; N/E/S/O déjà lisibles. |
| 2.5.e | « -55 dB » : unité ambiguë (dBm ? relatif ?). | idem | confort | « -55 dBm » ou « signal 62 % ». |
| 2.5.f | La fenêtre recouvre tout ; le cap actuel du téléphone n'y figure pas en gros alors que l'opérateur en a besoin pour tourner régulièrement. | idem | confort | Petit cap courant « 032° » en gros au centre du polaire. |
| 2.5.g | Le bouton du bas passe de « SDR virtuel » à « Détacher le SDR virtuel » (fond noir) : le libellé change de longueur et de sens selon l'état ; l'opérateur ne sait pas si c'est un état ou une action. | `views/operatorView.ts` | confort | Interrupteur explicite « SDR virtuel : activé / désactivé ». |

---

## 3. Téléphone dehors

### 3.1 Cibles tactiles (minimum 44 × 44 px)

`--cible: 44px` est bien défini et utilisé par `button` dans `styles/base.css`. Mais plusieurs règles l'écrasent :

| Élément | Hauteur | Fichier | Gravité |
|---|---|---|---|
| « Me suivre » (vue opérateur) | 38 px, texte 12 px | `styles/operator.css:82-88` `.suivre` | gênant — c'est le bouton de carte le plus utilisé dehors |
| Réglages de carte (rendu, fond) | 32 px, 30 px sous le point de rupture | `styles/map.css:179`, `:524` | gênant si affichés sur téléphone |
| Bouton Légende | 32 px | `styles/map.css:443` | confort |
| Bouton d'agent | 36 px | `styles/agents.css:332` | confort |
| Boutons de l'en-tête en version Nuit | 32 px | `styles/agents.css:392` | confort (bureau) |
| `button.discret` (« Reprendre les valeurs », « Cocher tous ») | 34 px | `styles/sheets.css:167` | confort (bureau) |
| Lecture de tâche | 36 px | `styles/sheets.css:90` | confort |
| Onglets de feuille | 40 px | `styles/sheets.css:16` | confort |
| Cases à cocher d'agents (Tâches, vue 390) | ~20 px de case ; vérifier que le `<label>` entier est cliquable | `ui/orderForm.ts` | à vérifier |

Correction : interdire toute `min-height` inférieure à `var(--cible)` dans les règles qui s'appliquent sous 600 px ; pour les petits boutons de bureau, garder le visuel compact mais étendre la zone tactile avec un pseudo-élément `::after { inset: -6px }`.

Points forts : barre du bas Relèvement / Calibrer / SDR virtuel à ~54 px, pleine largeur, à portée de pouce. GPS / Cap / menu à 66 px. ✔

### 3.2 Contraste en plein soleil

Le soleil direct écrase le contraste ; viser **7:1** (AAA) pour tout texte lu dehors, 4,5:1 minimum ailleurs.

| Couleur sur fond | État-major | Nuit | Instrument |
|---|---|---|---|
| `--encre` | 12,98 ✔ | 10,56 ✔ | 19,54 ✔ |
| `--encre-2` (texte secondaire, « Visée 077° », « 3,0 km au 031° ») | **5,74** ⚠ < 7 | **4,80** ⚠ | 12,64 ✔ |
| `--menace` (consigne « À gauche, 47° », titres de piste) | **4,98** ⚠ | 6,33 | **4,96** ⚠ |
| `--hydro` (chiffres du quadrillage, badges AMPL) | 4,75 | 5,72 | 7,33 ✔ |
| `--attention` | **4,11 ✘** (échoue AA en petit texte) | 8,57 | 5,36 |
| `--ok` | 5,23 | 7,80 | 6,23 |
| `--courbe` (filet sous les titres de fenêtre, courbes) | 3,67 (décoratif) | 3,46 | 4,82 |
| `--trait` (bordures, cercles du polaire, bordures d'onglets) | **1,46 ✘** (non-texte < 3:1) | **1,40 ✘** | 19,54 |

Constats :
- **gênant** — La consigne principale de l'opérateur (« À gauche, 47° ») est en `--menace` : 4,98:1. Grande taille donc conforme AA, mais en plein soleil le magenta moyen sur crème se délave. En instrument aussi (4,96). → Assombrir `--menace` en clair à ~#9e0a63 (≈ 7:1) pour le texte, garder la teinte vive pour les symboles de carte.
- **gênant** — Ligne secondaire de la consigne (« 3,0 km au 031°, zone de ±220 m ») en `--encre-2` : 5,74:1. C'est la distance : information de premier rang dehors. → `--encre` pleine.
- **gênant** — `--attention` à 4,11:1 en État-major : échoue AA 1.4.3 pour tout texte de moins de 18,66 px gras. → #7d5600 (≈ 5,6:1).
- **gênant** — `--trait` utilisé pour des bordures porteuses de sens (onglets, cases, cercles du polaire) à 1,46:1 : échoue 1.4.11 (3:1). → bordures fonctionnelles en `--encre-2`.
- La version **Instrument** est la bonne pour dehors (encre 19:1) : la proposer automatiquement sur téléphone, ou un bouton « Plein soleil » visible, pas caché dans les réglages.
- Capture `operateur-instrument-390.png` : c'est la meilleure vue opérateur. Bande de cap en haut (« 077 » noir sur blanc), grand cadran, consigne centrée, distance en encre pleine, cinquième bouton « Carte » en bas. **La refonte doit partir de cette disposition pour le téléphone**, pas de la version État-major. Trois réserves :
  - **gênant** — Le centre du cadran montre « – – dB » et « sans radio » en rouge quand il n'y a pas de SDR : la zone la plus visible de l'écran affiche une absence. → Sans radio, mettre au centre la distance à la cible (« 3,5 km ») ; garder « dB » pour le cas où le signal existe. `ui/dial.ts`.
  - **gênant** — Rien ne dit vers quelle cible on est guidé. → Nom de la cible au-dessus de la consigne (« TELLO-5A21C3 · suspect »), touchable pour changer de cible.
  - **confort** — Le S-mètre vide (25 cases `--eteint` #dcdcdc sur blanc, 1,3:1) prend une ligne entière pour ne rien dire. → Le masquer quand il n'y a pas de radio.

### 3.3 Usage à une main

- ✔ Les actions sont en bas (Relèvement, Calibrer, SDR).
- **gênant** — Le menu (☰) et l'état GPS/Cap sont en haut à droite, hors de portée du pouce sur un 6,1". Acceptable pour des réglages rares.
- **gênant** — La carte prend ~60 % de la hauteur (`operateur-etat-major-390.png`) et la consigne de guidage ~20 %. Dehors, l'opérateur a besoin de la consigne d'abord. → Proposer la répartition inverse, ou carte repliable d'un geste ; la version Instrument le fait déjà (carte masquée).
- Dans la fenêtre Relèvement, « Fermer » est le bouton le plus bas (zone du pouce) : risque de fermer au lieu d'envoyer. Voir 2.5.a.

### 3.4 Texte trop petit (< 14 px sur téléphone)

| Élément | Taille | Fichier |
|---|---|---|
| `.elevation` (« ▲ 3° haut ») | 11,5 px, `--encre-2` | `styles/operator.css:250` |
| « Me suivre » | 12 px | `styles/operator.css:88` |
| Libellé ligne `operator.css:88` / `:443` | 12 px | `styles/operator.css` |
| Étiquettes de carte | 10–11 px | `styles/map.css:32,76,458` |
| Badges agents (SCAN, AMPL) | 10,5–11 px | `styles/agents.css:107,125,163,197` |
| `--petit` | 12 px | `styles/tokens.css:23` |

Correction : plancher à 13 px sur bureau et 15 px sur téléphone pour tout texte à lire ; les étiquettes de carte à 12 px minimum avec halo.

### 3.5 Dépendance au survol

- `title` porte des informations seulement au survol : « Faiblesses connues » (`ui/droneRegister.ts:60,94`), scénarios de simulation (`ui/simPanel.ts:66`), nom du type d'agent (`ui/agentButton.ts:49`), et les étiquettes de carte masquées par collision (« le nom est dans l'infobulle », guide). Au toucher, rien. → Remplacer par du texte visible ; pour la carte, toucher un symbole doit afficher son étiquette.

---

## 4. Densité et hiérarchie

**Affiché en permanence et qui ne devrait pas l'être** (commandement) :
- Sélecteurs de rendu et de fond sur la carte (9 boutons). → menu Réglages.
- Sélecteurs Écran / Opérateur-Commandement / version dans l'en-tête. → menu Réglages.
- « horloge +0 ms » à côté de Liaison : utile au débogage seulement. → afficher seulement si le décalage dépasse 500 ms.
- Coordonnée MGRS, déclinaison et convergence, chiffres UTM : bons pour un militaire, bruit pour le jury. → garder, mais plus discrets en mode présentation.
- Barres de signal et badges de mode sur chaque agent. → seulement sur l'agent choisi.
- Liste des pistes : chaque fiche répète « confirmée » et « Position zone seulement ». → ne montrer que ce qui diffère.

**Ce qui manque au premier regard** :
- L'écart annoncé / mesuré en chiffre (voir 1.1).
- Le nombre de drones et de suspects en tête (« 3 drones, 2 suspects »).
- Sur la carte, une légende minimale toujours ouverte : losange = mesuré, rond = annoncé, trait = écart (la légende est fermée par défaut sous 1 600 px).
- Côté opérateur : la cible courante (« Cible : TELLO-5A21C3 ») au-dessus de la consigne « À gauche, 47° ». On ne sait pas vers quoi on est guidé.

---

## 5. Libellés

| Actuel | Problème | Proposé | Fichier |
|---|---|---|---|
| CEP50 / CEP90 | jargon balistique | « précision ±94 m » ; détail CEP en fiche | marge, `ui/trackList.ts` |
| « 6 piste[s] » | pluriel bricolé | « 6 pistes » | en-tête de menace |
| Tâches / ordre / tâche | trois mots | « Tâche » partout | `ui/orderForm.ts`, `ui/orderList.ts`, `ui/droneSheet.ts` |
| « Faibl. » | abréviation | « Failles connues » | `ui/droneRegister.ts:94` |
| « Écart : écart 300 m » | doublon | « Écart 300 m » | panneau Annonces |
| « h 40 m » | codé | « Hauteur 40 m » | panneau Annonces |
| « -55 dB » | unité floue | « -55 dBm » | `views/bearingSweep.ts` |
| SCAN / AMPL / I/Q | mode radio technique | garder sur l'agent choisi seulement ; infobulle → texte dans la fiche | `map/agentsLayer.ts` |
| « Liaison » + carré vert | état porté par la couleur ; « Coupé, nouvel essai 5 s » est bien | « Connecté » / « Coupé » avec icône différente | `ui/header.ts:47` |
| « sans radio » en rouge dans le cadran | alarmant, ne dit pas quoi faire | « Pas de radio : signal non mesuré » en gris, ou lien « Activer le SDR virtuel » | `ui/dial.ts` |
| « position non résolue » | technique | « Position inconnue, faire un relèvement » (la vue opérateur le dit déjà) | `map/tracksLayer.ts` |
| « Feuille de situation » sous le titre | ok, ton militaire | — | — |
| Tutoiement (« Choisis », « Tiens », « lance-le ») | cohérent sur toute l'app ✔ | garder | — |

États vides :
- « Aucun ordre lancé. Choisis un ordre et des agents, puis lance-le. » ✔ bon modèle (dit quoi faire).
- À vérifier : registre vide, aucune annonce, aucune piste, liaison coupée. Chacun doit dire pourquoi (« Aucun drone capté depuis 10:37 ») et quoi faire (« Vérifie que les agents sont en SCAN »).

Erreurs :
- « Liaison coupée, rien n'est effacé » ✔ précis.
- Le changement de libellé du bouton « Vider le registre » en « Demande envoyée » pendant 3 s n'est pas annoncé aux lecteurs d'écran et disparaît seul. → `role="status"` à côté.

---

## 6. Accessibilité

| # | Constat | WCAG | Fichier | Gravité | Correction |
|---|---|---|---|---|---|
| 6.1 | Focus visible : `:focus-visible { outline: 3px solid var(--menace) }` ✔. Le `outline: 0` de `command.css:424,484` ne touche que `.cadre-carte` (décor). **À garder dans la refonte.** Attention : contour magenta sur fond magenta (fiches suspectes, bouton « 2 annonces suspectes ») = invisible. | 2.4.7 | `styles/base.css` | gênant | Double contour : `outline: 3px solid var(--encre); box-shadow: 0 0 0 5px var(--feuille)`. |
| 6.2 | Lignes de tableau focalisables (`tr tabindex=0`) sans gestion de clavier vérifiée. | 2.1.1 | `ui/droneRegister.ts`, `ui/trackList.ts`, `ui/agentRoster.ts` | gênant | Voir 2.2.a. |
| 6.3 | Onglets : `role="tab"` et `aria-selected` ✔. Vérifier les flèches gauche/droite et `tabindex=-1` sur les onglets inactifs (motif ARIA). | 4.1.2 | `ui/tabs.ts` | confort | Ajouter la navigation aux flèches. |
| 6.4 | Information par la seule couleur : état de liaison (carré vert/rouge), barres de signal, filet vert « cohérent », badge AMPL bleu vs SCAN noir, compteur magenta de l'onglet Drones. Le suspect a du texte ✔. | 1.4.1 | `ui/header.ts`, `map/agentsLayer.ts`, `styles/sheets.css` | gênant | Ajouter forme ou texte : « Connecté » / « Coupé », icône différente. |
| 6.5 | Carte : la seule voie vers un drone est le clic sur un symbole SVG/canvas. Le registre et la liste des pistes sont l'alternative clavier ✔, à condition que 6.2 soit réglé. | 2.1.1 | `map/*` | — | — |
| 6.6 | Mouvement : `prefers-reduced-motion` coupe les animations ✔. Le clignotement `clignote 1s infinite` (`base.css:164`) clignote sans fin hors réduction : 1 Hz reste sous le seuil de 3 Hz, mais distrait. L'animation `huit` (calibration, infinie) est légitime. | 2.2.2, 2.3.1 | `styles/base.css:164` | confort | Limiter le clignotement à quelques cycles, comme `operator.css:65`. |
| 6.7 | Annonces dynamiques : `aria-live` sur liaison, consigne opérateur, fiche drone, journal ✔. La fiche drone en `polite` relira toute la fiche à chaque mise à jour du serveur (toutes les secondes ?). | 4.1.3 | `ui/droneSheet.ts:52` | gênant (lecteur d'écran) | Retirer `aria-live` de la fiche ; annoncer seulement les changements d'état (« devenu suspect »). Même vérification pour la consigne opérateur : ne pas annoncer chaque degré. |
| 6.8 | `#app aria-live="off"` ✔, `<html lang="fr">` ✔. | 3.1.1 | `index.html` | — | — |
| 6.9 | Fenêtre Relèvement et Calibrer : `<dialog>` natif avec `showModal()` ✔ (focus piégé, Échap, retour du focus gérés par le navigateur). Attention : Échap ou « Fermer » pendant un tour jette la mesure sans avertir. | 2.4.3 | `views/bearingSweep.ts:17-73` | confort | Si un tour est en cours, « Fermer » demande « Abandonner ce relèvement ? ». **Garder `<dialog>` dans la refonte.** |

---

## 7. Les dix corrections les plus utiles, classées

1. **Écart annoncé / mesuré en chiffre géant sous « Menace »**, avec verdict, et marge ouverte sur Annonces quand un suspect existe. (1.1) — `views/commandView.ts`, marge.
2. **Trait d'écart avec sa valeur toujours visible** et un style que rien d'autre n'utilise, extrémités nommées « annoncé » / « mesuré ». (1.2) — `map/announcedLayer.ts`.
3. **Mode présentation** : un seul drone en vue, autres pistes pâles, agents sans badges, réglages repliés, rendu Point/Ellipse. (1.3, 1.4, 1.5, 4)
4. **Relèvement : Envoyer en principal, progression du tour, vibration en fin de tour, Envoyer bloqué sous ~70 % de couverture.** (2.5.a–c) — `views/bearingSweep.ts`.
5. **Contraste soleil** : consigne opérateur et distance en encre pleine ou magenta assombri (≥ 7:1), `--attention` corrigé, bordures fonctionnelles ≥ 3:1. Proposer Instrument par défaut sur téléphone. (3.2) — `styles/tokens.css`, `styles/operator.css`.
6. **Cibles ≥ 44 px sur téléphone**, à commencer par « Me suivre » (38 px) et les réglages de carte (30–32 px). (3.1) — `styles/operator.css:82`, `styles/map.css`.
7. **Un seul mot « Tâche »** et bouton « Lancer la tâche » collant en bas du formulaire. (2.3.a–b) — `ui/orderForm.ts`.
8. **Lignes du registre ouvrables au clavier** et suspects mis en avant dans le registre. (2.2.a–b, 6.2)
9. **Libellés** : CEP → « précision ±N m », « 6 pistes », « Écart 300 m », « Hauteur 40 m », « Failles connues », dBm. (5)
10. **Focus visible sur fond magenta** (double contour) et états non portés par la seule couleur (liaison, cohérent). (6.1, 6.4)

---

## Pour la refonte (à ne pas casser)

- Conserver `--cible` (44 / 52 px) et l'appliquer aux boutons « sans rectangle » via la zone tactile, pas le visuel.
- Conserver `:focus-visible` et `prefers-reduced-motion`.
- Satoshi : vérifier les chiffres tabulaires (`font-variant-numeric: tabular-nums`) pour les caps, heures et distances, qui sautent sinon à chaque mise à jour. Satoshi les propose ; B612 Mono reste préférable pour les valeurs qui changent en direct.
- Satoshi est plus fin que B612 : en plein soleil, ne pas descendre sous le poids 500 pour le texte courant du téléphone.
- Garder les phrases de verdict des annonces (« Suspect : … », « Cohérent avec la mesure ») : ce sont elles qui portent le sens, pas la couleur.
