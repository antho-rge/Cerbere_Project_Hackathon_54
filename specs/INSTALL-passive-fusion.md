# INSTALL — chaîne passive + fusion : à faire maintenant, avant de dormir

> Machine vérifiée le 12/12 : Arch Linux x86_64, noyau 7.3.7, glibc 2.44.
> Seule l'étape 4 (empêcher la veille) conditionne le travail des agents cette nuit. Les étapes 1 à 3 préparent le RSA306B pour demain matin ; les faire ce soir évite de perdre une heure de créneau, surtout si le téléchargement Tektronix demande un compte.

## 0. Déjà en place, rien à faire

| Élément | État constaté |
|---|---|
| `uv` | `/home/nathan/.local/bin/uv` 0.11.21 |
| Python 3.12 | Installé par uv (`~/.local/share/uv/python/cpython-3.12-*`) |
| `git` + identité | 2.56.1, nom et e-mail configurés |
| `libusb` | 1.0.30 (seule dépendance système de l'API RSA, avec libstdc++ et glibc) |
| `hackrf` | 2026.01.3, règles udev présentes (`53-hackrf.rules`) : repli prêt |
| Pare-feu | Aucun actif (ufw, firewalld absents ; nftables et iptables inactifs) : UDP 5005 passera |
| Horloge | Synchronisée par NTP |
| USB 3 | Ports présents (requis par le RSA306B) |
| `tmux`, `unzip`, `nmcli`, navigateur | Présents |

Les agents s'occupent du reste sans sudo (`uv sync`, dépendances Python, `tekrsa-api-wrap`).

## 1. Télécharger l'API Tektronix pour Linux, version 1.0.0014

À faire dans le navigateur (le site refuse les téléchargements automatisés) :

<https://www.tek.com/en/support/software/application/rsa-application-programming-interface--api-for-64bit-linux--v100014>

- Fichier attendu : `RSA_API-1.0.0014_066207701.zip` (environ 11,7 Mo), à laisser dans `~/Downloads`.
- **Prendre la 1.0.0014, pas la 2.0.0096** : le wrapper Python est écrit pour la 1.0.0014, et un projet tiers signale que la 2.0 livre les blocs IQ en double.
- Je n'ai pas pu confirmer si un compte Tektronix est exigé. Le site indique qu'un profil complet peut être demandé, avec une validation qui « peut prendre jusqu'à un jour ouvré » : raison de plus pour lancer le téléchargement maintenant.
- Dernier recours si le compte reste bloqué : une copie non officielle de cette archive existe sur GitHub (`davenakasone/rsa306b_api_applications`, dossier `ARCHIVED/original_Linux_API`). Elle n'a pas de licence et Tektronix n'autorise pas la redistribution : à vous de décider.

Vérification :

```bash
ls -l ~/Downloads/RSA_API*1.0.0014*.zip
```

## 2. Extraire les bibliothèques (sans sudo)

```bash
mkdir -p ~/hackdrone/vendor/tekrsa && cd ~/hackdrone/vendor/tekrsa
unzip -o ~/Downloads/RSA_API*1.0.0014*.zip
tar xzf RSA_API-1.0.0014.tar.gz
# ramener les trois fichiers utiles à la racine du dossier, où qu'ils soient dans l'archive
find . -mindepth 2 \( -name 'libRSA_API.so' -o -name 'libcyusb_shared.so' -o -name 'cyusb.conf' \) -exec cp -n {} . \;
```

Vérification :

```bash
ls -l ~/hackdrone/vendor/tekrsa/{libRSA_API.so,libcyusb_shared.so,cyusb.conf}
ldd ~/hackdrone/vendor/tekrsa/libRSA_API.so | grep "not found" || echo "dépendances OK"
```

Attendu : trois fichiers (`libRSA_API.so` fait environ 33 Mo, `libcyusb_shared.so` environ 43 ko) et `dépendances OK`.

## 3. Droits USB (sudo)

Ce sont les étapes du `README_Install.txt` de Tektronix, adaptées à Arch (rechargement des règles au lieu d'un redémarrage).

```bash
sudo cp ~/hackdrone/vendor/tekrsa/cyusb.conf /etc/cyusb.conf
sudo groupadd -f plugdev
sudo usermod -aG plugdev "$USER"
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="0699", MODE="0666", GROUP="plugdev", ATTR{power/autosuspend}="-1", ATTR{power/control}="on", ATTR{bMaxPower}="500mA"' | sudo tee /etc/udev/rules.d/Tektronix.rules
sudo chmod a+r /etc/udev/rules.d/Tektronix.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
```

Vérification :

```bash
ls -l /etc/cyusb.conf /etc/udev/rules.d/Tektronix.rules && getent group plugdev
```

Le `MODE="0666"` suffit : pas besoin de se reconnecter pour que le groupe prenne effet.

Vérification du chargement de la bibliothèque depuis Python (sans appareil, télécharge le wrapper dans le cache uv) :

```bash
cd /tmp && uv run --no-project --python 3.12 --with tekrsa-api-wrap python -c "import rsa_api; rsa_api.RSA(so_dir='/home/nathan/hackdrone/vendor/tekrsa/'); print('API RSA chargée')"
```

Attendu : `API RSA chargée`. Je n'ai pas pu exécuter cette commande (les bibliothèques ne sont pas encore là) : si elle échoue, gardez le message d'erreur, c'est exactement ce que le runbook traite demain.

Si le RSA306B est sous la main ce soir, le brancher sur un port USB 3 et vérifier :

```bash
lsusb -d 0699:
```

## 4. Empêcher la veille pendant la nuit

Sans cela, les agents s'arrêtent dès que le PC s'endort. Brancher le chargeur, laisser l'écran ouvert, et lancer dans un terminal qui reste ouvert (ou un volet tmux) :

```bash
systemd-inhibit --what=sleep:idle --who=hackdrone --why="agents de nuit" sleep infinity
```

Vérification, dans un autre terminal :

```bash
systemd-inhibit --list | grep hackdrone
```

Les agents ont aussi besoin d'internet cette nuit (PyPI pour `uv sync`).

## 5. Matériel à réunir pour demain matin

- Adaptateur **N mâle → SMA femelle** : l'entrée RF du RSA306B est en type N.
- Antenne 2,4 / 5,8 GHz. Celles du comptoir (ALFA) sont probablement en RP-SMA : prendre aussi un adaptateur RP-SMA → SMA.
- Le câble USB 3 d'origine du RSA306B (Micro-B USB 3).
- Un câble Ethernet pour relier le Pi au PC (ou un adaptateur USB-Ethernet si le PC n'a pas de port).
- De quoi mesurer 20, 50 et 100 m au sol pour la calibration (décamètre ou GPS du téléphone).
- Une question pour les télépilotes : bande de la liaison de chaque drone (2,4 ou 5,8 GHz) et possibilité de la figer.

## Hors périmètre de ce fichier

- Carte SD du Raspberry Pi, pilotes RTL-SDR V4, `chrony` sur le Pi : chaîne radar, voir son propre fichier d'installation dans `specs/`.
- Rien à installer côté PC pour `hackrf_sweep` : le repli est déjà fonctionnel.
