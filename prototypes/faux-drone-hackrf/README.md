# Faux drone au HackRF One

Génère des fichiers I/Q `cs8` à rejouer avec `hackrf_transfer -t` pour tester la chaîne de détection et la localisation sans dépendre d'une vraie radiocommande :

- **`--mode saut`** (défaut) : rafales LoRa à saut de fréquence façon ELRS EU868. 13 canaux de 863,275 à 869,575 MHz, paquets à 100 Hz, 8,77 ms à l'antenne, saut tous les 4 paquets, LoRa 500 kHz SF7. Tout est paramétrable (nombre de canaux, période, durée, largeur, `--modulation fsk`, `--rapport-cyclique`).
- **`--mode balise`** : porteuse fixe, par défaut à 869,9 MHz. C'est l'outil de calibration de la localisation par amplitude : signal constant, puissance connue, donc on mesure la loi de décroissance et les écarts entre nœuds sans l'aléa des sauts.

Le générateur réutilise le modèle d'émetteur du nœud (`../noeud-rtlsdr/noeud/synthetique.py`) : ce que le HackRF émet est exactement ce que le mode synthétique simule.

## En une commande

```bash
cd prototypes/faux-drone-hackrf
../noeud-rtlsdr/.venv/bin/python generer_iq.py                     # faux-elrs.cs8, 2 s, 10 MS/s, 40 Mo
../noeud-rtlsdr/.venv/bin/python verifier_avec_noeud.py faux-elrs.cs8 --attendu elrs
```

`uv run` marche aussi (le `pyproject.toml` pointe vers `../noeud-rtlsdr`), mais l'accès à PyPI a coupé cette nuit ; le venv du nœud suffit.

Ce que `verifier_avec_noeud.py` affiche (sortie réelle de cette nuit, après 30 dB de perte et du bruit de réception simulés) :

```
elrs     saut-large     866.428 MHz  bw   6865 kHz  snr  24.9 dB  canaux 13  rafale 9.01 ms  période 10.04 ms
bilan : {'elrs': 4}
```

Balise relue par le nœud : `unknown porteuse 869.858 MHz bw 24 kHz snr 30.3 dB`. Variante 1 % de rapport cyclique sur 865 à 868 MHz : reconnue `elrs` (5 canaux) avec `--fenetre 10`.

## Émettre demain

`hackrf_transfer` n'est pas installé sur cette machine :

```bash
brew install hackrf          # macOS ; sur Debian / Raspberry Pi : sudo apt install hackrf
hackrf_info                  # le HackRF est vu ?
```

Saut de fréquence, **gain le plus bas, ampli coupé** :

```bash
../noeud-rtlsdr/.venv/bin/python generer_iq.py --sortie faux-elrs.cs8
hackrf_transfer -t faux-elrs.cs8 -f 866425000 -s 10000000 -x 0 -a 0 -R
```

Balise de calibration :

```bash
../noeud-rtlsdr/.venv/bin/python generer_iq.py --mode balise --sortie balise.cs8 --duree 1
hackrf_transfer -t balise.cs8 -f 869750000 -s 10000000 -x 0 -a 0 -R
```

