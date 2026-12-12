# Revue visuelle : vers « militaire et minimaliste »

Relecture du 12 déc. 2026 sur les 37 captures de `captures/` et les styles de `src/client/styles/` + couches carte `src/client/map/`.
Demande du porteur : Satoshi, plus de rétro, militaire et minimaliste, plus de gros rectangles, « clean ».

## 0. Diagnostic en trois lignes

1. **Trop de cadres.** Presque chaque élément a une bordure de 1,5 à 3 px en encre (`button` de base, `.segments`, `.feuillets`, `.cadre-carte` avec double filet, étiquettes `SCAN/AMPL` encadrées, puces GPS/Cap). L'œil lit des boîtes, pas de l'information.
2. **Trop de barres d'état épaisses à gauche.** Le même motif « filet coloré de 5 à 8 px à gauche » revient au moins neuf fois (pistes, annonces, ordres, fiche, avertissements, commande, qualité, contexte, bandeau d'accès). C'est le tic n° 1 des interfaces générées.
3. **Le rétro vient de la carte papier.** Fond crème `#eef0e4`, courbes bistre, B612, double filet d'état-major, diagramme de déclinaison, gros chiffres UTM en bord de carte, chaleur en bandes hachurées, compas gradué à l'ancienne. À retirer ou réduire à un trait.

Règle pour tout le chantier : **une bordure ne sert qu'à séparer deux zones, jamais à décorer un élément.** Hiérarchie par la taille, la graisse et l'alignement ; couleur seulement pour l'état.

---

## 1. Inventaire : quoi retirer, où, par quoi le remplacer

Légende : 🅁 = rectangle / boîte, 🅡 = rétro, 🄰 = tic « fait par IA ».

### 1.1 Cadre général (tous les écrans du commandement)

