# Démo en 5 minutes

Deux temps : d'abord un seul téléphone et le simulateur, ensuite de vrais nœuds.

## Avant de commencer (5 minutes avant)

- Ordinateur branché sur un grand écran, téléphone chargé.
- `bun install` déjà fait dans `Recherche/Pocs/app-tactique`.
- Choisir le chemin HTTPS pour le téléphone (voir README) :
  - Android en USB : `bun run usb`.
  - Même Wi-Fi : `bun run lan` (accepter le certificat une fois sur le téléphone).
  - Réseau quelconque : `bun run tunnel` (il faut `cloudflared`).
- Pour une démo sans téléphone, sur l'ordinateur seul : `bun run demo`, puis ouvrir `http://localhost:8780/?vue=operateur&capteurs=simules` dans une fenêtre étroite.
- Ouvrir `http://localhost:8780/?vue=commandement` sur le grand écran.
- Ouvrir une fois la zone de démo sur le téléphone avec du réseau, pour mettre les tuiles en cache.

## Partie 1 : un téléphone et le simulateur (3 minutes)

1. **Le grand écran** (30 s). La vue commandement montre la feuille de situation : courbes de niveau, quadrillage UTM, flèche du nord avec la déclinaison. Quatre ou cinq agents simulés (cadres en tirets) avec leur cône de visée. Le drone de la « traversée » apparaît en magenta.
2. **La règle du point** (30 s). Tant que la zone est large, pas de point : losange avec « ? », zone hachurée, « zone ±250 m ». Quand trois nœuds confirment et que l'erreur descend sous 60 m, le losange devient plein. Montrer les cinq rendus : Chaleur, Ellipse, Point, Faisceaux, Combiné.
3. **Le téléphone rejoint** (30 s). Bouton **QR** sur le grand écran, scanner avec le téléphone. La vue opérateur s'ouvre. Toucher **Activer les capteurs**, autoriser la position et l'orientation. Le téléphone apparaît sur le grand écran avec son cône, qui tourne quand on tourne.
4. **SDR virtuel** (30 s). Toucher **SDR virtuel**. Le serveur colle un récepteur simulé à antenne directive au téléphone. Si le téléphone est loin de la zone simulée, la simulation vient autour de lui. Le cadran affiche le niveau en dB, le S-mètre bouge.
5. **Se faire guider** (30 s). La consigne dit « À droite, 40° » puis « Droit devant ». L'arc magenta du cadran donne la direction et sa largeur d'incertitude. Une nouvelle menace déclenche la bannière, le son et la vibration.
6. **Relèvement** (30 s). Toucher **Relèvement**, puis **Démarrer le balayage**, tourner sur soi en 20 s. Le diagramme polaire montre le lobe. **Envoyer le relèvement** : sur le grand écran, un nouveau faisceau part du téléphone et la zone se resserre.

## Partie 2 : le pilotage et de vrais nœuds (2 minutes)

1. **Simulation** (45 s). Onglet **Simulation** du grand écran. Charger « Nœud qui tombe » : un agent passe PERDU, la zone grossit. **Vérité terrain** : le vrai drone apparaît, avec l'erreur en mètres. Poser un drone avec **+ Drone**, lui tracer une **Trajectoire**.
2. **Un vrai nœud RTL-SDR** (45 s). Sur un ordinateur avec la clé :

   ```bash
   cd Recherche/Pocs/noeud-rtlsdr
   .venv/bin/python -m noeud.cli --serveur ws://<ip-du-serveur>:8780/ws --nom Alpha --apparie <identifiant du téléphone>
   ```

   L'identifiant du téléphone est sous son nom dans l'onglet **Nœuds**, et dans les réglages du téléphone. Le nœud apparaît avec son cadre plein, fusionné avec le téléphone auquel il est apparié (mode `SDR AMPL`). L'onglet **Spectre** montre son spectre et sa cascade. L'écart d'horloge de chaque nœud est dans la dernière colonne.
3. **Les trois versions** (30 s). Dans l'en-tête : **État-major** (papier, jour), **Nuit** (sombre, carte pleine page), **Instrument** (noir et blanc, plein soleil ; côté téléphone, grand cadran sans carte).

## Si ça coince

- **Pas de cap ou cap faux** : toucher la puce **Cap**, faire le huit, vérifier l'axe (« Haut du téléphone » ou « Dos du téléphone »). Loin du métal et des aimants de coque.
- **iPhone sans boussole** : il faut toucher **Activer les capteurs** pour que Safari pose la question. En HTTP simple, Safari refuse sans prévenir.
- **Fond de carte vide** : bandeau « Fond de carte incomplet ». Passer au fond **Plan IGN** dans les réglages, ou continuer : les nœuds et pistes restent affichés.
- **« sans radio » au centre du cadran** : aucun récepteur lié au téléphone. Toucher **SDR virtuel**, ou apparier un nœud RTL-SDR.
- **Le téléphone ne se reconnecte pas** : la liaison se rétablit seule (pastille « Liaison »). Recharger la page garde l'identifiant du nœud.
- **Rejouer plutôt que simuler** : `bun run replay`, ou onglet Simulation, **Rejouer** un fichier de `sessions/`.