- `-f` : fréquence centrale (le script l'affiche). La balise est décalée de 150 kHz du centre pour ne pas tomber sur la fuite d'oscillateur local du HackRF.
- `-s 10000000` : 10 MS/s. La doc HackRF déconseille moins de 8 MS/s. À 10 MS/s, les 13 canaux tiennent dans la bande (±3,4 MHz).
- `-x 0` : gain VGA d'émission minimal (0 à 47 dB). Ne monter que par pas de 5 dB si le nœud ne voit rien.
- `-a 0` : ampli RF coupé. Ne jamais mettre `-a 1` ici.
- `-R` : rejoue le fichier en boucle. La séquence de sauts se répète donc toutes les `--duree` secondes (2 s par défaut), ce qui ne gêne pas la détection.

Contrôle : lancer un nœud RTL-SDR à 2 m (`python -m noeud.cli --source rtlsdr ...`) et vérifier qu'il sort `elrs` ; puis s'éloigner et regarder l'amplitude baisser.

## Cadre légal en France : à lire avant d'émettre

> **Ce que dit le texte.** La bande 863 à 870 MHz est ouverte aux « appareils à courte portée non spécifiques » (CEPT ERC/REC 70-03, annexe 1, reprise en France par l'ARCEP). Ce n'est pas une bande libre : chaque sous-bande a une puissance et un rapport cyclique maximum.
>
> | Sous-bande | Fréquences | Puissance max (PAR) | Accès au spectre |
> |---|---|---|---|
> | h1.0 (saut de fréquence) | 863 à 870 MHz | 25 mW | ≤ 0,1 %, canaux ≤ 100 kHz, au moins 47 canaux |
> | h1.3 | 863 à 865 MHz | 25 mW | ≤ 0,1 % ou LBT+AFA |
> | h1.4 | 865 à 868 MHz | 25 mW | ≤ 1 % ou LBT+AFA |
> | h1.5 | 868,0 à 868,6 MHz | 25 mW | ≤ 1 % ou LBT+AFA |
> | h1.6 | 868,7 à 869,2 MHz | 25 mW | ≤ 0,1 % ou LBT+AFA |
> | h1.7 | 869,4 à 869,65 MHz | 500 mW | ≤ 10 % ou LBT+AFA |
> | h1.8 | 869,7 à 870 MHz | 5 mW | aucune limite |
>
> **Ce que ça veut dire pour nous.**
> - Le fichier `saut` par défaut occupe le temps à 88 % sur 13 canaux de 500 kHz : il ne rentre dans **aucune** de ces cases (h1.0 exige des canaux de 100 kHz au plus et au moins 47 canaux). Une vraie ELRS EU868 non plus, d'ailleurs. Rayonné en l'air, il n'est pas conforme, même à très faible puissance.
> - **Conforme : la balise.** Porteuse à 869,9 MHz, entre 869,7 et 870 MHz, ≤ 5 mW sans limite de temps. Le HackRF à `-x 0 -a 0` émet très en dessous (sa doc annonce 5 à 15 dBm au maximum, soit 3 à 30 mW, gain à fond et ampli compris). C'est elle qu'on utilise pour calibrer la localisation en rayonné.
> - **Conforme si on se limite à 865 à 868 MHz avec 1 %** : `--premier-canal 865.3e6 --dernier-canal 867.7e6 --canaux 5 --rapport-cyclique 0.01` (le script mesure 1,1 % d'occupation sur un fichier de 2 s à cause des effets de bord : utiliser `--rapport-cyclique 0.008 --duree 10`, mesuré à moins de 1 %). Le nœud le reconnaît en `elrs` avec une fenêtre de signature de 10 s (`--fenetre-signature 10`).
> - **Le signal ELRS complet (88 %) : seulement en conduit.** HackRF → câble SMA → atténuateurs (au moins 40 dB au total) → entrée du RTL-SDR. Aucune émission dans l'air, c'est le test de chaîne le plus propre.
> - « Avoir le droit de faire des mesures » sur la zone ne donne pas le droit d'émettre. Pour rayonner le signal complet, il faut une autorisation de l'ANFR (non vérifié cette nuit : à demander aux organisateurs).
> - Les radiocommandes ELRS / Crossfire apportées sur place sont la responsabilité de leurs propriétaires. Les laisser en puissance minimale (10 à 25 mW).

## Ce qui reste à faire

- Mesurer la puissance réelle du HackRF à `-x 0` à 868 MHz (avec le RSA306B) pour connaître la PAR et étalonner `calDbm` des nœuds.
- Courbe amplitude-distance avec la balise : 5 positions de 10 à 200 m, 30 s par position, tous les nœuds au même gain.
- Option `--sequence` pour rejouer une vraie séquence de sauts relevée sur la radiocommande (journal `--journal-rafales` du nœud).

## Sources vérifiées cette nuit

- CEPT ERC/REC 70-03, annexe 1 (sous-bandes h1.x, puissances, rapports cycliques) : https://docdb.cept.org/document/845 (PDF : https://docdb.cept.org/download/5013)
- ELRS EU868, canaux : https://raw.githubusercontent.com/ExpressLRS/ExpressLRS/master/src/lib/FHSS/FHSS.cpp
- ELRS, cadences et temps à l'antenne : https://raw.githubusercontent.com/ExpressLRS/ExpressLRS/master/src/src/common.cpp
- HackRF One, puissance d'émission : https://hackrf.readthedocs.io/en/latest/hackrf_one.html
- HackRF, débit minimal : https://hackrf.readthedocs.io/en/latest/sampling_rate.html
- Options de `hackrf_transfer` (`-x`, `-a`, `-R`, `-s`) : https://raw.githubusercontent.com/greatscottgadgets/hackrf/master/host/hackrf-tools/src/hackrf_transfer.c