| # | Écran / composant | Fichier : sélecteur | Problème | Remplacer par |
|---|---|---|---|---|
| 1 | En-tête, groupes de boutons « Écran », « Opérateur/Commandement », « État-major/Nuit/Instrument », « QR » | `base.css` : `button` (l. 44-46, bordure `--epais` encre) ; `.segments button[aria-checked]` (l. 136, aplat encre) ; `command.css` : `.cartouche` | 🅁 Quatre blocs encadrés noirs à droite du titre, plus lourds que le titre lui-même. | Sortir ces réglages de l'en-tête : un seul bouton texte « Réglages » (ou icône 20 px + libellé) qui ouvre le panneau existant `.reglages` (`dialogs.css`). Les choix restants y deviennent des listes radio en texte, état actif = graisse 600 + point 6 px, sans fond. |
| 2 | Trois « versions » État-major / Nuit / Instrument | `tokens.css` : `:root[data-version=…]` ; `command.css` l. 412-565 ; `sheets.css` l. 801-850 | 🅡 Trois mises en page différentes = trois fois plus de surface à soigner, et « Instrument » est un cockpit noir rétro. | Deux thèmes seulement, clair et sombre, même mise en page. « Instrument » devient une option « Contraste renforcé » qui ne change que les jetons (épaisseur de trait, texte 16 px), jamais la disposition. Suivre `prefers-color-scheme` par défaut. |
| 3 | Titre « Repérage drone » + « Feuille de situation » en mono | `command.css` : `.titre h1`, sous-titre en `--mono` | 🅡 « Feuille de situation » en machine à écrire = pastiche administratif. | Titre en Satoshi 500 16 px, pas de sous-titre (ou l'heure UTC/locale en chiffres tabulaires à la place, utile). |
| 4 | Voyant « Liaison » carré vert | `base.css` : `.voyant` (l. 151-163) | 🅁 Carré bordé. | Point plein 6 px, sans bordure, texte « Liaison » en `--encre-2`. Rouge d'alerte seulement si coupé. Retirer « horloge +0 ms » quand l'écart est < 50 ms. |
| 5 | Onglets Carte / Drones / Agents / Tâches | `sheets.css` : `.feuillets button` (l. 18-46 : bordure `--trait`, onglet actif bordure encre + `border-top-width: 4px` + `::after` qui bouche le filet) | 🅁🅡 Intercalaires de classeur, quatre boîtes. | Onglets texte nus, 15 px/500, `--encre-2` ; actif en `--encre` 600 avec un trait de 2 px **sous** le mot (largeur du mot), posé sur le filet 1 px de la barre. Supprimer `::after`, `border-top-width`, les fonds. Compteurs « 3 », « 7 » en `--encre-2` tabulaires, pas en magenta. |
| 6 | Filet sous les onglets | `command.css` : `.onglets` (l. 100), `.cartouche` (l. 20) | Deux filets épais `--epais` encre empilés. | Un seul filet 1 px `--filet` sous la barre d'en-tête+onglets fusionnés sur **une ligne** : titre à gauche, onglets ensuite, liaison + Réglages à droite. Hauteur 48 px. |
| 7 | Cadre de la carte | `command.css` : `.cadre-carte` (l. 58-60 : `border: --cadre` + `outline 1px` décalé de 4 px) | 🅁🅡 Double filet d'état-major, le signe le plus « carte papier » de l'interface. | Carte bord à bord : ni bordure ni outline. Elle occupe toute la hauteur sous l'en-tête et toute la largeur moins la marge droite. |
| 8 | Marge droite (panneau menace + pistes) | `command.css` : `.marge` (l. 69, filet gauche) ; en nuit fond `--feuille` | OK sur le principe. | Garder un filet 1 px `--filet` à gauche, fond identique au fond de page (pas de `--feuille` différent). Largeur 360 px fixe. |
| 9 | Focus | `base.css` : `:focus-visible` (l. 82 : `outline 3px` magenta) | 🄰 Anneau magenta épais. | `outline: 2px solid var(--ami); outline-offset: 2px`. Le rouge est réservé à la menace. |

### 1.2 Carte (`?agent=ecran&onglet=carte`)

| # | Composant | Fichier : sélecteur / couche | Problème | Remplacer par |
|---|---|---|---|---|
| 10 | Barre d'outils « Chaleur Ellipse Point Faisceaux Combiné » + « Tactique Plan IGN Photo IGN OpenTopoMap » | `map.css` : `.carte-reglages .segments` (l. 176, fond `--feuille`) + `button` de base | 🅁 Neuf boutons encadrés collés en haut à gauche, posés sur la carte : le plus gros « rectangle » de l'écran. | Un seul contrôle compact en haut à droite de la carte : libellé texte « Affichage · Combiné ▾ » et « Fond · Tactique ▾ », fond `--fond` à 92 % d'opacité, pas de bordure, menu déroulant en liste texte. Ou mieux : déplacer ces deux choix dans la marge, sous la lecture menace, en deux lignes de texte. |
| 11 | Étiquettes de mode `SCAN`, `AMPL`, `I/Q` à côté de chaque agent | `map.css` : `.agent-mode` (l. 271-282 : bordure 1px + fond halo ; I/Q en aplat encre ; AMPL bordure hydro) | 🅁 Petites boîtes partout sur la carte, 7 fois. | Texte nu 10 px/500 majuscules non espacées, `--encre-2`, collé au nom : « Tel Bravo  scan ». Seul un mode actif sur demande (I/Q, AMPL) passe en `--ami`. Pas de fond, pas de cadre, halo texte 2 px couleur fond (`text-shadow` ou `paint-order: stroke`). |
| 12 | Barres de signal sous chaque agent | `map.css` : `.agent-signal i` (l. 310-335, `outline 1px halo`) | Bruit : 4 barres × 7 agents. | Retirer de la carte (l'info est dans l'onglet Agents). Agent hors liaison = symbole à 40 % d'opacité. |
| 13 | Symboles d'agents : cadre tireté + icône Wi-Fi / spectre | `map/agentsLayer.ts`, `map.css` : `.symbole-agent`, `.agent.choisi .symbole-agent` (outline 2px magenta) | 🅁 Rectangles tiretés 24×16 avec pictogramme. | Symbologie OTAN simplifiée : **rectangle ami 1,25 px de trait, 18×12, sans remplissage**, une seule lettre ou glyphe de fonction au centre (W = Wi-Fi, S = SDR, T = téléphone) en Satoshi 9 px/700. Sélection : trait 2 px `--ami`, pas d'outline décalé. Tireté seulement pour « simulé » (garder cette règle, elle est bonne). |
| 14 | Cônes de relèvement gris + trait noir | `map/agentsLayer.ts` (l. 41-50 : `fill-color friendly`, `line-width 1.4`) | Lourds, gris sale sur fond crème. | Trait axial 1 px `--ami` à 70 %, cône en remplissage `--ami` à 6 %, pas de bord. |
| 15 | Menaces : losanges tiretés magenta + « ? » + étiquette en boîte tiretée | `agents.css` : `.menace[data-precision="non-resolue"] .menace-etiquette span` (l. 42-43 : bordure tiretée + fond halo) ; `map.css` : `.menace.choisi .symbole-menace` (outline 2px) | 🅁🅡 Boîtes tiretées autour du texte + « ? » dans le losange. | Losange hostile OTAN 14 px, trait 1,5 px `--alerte`, vide si position non résolue, plein si mesuré. Étiquette texte nu 12 px/600 `--alerte` + ligne 2 « ±180 m » 11 px tabulaire `--encre-2`. Aucun cadre. Sélection : trait 2,5 px + étiquette en `--encre`. |
| 16 | Annonce Remote ID « Suspect » en pavé magenta plein | `agents.css` : `.ecart-etiquette.suspect` (l. 184), `.ecart-etiquette` (l. 175-176) | 🅁🄰 Pavé de couleur plein. | Mot « suspect » en `--alerte` 11 px/700 sous l'identifiant, sans fond. Le trait annoncé→mesuré (`announcedLayer.ts` l. 38-52 : liseré papier 7 px + trait 3 px) passe à un trait unique 1,5 px `--alerte`, tireté si cohérent, plein si suspect. Supprimer le liseré de 7 px. |
| 17 | Zone de chaleur : bandes d'isoprobabilité + hachures + aplat rose sur toute la zone | `map/tracksLayer.ts` (l. 34 `fill-pattern HATCH_IMAGE`, l. 41 fill, l. 77 trait 2,5 px pointillé) ; `map/heatmapImage.ts` | 🅡🄰 Le gros nuage rose hachuré domine tout l'écran (capture `…-1440.png`). | Deux contours seulement : CEP50 trait plein 1,25 px `--alerte`, CEP90 trait tireté 1 px `--alerte` à 60 %. Remplissage CEP50 à 5 % maximum. Supprimer le motif de hachures (`HATCH_IMAGE`) et les anneaux concentriques ; garder la carte de chaleur pixelisée uniquement en mode « Chaleur » explicite, en dégradé monochrome `--alerte` 0→25 %, sans bandes. |
| 18 | Rectangle tireté magenta « zone non résolue » | `tracksLayer.ts` l. 62-69 | Trait correct mais s'ajoute à tout le reste. | Garder, 1 px, 50 %. |
| 19 | Grille UTM avec gros chiffres en bord (`94₀`, `99₈`) sur pastilles halo | `map.css` : `.grille-bord span` (l. 70), `.grille-coin` (l. 101) ; `map/utmGrid.ts` | 🅡 Convention IGN imprimée : charmante mais rétro. | Garder la grille (utile au tir de coordonnées) en 1 px `--filet` à 50 %. Chiffres en bord : 10 px tabulaires `--encre-2`, sans pastille de fond, sans le petit/gros chiffre. Coin bas : « 32U KU 9438 9959 » seul, même style. |
| 20 | Flèche du nord avec diagramme de déclinaison « décl. 3,1° E / conv. 2,1° O » | `map.css` : `.nord` (l. 118) ; `map/chrome.ts` | 🅡 Diagramme de marge de carte papier. | Un « N » 11 px/700 sur un trait vertical de 16 px. Déclinaison dans la Légende, pas sur la carte. |
| 21 | Échelle graphique encadrée « 100 m » | `map.css` : `.maplibregl-ctrl-scale` (l. 19-21) | 🅁 | Trait 1 px avec deux taquets de 4 px, libellé 10 px tabulaire au-dessus. Pas de fond. |
| 22 | Bouton « Légende » encadré + boîte de légende | `map.css` : `.legende` (l. 438-439), `.legende-bouton`, `.pastille` (l. 479-483 : filets 2px bistre) ; `agents.css` : `.pastille.ecart.suspect` (l. 210 : 4px) | 🅁🅡 | Bouton texte « Légende » sans cadre, en bas à droite, à côté de l'attribution. Panneau : fond `--fond`, filet 1 px, lignes symbole + intitulé alignées sur une grille 24 px / reste. |
| 23 | Avis de carte | `map.css` : `.carte-avis` (l. 496-497, bordure attention) | 🅁 | Ligne de texte en haut de la carte, fond `--fond` 92 %, point de couleur 6 px. |
| 24 | Fond de carte « Tactique » (courbes bistre, forêt, papier crème) | `map/style.ts` (l. 38-42, 70, 106-108) ; `map/palette.ts` ; `map/contours.ts` | 🅡 Toute la couleur « carte d'état-major ». | Voir §2.6. |

### 1.3 Marge droite : lecture de la menace et pistes

| # | Composant | Fichier : sélecteur | Problème | Remplacer par |
|---|---|---|---|---|
| 25 | Libellé « Menace » + gros titre magenta « Wi-Fi 2,437 GHz » + « CEP50 94 m CEP90 180 m 6 piste[s] » en mono | `command.css` : `.lecture-menace` (l. 73-94) ; `ui/threatReadout.ts` | 🅡 Mélange B612 / mono machine à écrire. En Instrument : boîte 3 px rouge (l. 494-505). | Libellé 11 px/500 `--encre-2`, titre 24 px/700 `--encre` (pas en rouge : la couleur va au **point** 8 px losange devant le titre), ligne de chiffres 13 px tabulaires en Satoshi, « 6 pistes » (pas « piste[s] »). Aucune boîte, dans aucun thème. |
| 26 | Bandeau « Annonce suspecte : 1581F5…» en aplat magenta | `agents.css` : `.annonce-suspect` (l. 126), `.lecture-suspect` (l. 327) | 🅁🄰 Aplat plein, le plus gros signal de l'écran. | Ligne texte 13 px/600 `--alerte` précédée d'un losange 8 px plein. Une seule couleur d'alerte, pas d'aplat. |
| 27 | Bouton « Lancer une tâche sur ce drone » | `button` de base | 🅁 | Seul bouton principal de la marge : aplat `--encre`, texte `--fond`, 36 px de haut, rayon 2 px. Les autres actions de la marge en texte souligné au survol. |
| 28 | Sous-onglets Pistes / Annonces / Spectre / Journal / Simulation | `command.css` : `.onglets button[aria-selected]` (l. 116 : soulignement bistre `--courbe`) ; instrument : aplat noir (l. 514) | 🅡 Soulignement bistre. | Même style que les onglets principaux (point 5), 13 px. « Simulation » à déplacer dans Réglages (ce n'est pas une vue de la menace). |
| 29 | Liste des pistes : barre magenta 5 px à gauche + fond magenta si sélectionnée | `command.css` : `.pistes li` (l. 222), `[data-statut="candidate"]` (tireté), `[aria-selected]` (l. 232) | 🄰🅁 Cartes empilées avec barre latérale épaisse. | Lignes séparées par un filet 1 px `--filet`. Nom 15 px/600 en `--encre`, état « confirmée » 12 px `--encre-2` aligné à droite **sur la ligne du nom**. Valeurs en grille 2 colonnes (libellé 72 px `--encre-2`, valeur tabulaire). Sélection : fond `--selection` (voir palette) + trait 2 px `--encre` à gauche, rien d'autre. Candidate : nom en `--encre-2`. |
| 30 | Spectre et cascade encadrés | `command.css` : `.spectre` (l. 288), `.cascade` (l. 303) | 🅁 | Aucune bordure : axe X seul en 1 px `--filet`, graduations 10 px tabulaires. |
| 31 | Journal : niveaux en boîtes, `alert` en aplat magenta | `command.css` : `.journal .niveau` (l. 331-347) | 🅁 | Niveau en texte 11 px/600 couleur : `--alerte` (alerte/détection), `--encre-2` (info), `--attention` supprimé → `--encre` + mot « attention ». Heure tabulaire en première colonne. |
| 32 | Annonces Remote ID : barres 5 et 8 px + fond magenta | `agents.css` : `.annonces li` (l. 259-270) | 🄰 | Comme les pistes (29). Suspect = mot « suspect » en `--alerte` en tête de ligne. |
| 33 | Bouton actif rouge plein | `command.css` : `.actif` (l. 393-394, `!important`) | 🅁 | Texte `--alerte` 600 + point. Retirer `!important`. |
| 34 | Sélection tiretée | `command.css` : `.selection` (l. 381) | 🅁 | Fond `--selection`, pas de tireté. |

### 1.4 Onglet Drones (registre)

| # | Composant | Fichier : sélecteur | Problème | Remplacer par |
|---|---|---|---|---|
| 35 | Bouton « Vider le registre » encadré rouge en haut à droite | `base.css` : `button.danger` (l. 72) | 🅁 Action destructrice mise en avant. | Lien texte `--encre-2` en bas du registre, « Vider le registre… » ; rouge seulement dans la confirmation. |
| 36 | Champ de recherche encadré épais | `base.css` : `input[type="text"]` (l. 237-239 : `--epais` encre, fond `--feuille`) | 🅁 | Champ sans cadre : filet bas 1 px `--filet`, 2 px `--encre` au focus, icône loupe 16 px, 40 px de haut. |
| 37 | « Trier par » : quatre boutons segmentés, actif en aplat noir | `.segments` | 🅁 | Texte « Trier par  Dernière vue ▾ » ou en-têtes de colonnes cliquables (flèche 8 px). Retirer la rangée. |
| 38 | Ligne sélectionnée encadrée (box-shadow haut/bas + 5 px à gauche) | `sheets.css` : `.registre tr[aria-selected] td` (l. 257-262), mobile l. 1008-1009 | 🅁🄰 Carte dans un tableau. | Fond `--selection` sur la ligne, trait 2 px `--encre` à gauche sur la première cellule. Pas de filet haut/bas supplémentaire. |
| 39 | Pastilles d'état `actif` / `perdu` en boîtes | `sheets.css` : `.pastille-etat` (l. 337-343) | 🅁 | Point 6 px + mot en 13 px : `actif` point `--encre` plein, `perdu` point creux `--encre-2`, `suspect` losange `--alerte`. |
| 40 | Bande de temps (barre 4 px) sous l'heure | `sheets.css` : `.bande-temps` (l. 290-310, `border-right 3px` vert) | Idée bonne, trait trop lourd. | Trait 2 px `--encre` (actif) / `--filet` (perdu), fin sans taquet vert. |
| 41 | En-tête de colonne sur fond papier + filet épais | `sheets.css` : `.registre th` (l. 234-238) | | En-têtes 11 px/500 `--encre-2`, filet 1 px `--filet`, pas de fond. |
| 42 | Fiche détaillée : filet vert 6 px à gauche du nom | `sheets.css` : `.fiche-entete` (l. 376-381) | 🄰 | Nom 24 px/700, état en ligne dessous avec point 6 px. Pas de barre. |
| 43 | « Voir sur la carte » aplat noir + « Lancer une tâche » encadré, côte à côte | `button.principal` (`base.css` l. 59) + `button` | 🅁 Deux rectangles de même taille. | « Lancer une tâche » = principal (aplat), « Voir sur la carte → » = lien texte. |
| 44 | Pavé « suspect » magenta dans la fiche | `sheets.css` : `.fiche-suspect` (l. 398), `.pastille-suspect` (l. 356) | 🅁 | Texte `--alerte` + losange. |
| 45 | Champ + bouton « Renommer » encadrés | `sheets.css` : `.renommer input` (l. 187-189) | 🅁 | Nom éditable en place (crayon 14 px au survol) ; sinon champ filet bas + bouton texte. |
| 46 | « Fiche du protocole » : filet épais en tête, étiquette « actuel » en boîte bleue | `sheets.css` : `.catalogue` (l. 438), `.statut-protocole` (l. 462-468) | 🅁 | Filet 1 px `--filet`, « actuel » en texte 12 px `--encre-2`. Repliée par défaut (`<details>`). |
| 47 | Valeurs en B612 Mono avec espaces étranges (« 10: 37: 05 », « 90: 03: b7 ») | `base.css` l. 89, 173 ; `sheets.css` l. 268, 497 (`font-family: var(--mono)`) | 🅡 B612 Mono dessine les deux-points et les virgules avec un large blanc à droite (aucun `letter-spacing` en cause) : « 10: 37: 05 » se lit mal et fait daté. | Heures et mesures en Satoshi `tabular-nums` ; MAC, n° de série, coordonnées en mono de code (voir §2.3), sans `letter-spacing`. |

### 1.5 Onglet Agents

| # | Composant | Fichier : sélecteur | Problème | Remplacer par |
|---|---|---|---|---|
| 48 | 7 boutons « Lancer une tâche » encadrés en colonne | `button` de base dans `.effectif-table` | 🅁 Colonne de rectangles identiques (capture `…-agents.png`). | Action au survol/focus de la ligne : lien texte « Tâche → » 13 px. Ou un seul bouton en haut « Lancer une tâche » avec la case agent présélectionnée. |
| 49 | Titres de groupe avec pictogramme encadré + filet épais | `agents.css` : `.groupe-titre` (l. 223) | 🅁 | Titre 13 px/600 `--encre-2`, compteur tabulaire à droite, filet 1 px. Pictogramme retiré (la catégorie suffit) ou symbole OTAN 12 px sans boîte. |
| 50 | « Tâche en cours » en mono coloré (`I/Q 5,745 GHz` magenta, `AMPL` bleu) | `agents.css` l. 315 | 🅡 | Texte 13 px, `--ami` si une tâche tourne, `--encre-2` sinon. Jamais en rouge (une tâche n'est pas une menace). |
| 51 | Jauge dB en petits rectangles | `.barres` (`command.css` l. 202, dégradé par paliers) | 🅁 | Nombre tabulaire seul « −26 dB », ou trait 2 px de 32 px de long. |
| 52 | « Ordres connus » sur deux colonnes de texte | tableau | Dense, peu utile en vue liste. | Une ligne « 6 ordres » `--encre-2`, détail dans la fiche agent. |

### 1.6 Onglet Tâches

| # | Composant | Fichier : sélecteur | Problème | Remplacer par |
|---|---|---|---|---|
| 53 | Ordres lancés : barre colorée 5 px à gauche (bleu, vert, rouge) | `sheets.css` : `.ordre` (l. 682-698) | 🄰 Cartes à barre latérale. | Lignes séparées par filet 1 px. Phase en texte avec point : `en cours` `--ami`, `terminé` `--encre-2`, `refusé` `--alerte`. |
| 54 | Jauges de progression encadrées | `sheets.css` : `.jauge` (l. 730-737) | 🅁 | Trait 2 px `--filet` avec remplissage `--ami`, sans bordure, pleine largeur de colonne. |
| 55 | Bouton « Annuler » encadré rouge | `button.danger` | 🅁 | Lien texte `--encre-2` « Annuler », rouge au survol. |
| 56 | Encadré d'aide « Aucun drone ni piste choisi… » à filet bleu 3 px | `sheets.css` : `.ordre-contexte` (l. 618) | 🄰 | Texte 13 px `--encre-2` sans filet, directement sous le sélecteur. |
| 57 | « Reprendre les valeurs proposées » encadré | `button` | 🅁 | Lien texte. |
| 58 | `select` et champs Bas / Haut / Durée encadrés | `base.css` input, select | 🅁 | Filet bas seulement, unités alignées à droite dans le champ, valeurs tabulaires. |
| 59 | Formulaire séparé par filets haut/bas + filet droit | `sheets.css` : `.ordre-champs` (l. 612-613), `.ordre-formulaire` (l. 578) | Correct mais redondant. | Garder seulement le filet vertical entre les deux colonnes. |
| 60 | Bandeau d'accès à filet rouge 6 px | `sheets.css` : `.bandeau-acces` (l. 72-75) | 🅁🄰 | Ligne texte en tête de page, point `--alerte`. |

### 1.7 Enregistrement d'un agent (`/`)

| # | Composant | Fichier : sélecteur | Problème | Remplacer par |
|---|---|---|---|---|
| 61 | Double filet sous le titre | `registration.css` : `.inscription-tete` (l. 15-16, `box-shadow` qui dessine un second filet) | 🅡 Double filet d'état-major. | Aucun filet : 32 px d'espace sous le texte d'introduction. |
| 62 | Pictogrammes dans des cadres épais 48×36 | `.choix-agent` + SVG | 🅁 Quatre boîtes noires. | Symbole OTAN 24×16 en trait 1,25 px, aligné sur la première ligne du titre. |
| 63 | Choix actif : barre bistre 5 px | `registration.css` : `.choix-agent[aria-pressed]` (l. 63-65) | 🄰🅡 | Fond `--selection` + chevron « → » à droite. |
| 64 | Titres d'étape soulignés bistre 3 px | `registration.css` : `.appairage-etape h3` (l. 101) ; même motif `dialogs.css` `.feuille-dialogue h2` (l. 19), `base.css` `fieldset.groupe` (l. 257) | 🅡 | Numéro d'étape « 1 » 13 px tabulaire `--encre-2` + titre 17 px/600. Aucun soulignement. |
| 65 | Commande pré-remplie : cadre + barre 6 px | `registration.css` : `.commande pre` (l. 134-136) | 🅁🄰 | Bloc fond `--selection`, pas de bordure, bouton « Copier » texte en haut à droite. |
| 66 | Avertissement à barre jaune 5 px | `registration.css` : `.avertissement` (l. 147-148) | 🄰 | Texte 13 px précédé de « Attention » 600. Pas de jaune : la palette n'a pas d'orange. |

### 1.8 Vue opérateur (`?agent=telephone`)

| # | Composant | Fichier : sélecteur | Problème | Remplacer par |
|---|---|---|---|---|
| 67 | Puces « GPS ±7 m », « Cap ±6° » encadrées vertes + bouton menu encadré | `operator.css` : `.puce` (l. 41-46), `.bandeau` (l. 20-21), `.bouton-reglages` | 🅁 Trois gros rectangles dans 56 px de haut. | Texte 13 px tabulaire : « GPS 7 m  Cap 6° », point d'état 6 px devant chacun (alerte si indisponible). Menu : icône 24 px sans cadre, cible 44 px. |
| 68 | Bandeau d'alerte magenta | `operator.css` : `.alerte` (l. 60) | 🅁 | Ligne en tête de panneau gonio, texte `--alerte` 15 px/700 + losange. |
| 69 | Compas gradué complet (graduations tous les 5°, chiffres 03/06/…/33, « sans radio ») | `operator.css` : `.gonio` (l. 98-99) + SVG ; `.gonio[data-cible="devant"] .consigne::before` (l. 218) | 🅡 Cadran d'instrument ancien, l'élément le plus « rétro » du téléphone. | Anneau 1 px, quatre taquets cardinaux seulement + N en 12 px/700, aiguille cible = trait 2 px `--alerte` avec losange 8 px à l'extrémité, cap du téléphone = triangle 8 px `--encre` en haut. Rien d'autre dans le cercle. |
| 70 | Consigne « À gauche, 47° » en magenta 34 px | `operator.css` : `.consigne` | Bonne hiérarchie, mauvaise couleur. | Garder la taille (c'est l'information n° 1), en `--encre` 700 ; seul « 47° » pourrait rester en `--alerte`. |
| 71 | S-mètre en 24 rectangles, rouge au-delà du 17e | `operator.css` : `.s-metre i` (l. 238-246) | 🅁 | Trait continu 4 px de haut, remplissage `--encre`, piste `--filet`, valeur « −62 dBm » tabulaire à droite. |
| 72 | Barre d'actions du bas : trois cases séparées par filets épais | `operator.css` : `.actions` (l. 261-262), `.action` (l. 268) | 🅁 | Filet 1 px au-dessus, trois boutons texte 15 px/600 sans séparateurs verticaux, l'action principale (Relèvement) en aplat `--encre`. |
| 73 | « Me suivre » pavé noir | `.suivre` dans `operator.css` | 🅁 | Bouton icône 40 px rond fond `--fond` 92 % (cible de recentrage), libellé en `aria-label`. |
| 74 | Symbole opérateur : carré bleu plein avec pictogramme Wi-Fi blanc | `map/agentsLayer.ts`, `.symbole-agent` | 🅁 | Même symbole ami que (13), rempli `--ami` uniquement pour « moi ». |

### 1.9 Dialogues

| # | Composant | Fichier : sélecteur | Problème | Remplacer par |
|---|---|---|---|---|
| 75 | Feuille de dialogue à cadre 2 px + titre souligné bistre 3 px | `dialogs.css` : `.feuille-dialogue` (l. 6-19) | 🅁🅡 | Fond `--fond`, filet 1 px `--filet`, ombre unique `0 8px 24px rgb(0 0 0 / .12)` en clair (aucune en sombre), rayon 2 px. Titre 17 px/600 sans filet. |
| 76 | Qualité de calibrage à barre 5 px | `dialogs.css` : `.qualite` (l. 92-104) | 🄰 | Mot + point de couleur. |

---

## 2. Système visuel « militaire et minimaliste »

### 2.1 Idée directrice

**Une carte de situation numérique, pas une carte papier.** La référence n'est ni l'IGN ni le cockpit, c'est la **planche de symbologie OTAN APP-6 dans sa version vectorielle** (cadres géométriques purs, une couleur par affiliation, aucun ornement) et la **signalétique d'Otl Aicher** pour la discipline : une grille, une famille, une graisse par rôle. Ce que j'en prends :
- APP-6 : la forme dit l'affiliation (rectangle ami, losange hostile, carré arrondi neutre, quadrilobe inconnu), la couleur la confirme ; le trait est fin et constant.
- Aicher : tout est aligné sur une grille, le blanc sépare, aucune boîte.

### 2.2 Palette (5 couleurs utiles + 2 neutres de service)

| Jeton | Rôle | Clair | Sombre | Contraste vérifié (WCAG) |
|---|---|---|---|---|
| `--fond` | page, marge, panneaux, carte de fond (base) | `#F3F3F1` | `#0D0E10` | — |
| `--encre` | texte, symboles neutres, bouton principal | `#141618` | `#E4E6E8` | 16,3:1 / 15,4:1 |
| `--encre-2` | libellés, texte secondaire, chiffres de grille | `#5B6066` | `#8C9298` | 5,7:1 / 6,1:1 |
| `--filet` | filets 1 px, pistes de jauge, grille UTM | `#C9CCCF` | `#34383D` | non textuel, 1,45:1 / 1,64:1 (décor, jamais seul porteur d'information) |
| `--ami` | agents amis, tâches en cours, focus, liens actifs | `#1D5FA6` | `#6FA6E6` | 5,8:1 / 7,6:1 |
| `--alerte` | **la seule couleur d'alerte** : menace, drone suspect, refus, liaison coupée, erreur | `#C42E1B` | `#FF5B47` | 5,0:1 / 6,3:1 ; texte blanc sur `#C42E1B` 5,6:1 |
| `--selection` | fond de ligne choisie, bloc de code | `#E6E7E5` | `#1A1C1F` | — |

Règles :
- **Pas de vert, pas de jaune, pas de magenta, pas de bistre.** « Actif », « terminé », « en ligne » sont neutres (`--encre`) : l'absence de problème n'a pas besoin de couleur. Retirer `--ok`, `--attention`, `--courbe`, `--foret`, `--hydro`, `--menace`, `--menace-fond`, `--halo` de `tokens.css` (renommer plutôt que garder des alias, pour que le worker voie chaque usage).
- Rouge = APP-6 hostile, bleu = APP-6 ami : la couleur a un sens militaire réel, pas décoratif.
- Fond légèrement gris, pas crème : le crème `#eef0e4` est la source principale du « papier ancien ».
- Opacités autorisées sur `--alerte` et `--ami` pour les surfaces de carte uniquement : 5 %, 10 %, 25 %.

### 2.3 Typographie

- **Satoshi** (Indian Type Foundry, Fontshare, licence ITF Free Font License, usage commercial libre). Pas sur Fontsource : télécharger les `woff2` depuis fontshare.com (Satoshi-Variable.woff2 + Satoshi-VariableItalic si besoin), les placer dans `public/fonts/`, `@font-face` avec `font-display: swap`, `font-weight: 300 900`. Remplacer les quatre `@import "@fontsource/b612…"` de `main.css` et retirer les deux paquets de `package.json`.
- **Chiffres** : `font-variant-numeric: tabular-nums` sur tout élément qui change en direct (heures, distances, CEP, dB, fréquences, coordonnées). **À vérifier en premier** : si la version téléchargée de Satoshi n'a pas la fonction `tnum`, garder les chiffres en mono (ligne suivante) pour les seules valeurs qui défilent.
- **Mono de code** (MAC, n° de série, coordonnées MGRS, commandes) : Geist Mono 400 (`@fontsource/geist-mono`), 0,92 em, sans `letter-spacing`. Usage limité : jamais pour un libellé ni une heure.
- Pas de majuscules espacées en micro-libellé (tic IA). Les codes déjà en majuscules (`I/Q`, `MGRS`) restent tels quels.

| Rôle | Taille / interligne | Graisse | Exemple |
|---|---|---|---|
| Lecture principale (menace, consigne opérateur) | 24/28 (téléphone 32/36) | 700 | « Wi-Fi 2,437 GHz », « À gauche, 47° » |
| Titre de vue | 20/24 | 600 | « Registre des drones » |
| Titre de ligne / nom | 15/20 | 600 | « Anafi a71e » |
| Corps | 15/22 | 400 | |
| Libellé, valeur secondaire | 13/18 | 500 (`--encre-2`) | « CEP50 », « Dernière vue » |
| Carte : étiquettes | 12/14 | 600 (nom) / 500 (détail 11 px) | |
| Micro (grille, échelle, attribution) | 10/12 | 500 | |

Échelle 10 · 12 · 13 · 15 · 20 · 24 · 32. Rien d'autre.

### 2.4 Grille et espacements

- Unité 4 px ; espacements 4 · 8 · 12 · 16 · 24 · 32 · 48.
- Commandement 1440 : en-tête 48 px ; carte bord à bord à gauche ; marge droite 360 px, padding 24 px. Vues tableau : colonne de contenu alignée à 24 px du bord, largeur max 1120 px, fiche à droite 360 px séparée par un filet vertical.
- Lignes de tableau 44 px min (cible tactile), padding vertical 12 px ; valeur et libellé alignés sur une colonne de libellés de 96 px.
- Téléphone 390 : marges 16 px, en-tête 48 px, carte 55 % de hauteur, panneau gonio 45 %, actions 56 px.

### 2.5 Filets, boutons, champs

- Filets : 1 px `--filet` partout. 2 px `--encre` réservé à **trois** usages : onglet actif (sous le mot), ligne choisie (à gauche), champ en focus (dessous). Rien en 3 px ou plus, nulle part.
- Rayon : 2 px sur boutons, champs, dialogues. 0 ailleurs.
- Bouton principal : aplat `--encre`, texte `--fond`, 36 px (44 px téléphone), padding 0 16 px, 14 px/600. **Un par vue.**
- Bouton secondaire : texte `--encre` 14 px/600, aucune bordure, fond `--selection` au survol.
- Destructif : texte `--encre-2`, rouge au survol, confirmation obligatoire.
- Segments : remplacés par texte + point (voir 1) ou menu déroulant.
- Champs : pas de cadre, filet bas 1 px, 2 px `--encre` au focus, fond transparent.

### 2.6 Carte

Fond : **monochrome froid, discret**, pour que seuls les symboles portent de la couleur.
- Style « Tactique » (`map/style.ts`, `map/palette.ts`) : terre `--fond`, routes et bâti en `#DADCDE` (sombre `#1E2024`), eau en `#D5DEE7` (sombre `#141B24`) — seule teinte du fond. **Supprimer** le vert forêt et les courbes bistre. Courbes de niveau : 0,5 px `--filet` à 50 %, courbes maîtresses 0,75 px, sans cote, ou masquées sous le zoom 14.
- Fonds photo/IGN : garder `raster-saturation: -1` (déjà le cas l. 38) et l'appliquer aussi au Plan IGN (l. 107 met `0` en clair) ; opacité 0,5 ; en sombre `raster-brightness-max: 0.35`.
- Ombrage de relief : retirer ou 4 % max.
- Grille UTM : 1 px `--filet` à 50 %, chiffres de bord 10 px (§1.2 n° 19).
- Toponymes de fond : 11 px `--encre-2` à 60 %, pas d'italique « Bois de l'Hôpital » façon IGN.

### 2.7 Symboles (APP-6 simplifiée, trait fin)

| Objet | Forme | Trait | Remplissage | Étiquette |
|---|---|---|---|---|
| Agent ami (téléphone, PC Wi-Fi, SDR) | rectangle 18×12 | 1,25 px `--ami` | aucun ; « moi » plein `--ami` | glyphe central T / W / S 9 px/700 ; nom 12 px/600 à droite |
| Agent simulé | même, trait tireté 2/2 | | | |
| Agent hors liaison | même, opacité 40 % | | | « perdu » 11 px |
| Drone hostile mesuré | losange 14 px | 1,5 px `--alerte` | plein `--alerte` | nom 12 px/600 `--alerte`, « ±180 m » 11 px `--encre-2` |
| Drone position non résolue | losange vide | 1,5 px `--alerte` | aucun | « zone ±250 m » |
| Drone annoncé (Remote ID) | losange vide, trait tireté | 1,25 px | aucun | |
| Annonce suspecte | trait annoncé→mesuré | 1,5 px plein `--alerte` | | « suspect » 11 px/700 |
| Relèvement | trait axial | 1 px `--ami` 70 % | cône `--ami` 6 % | |
| CEP50 / CEP90 | contours | 1,25 plein / 1 tireté `--alerte` | 5 % / aucun | |

Halo des étiquettes : `text-shadow: 0 0 2px var(--fond), 0 0 2px var(--fond)` (ou `text-halo` MapLibre 1,5 px) au lieu de pastilles de fond. Garder l'algorithme de placement sans chevauchement de `labelPlacement.ts` : il est bon.

### 2.8 Ce qui distingue cette direction

- **D'un tableau de bord SaaS générique** : pas de cartes à ombre, pas de KPI en gros chiffres, pas de pastilles colorées arrondies, pas de dégradé ; la couleur suit une norme militaire réelle (APP-6 ami/hostile) au lieu d'une palette de statut vert/jaune/rouge ; la carte occupe l'écran au lieu d'être un widget parmi d'autres ; chiffres tabulaires partout comme sur un écran de C2.
- **D'un pastiche militaire de jeu vidéo** : pas de vert olive, pas de pochoir, pas de HUD vert phosphore, pas de coins coupés, pas de lignes de scan ni de bruit, pas de majuscules espacées « TACTICAL OPS », pas de lueur. Le militaire vient de la **retenue et de la norme** (symboles exacts, grille, coordonnées MGRS lisibles), pas de l'habillage.

---

## 3. Les dix changements qui auront le plus d'effet (dans l'ordre)

1. **Jetons** : remplacer `tokens.css` par la palette §2.2 (clair + sombre), supprimer magenta, bistre, vert, jaune, crème. Un seul thème sombre via `prefers-color-scheme` + bascule. Effet immédiat sur 100 % des écrans.
2. **Satoshi** à la place de B612 / B612 Mono, `tabular-nums` sur les valeurs, Geist Mono pour les seuls codes (§2.3). Le blanc après les deux-points (« 10: 37: 05 ») vient du dessin de B612 Mono : il disparaît avec le changement de police.
3. **Bouton de base sans bordure** : `base.css` `button` → bouton texte ; seul `button.principal` garde un aplat. Ça supprime d'un coup ~60 % des rectangles (en-tête, outils de carte, colonne « Lancer une tâche », Renommer, Annuler…).
4. **En-tête en une ligne de 48 px** : titre, onglets texte, liaison, « Réglages ». Les quatre groupes segmentés partent dans le panneau Réglages ; « Instrument » devient une option de contraste.
5. **Carte bord à bord** : retirer `.cadre-carte` (double filet), la barre de 9 boutons, l'encadré d'échelle, la déclinaison, les pastilles de grille.
6. **Zone de menace sobre** : CEP50 + CEP90 en traits fins, plus de hachures ni d'anneaux concentriques, plus d'aplat rose sur l'écran.
7. **Symboles APP-6 fins** + étiquettes texte nu avec halo (plus de boîtes `SCAN`/`AMPL`/`I/Q`, plus de « ? » dans les losanges, plus de pavé « Suspect »).
8. **Supprimer toutes les barres latérales ≥ 3 px** (pistes, annonces, ordres, fiche, avertissement, commande, qualité, contexte, bandeau) : remplacer par filet 1 px entre lignes + état en mot coloré. Chercher `border-left:` et `inset 5px` dans `src/client/styles`.
9. **Fond de carte monochrome** (§2.6) : plus de forêt verte ni de courbes bistre, IGN désaturé.
10. **Téléphone** : compas réduit à l'anneau + 4 taquets + aiguille, puces GPS/Cap en texte, S-mètre en trait continu, barre d'actions sans cases.

---

## 4. Ce qu'il faut garder

- **La structure de l'information** : carte + marge « menace » + quatre onglets, registre avec fiche à droite, ordre en formulaire court à gauche et suivi à droite. Elle est juste ; seul l'habillage change.
- **La hiérarchie de la marge** : la menace principale en tête, une phrase de chiffres, une action. Bonne application de la loi de Von Restorff, à garder avec un rouge unique.
- **La consigne opérateur « À gauche, 47° » en très grand** : l'information n° 1 du téléphone, bien priorisée.
- **Les conventions de sens** : tireté = simulé ou incertain, plein = mesuré ; losange vide = position non résolue ; annoncé contre mesuré relié par un trait. Ce sont de bonnes idées cartographiques, à redessiner en trait fin.
- **Le placement d'étiquettes sans chevauchement** (`map/labelPlacement.ts`, `labelDeclutter.ts`) et le principe « un seul drone en vue porte sa zone ».
- **La bande de temps par drone** dans le registre (affinée à 2 px).
- **La grille UTM et les coordonnées MGRS** en coin de carte (utiles sur le terrain), en plus discret.
- **Les cibles de 44 px**, le focus visible, les deux thèmes, la mise en page téléphone en deux moitiés carte/gonio.
- **Les libellés en français clair** (« Lancer une tâche sur ce drone », « ne sait pas faire cet ordre ») ; corriger seulement « piste[s] » → accord réel.

---

## 5. Vérification attendue après refonte

- Recapturer les 4 onglets en 1440 et 390, clair et sombre ; compter les éléments encadrés visibles : objectif ≤ 3 par écran (bouton principal, champ en focus, dialogue).
- `grep -nE "border-left: *[3-9]px|inset [3-9]px|border-width: *[2-9]px|--menace|--courbe|B612" src/client` doit ne rien renvoyer.
- Contrastes de §2.2 recalculés si une valeur change ; `--alerte` sur `--fond` ≥ 4,5:1 dans les deux thèmes.
