# Radar à drone HackRF : simulation, formes d'onde, analyse I/Q

Projet secondaire du hackathon. Étude complète : `docs/07-radar-hackrf/index.html`.

Le HackRF One émet une porteuse (ou un chirp). Un autre récepteur enregistre : RSA306B de préférence, RTL-SDR à 869,85 MHz en repli. Le HackRF ne peut pas recevoir pendant qu'il émet (semi-duplex) : il faut toujours deux appareils. Le POC fait trois choses :

1. **Simuler** la scène (trajet direct, sol, drone avec hélices, horloges libres, convertisseur 8 ou 14 bits) et sortir les chiffres de l'étude.
2. **Générer** les fichiers `cs8` à émettre avec `hackrf_transfer -t`.
3. **Analyser** les enregistrements réels (`.siq` du RSA306B, `.cu8` du RTL-SDR, `.cs8` d'un HackRF) : Doppler CW avec score drone, barrière, distance-Doppler par chirp, radar passif à une voie.

## Lancer en une commande

```bash
cd prototypes/radar-hackrf
uv venv --python 3.12 && uv pip install -e ".[test]"
uv run radar simuler
```

Sans réseau, le `.venv` déjà présent suffit : ajouter `--no-sync` (`uv run --no-sync radar simuler`, `uv run --no-sync pytest -q`). `--offline` ne suffit pas tant qu'il n'y a pas de `uv.lock`.

Ce qu'on doit voir (≈ 25 s) : le JSON des résultats, et dans `sorties/` :

| Fichier | Ce qu'il montre |
|---|---|
| `bilan_portee.png` | portée en fonction de l'écart entre antennes : la dynamique limite, pas le bruit |
| `cw_spectrogrammes.png` | Doppler CW : scène vide, marcheur, drone stationnaire, drone en approche |
| `effondrement.png` | contraste de la cible selon le rapport écho/direct, 8 bits, 14 bits, horloge commune, horloges libres |
| `distance_doppler.png` | chirp 8 MHz, cible à 120 m d'excès de trajet, décalage d'horloge et dérive corrigés |
| `annulation_eca.png` | annulation du trajet direct avec une voie de référence (≈ 52 dB) |
| `resultats.json` | tous les chiffres repris dans la feuille 07 |

Chiffres clés obtenus : scène vide score 0,09 ; marcheur 0,62 ; drone stationnaire 0,76 ; drone en approche 0,69. Détection perdue vers −85 dB d'écho sous le trajet direct en 8 bits, vers −95 à −100 dB en 14 bits. Sans horloge commune, le traitement cohérent ne détecte rien : le POC utilise donc la détection d'enveloppe par défaut.

## Essayer l'analyse sans matériel

```bash
uv run radar exemple --sortie exemples
uv run radar analyser exemples/fond.cs8 --fs 2e6 --mode cw --enregistrer-fond exemples/fond.npy --sortie exemples
uv run radar analyser exemples/vide.cs8 --fs 2e6 --mode cw --fond exemples/fond.npy --sortie exemples
uv run radar analyser exemples/drone_approche.cs8 --fs 2e6 --mode cw --fond exemples/fond.npy --sortie exemples
uv run radar analyser exemples/drone_stationnaire.cu8 --fs 2e6 --mode cw --fond exemples/fond.npy --sortie exemples
```

Attendu : score ≈ 0,25 sur la scène vide, 1,0 sur les deux drones, et un spectrogramme `*_doppler.png` par fichier. Toujours enregistrer un fond (scène vide) avant les mesures : sans fond, le seuil adaptatif déclenche sur le fouillis qui bouge et une scène vide peut dépasser 0,5.

## Tests

```bash
uv run pytest -q
```

23 tests, ≈ 6 s : détection d'un drone simulé (approche, stationnaire avec hélices), raie Doppler à la bonne fréquence, aucune alarme sur scène vide, perte de la cible à −110 dB en 8 bits, détection après aller-retour dans un fichier `cs8`, lecture `cs8` / `cu8` / `cs16` / `cf32` / `siq`, barrière (alarme pendant un passage, silence sinon), chirp (cible dans la bonne case de distance, décalage de fréquence retrouvé modulo la cadence de répétition), bilan de liaison, et vérification que toutes les commandes d'émission du plan sont sans ampli (`-a 0`).

## Plan de mesures : commandes exactes

`uv run radar commandes` affiche toute la liste. Avant tout : `mkdir -p formes mesures`, `hackrf_info` doit voir le HackRF.

Règles d'émission :
- toujours `-a 0` (ampli coupé). Avec l'ampli et une antenne de 12 dBi, la PIRE dépasse 300 mW, dix fois la limite.
- gain `-x 0` par défaut. Monter par pas de 10 seulement après le test 1, en mesurant la porteuse avec le RSA306B. Viser au plus 25 mW PIRE à 2,48 GHz et 5 mW PAR à 869,85 MHz.
- arrêter l'émission (Ctrl+C) entre deux essais.

Le récepteur est réglé 250 kHz sous l'émetteur pour que la porteuse ne tombe pas sur la raie continue du récepteur. Les commandes `uv run radar rsa` demandent l'API Tektronix RSA (Windows, ou Linux x86_64) : elles ne marchent pas sous macOS. Sur le PC Windows, installer l'API RSA puis ce dépôt, `RSA_API.dll` doit être dans le `PATH`.

### Test 0 : formes d'onde

```bash
uv run radar forme cw --fs 2e6 --duree 1 --sortie formes/cw_2M.cs8
uv run radar forme chirp --fs 14000000 --bande 10000000 --periode 1400 --repetitions 100 --sortie formes/chirp_14M.cs8
uv run radar forme prn --fs 14000000 --periode 1400 --repetitions 100 --sortie formes/prn_14M.cs8
```

### Test 1 : couplage direct (antennes à 1, 2, 5, 10, 20 m, avec et sans obstacle)

```bash
hackrf_transfer -t formes/cw_2M.cs8 -f 2480000000 -s 2000000 -x 0 -a 0 -R
uv run radar rsa --centre 2479750000 --bande 1000000 --duree-ms 10000 --sortie mesures/t1_rsa_5m
uv run radar analyser mesures/t1_rsa_5m.siq --mode couplage

hackrf_transfer -t formes/cw_2M.cs8 -f 869850000 -s 2000000 -x 0 -a 0 -R
uv run radar rsa --centre 869600000 --bande 1000000 --duree-ms 10000 --sortie mesures/t1_rsa_869_5m
rtl_sdr -f 869600000 -s 2048000 -g 20.0 -n 20480000 mesures/t1_rtl_869_5m.cu8
uv run radar analyser mesures/t1_rsa_869_5m.siq --mode couplage
uv run radar analyser mesures/t1_rtl_869_5m.cu8 --mode couplage --fs 2048000
```

À lire dans le rapport : `porteuse_dbfs`, `porteuse_sur_plancher_db_hz` (dynamique disponible), `ecretage_pourcent` (doit valoir 0). Renommer les fichiers selon l'écart (`_1m`, `_2m`...). Le même jour, la comparaison RSA306B contre RTL-SDR à 869,85 MHz donne le gain réel du 14 bits.

### Test 2 : Doppler CW sur cible facile

```bash
hackrf_transfer -t formes/cw_2M.cs8 -f 2480000000 -s 2000000 -x 10 -a 0 -R
uv run radar rsa --centre 2479750000 --bande 1000000 --duree-ms 30000 --sortie mesures/t2_vide
uv run radar analyser mesures/t2_vide.siq --mode cw --enregistrer-fond mesures/fond_rsa.npy
uv run radar rsa --centre 2479750000 --bande 1000000 --duree-ms 20000 --sortie mesures/t2_plaque
uv run radar analyser mesures/t2_plaque.siq --mode cw --fond mesures/fond_rsa.npy
```

Refaire la deuxième paire pour le ventilateur et le marcheur. Attendu : raie à 24 Hz par m/s, score supérieur à 0,5 avec cible.

### Test 3 : hélices d'un drone posé à 2, 5, 10 m

```bash
hackrf_transfer -t formes/cw_2M.cs8 -f 2480000000 -s 2000000 -x 10 -a 0 -R
uv run radar rsa --centre 2479750000 --bande 1000000 --duree-ms 20000 --sortie mesures/t3_helices_5m
uv run radar analyser mesures/t3_helices_5m.siq --mode cw --fond mesures/fond_rsa.npy
```

Drone piloté en ELRS ou Crossfire, pas un DJI qui émet à 2,4 GHz. Regarder `frames_with_blades` et `max_doppler_hz` (au-delà de 300 Hz attendu).

### Test 4 : drone en stationnaire puis en approche

```bash
hackrf_transfer -t formes/cw_2M.cs8 -f 2480000000 -s 2000000 -x 10 -a 0 -R
uv run radar rsa --centre 2479750000 --bande 1000000 --duree-ms 60000 --sortie mesures/t4_approche
uv run radar analyser mesures/t4_approche.siq --mode cw --fond mesures/fond_rsa.npy
```

### Test 5 : barrière (émetteur face au récepteur, 20 à 50 m)

```bash
hackrf_transfer -t formes/cw_2M.cs8 -f 2480000000 -s 2000000 -x 0 -a 0 -R
uv run radar rsa --centre 2479750000 --bande 1000000 --duree-ms 60000 --sortie mesures/t5_barriere
uv run radar analyser mesures/t5_barriere.siq --mode barriere

hackrf_transfer -t formes/cw_2M.cs8 -f 869850000 -s 2000000 -x 0 -a 0 -R
rtl_sdr -f 869600000 -s 2048000 -g 20.0 -n 122880000 mesures/t5_barriere_rtl.cu8
uv run radar analyser mesures/t5_barriere_rtl.cu8 --mode barriere --fs 2048000
```

Noter l'heure de chaque passage. Le rapport liste `alarmes_s` (début, fin, en secondes depuis le début du fichier) ; `*_barriere.png` montre le niveau et la fluctuation.

### Test 6 : chirp pour la distance

```bash
hackrf_transfer -t formes/chirp_14M.cs8 -f 2470000000 -s 14000000 -x 10 -a 0 -R
uv run radar rsa --centre 2470000000 --bande 10000000 --duree-ms 5000 --sortie mesures/t6_chirp
uv run radar analyser mesures/t6_chirp.siq --mode periodique --forme formes/chirp_14M.cs8 --periode 1400
```

Si le RSA306B n'échantillonne pas à 14 Méch/s pour 10 MHz de bande, l'analyse rééchantillonne d'après l'en-tête `.siq` (forcer avec `--fs-tx 14000000`). `cibles` donne les cases les plus fortes (excès de trajet, Doppler). Les 3 premières cases (≈ 60 m d'excès de trajet) sont masquées : le bruit de phase y étale les lobes du trajet direct sur tout le Doppler (`--cases-aveugles` pour changer). Le décalage de fréquence n'est connu qu'à la cadence de répétition près (10 kHz ici) : sans effet sur la distance relative, alignée sur le trajet direct.

### Test 7 : radar passif TNT, un seul RTL-SDR, sans émission

```bash
rtl_sdr -f 506000000 -s 2400000 -g 30 -n 72000000 mesures/t7_tnt.cu8
uv run radar analyser mesures/t7_tnt.cu8 --mode passif --fs 2400000
```

Remplacer 506 MHz par un multiplex TNT reçu sur place. Une seule voie : l'émetteur et l'écho arrivent sur la même antenne, résolution 125 m. Sert à juger la piste, pas à détecter un drone.

### Horloge commune (optionnel, tests 4 et 6)

Câble SMA de la sortie CLKOUT du HackRF vers l'entrée de référence 10 MHz du RSA306B, puis `uv run radar rsa ... --ref-externe`. Activer la sortie avec `hackrf_clock -o 1` (carré 10 MHz 3,3 V, doc HackRF « External Clock Interface »). Si le RSA se verrouille, essayer `--traitement coherent` dans `analyser --mode cw` : il rend le signe du Doppler (approche ou éloignement).

## Formats lus

`cs8` (HackRF), `cu8` (RTL-SDR), `cs16`, `cf32`, `siq` (RSA306B, en-tête `RSASIQHT` lu pour la fréquence d'échantillonnage et la fréquence centrale). Le format se déduit de l'extension, sinon `--format`. `--max-echantillons` pour n'analyser que le début d'un gros fichier.

## Organisation du code

| Module | Rôle |
|---|---|
| `link_budget.py` | équation du radar, portée thermique, portée limitée par la dynamique |
| `scenario.py` | simulation : trajet direct, fouillis, drone et hélices, horloges, quantification |
| `waveforms.py` | CW, chirp, bruit périodique |
| `processing.py` | descente en bande de base, enveloppe, suppression du fixe, spectrogramme, CFAR, score drone, barrière, chirp, ECA, radar passif |
| `study.py` | scénarios de référence, fond, balayages |
| `figures.py` | figures et `resultats.json` |
| `iq_io.py` | lecture et écriture I/Q |
| `rsa_capture.py` | enregistrement `.siq` via l'API Tektronix |
| `plan.py` | commandes du plan de mesures |
| `cli.py` | commande `radar` |

## Ce qui reste à faire

- Valider sur le terrain : rien n'a été mesuré avec du vrai matériel. Les seuils (`--seuil-helices 300`, score 0,5) sont réglés sur la simulation.
- Le score sépare mal un marcheur d'un drone en approche (0,62 contre 0,69 en simulation) : régler sur les mesures du test 3, ou ajouter un critère de largeur du spectre.
- Rejeter les salves radio du drone lui-même (énergie large bande dans le canal) : non fait.
- `rsa_capture.py` n'a jamais tourné sur un vrai RSA306B (pas de matériel cette nuit, API absente sous macOS). Vérifier en premier le matin.
- Affichage en direct : l'analyse se fait fichier par fichier. Pour la démo, boucler enregistrement de 2 s puis analyse.
- Radar passif à deux voies cohérentes : demanderait un KrakenSDR.
