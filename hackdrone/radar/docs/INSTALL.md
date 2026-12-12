# INSTALL — chaîne radar : à faire ce soir avant de dormir

Machine : PC Arch Linux x86_64. Vérifié le 12/12 à ~2 h.

## Déjà en place (rien à faire)

| Élément | État constaté |
|---|---|
| `hackrf` 2026.01.3 | installé, règle udev `53-hackrf.rules` (accès sans sudo) |
| `rtl-sdr` 2.0.3 | installé, **gère le RTL-SDR Blog V4**, règle udev, pilote TV `dvb_usb_rtl28xxu` déjà en liste noire |
| `uv`, `git`, `gcc`, `rsync`, `tmux`, `socat`, `ssh` | installés |
| Python 3.14 (système), 3.11 et 3.12 (uv) | installés |
| Pare-feu | aucun actif : le port UDP 5005 est ouvert |
| Clé SSH `~/.ssh/id_ed25519.pub` | présente (servira pour la Pi) |
| Heure du PC | synchronisée par NTP |

Les agents n'ont besoin de **rien d'autre** cette nuit : tout le reste passe par `uv`, sans sudo.

## À faire maintenant (3 commandes, ~5 min)

### 1. Paquets pour le lien avec la Pi

```bash
sudo pacman -S --needed dnsmasq rpi-imager
```
- `dnsmasq` : nécessaire à NetworkManager pour partager une connexion Ethernet avec la Pi. **Ne pas activer** le service `dnsmasq`.
- `rpi-imager` : pour reflasher la carte SD si celle fournie est inutilisable.

Vérification :
```bash
pacman -Q dnsmasq rpi-imager
```

### 2. Profil Ethernet direct PC ↔ Pi (secours si le Wi-Fi du hackathon est mauvais)

```bash
nmcli con add type ethernet ifname enp2s0 con-name pi-link ipv4.method shared ipv6.method disabled autoconnect no
```
Si la commande est refusée (droits), la relancer avec `sudo` devant.
`autoconnect no` est voulu : le profil ne s'active que sur demande, pour ne jamais lancer un serveur DHCP sur le réseau du hackathon. Demain, câble branché : `nmcli con up pi-link`. Le PC aura l'adresse `10.42.0.1` et la Pi aura Internet à travers lui.

Vérification :
```bash
nmcli -f NAME,TYPE,AUTOCONNECT con show | grep pi-link
```

### 3. Image de secours pour la carte SD (550 Mo)

```bash
mkdir -p ~/hackdrone/pi-image && curl -L -o ~/hackdrone/pi-image/raspios-lite-arm64.img.xz https://downloads.raspberrypi.com/raspios_lite_arm64_latest
```
C'est Raspberry Pi OS Lite 64 bits (Debian 13), dont le paquet `rtl-sdr` gère déjà le V4.

Vérification :
```bash
xz -t ~/hackdrone/pi-image/raspios-lite-arm64.img.xz && ls -lh ~/hackdrone/pi-image/
```

### 4. Empêcher la mise en veille du PC cette nuit

Les agents s'arrêtent si le PC se met en veille. Dans un terminal qui reste ouvert (ou dans `tmux`) :
```bash
systemd-inhibit --what=sleep:idle --why="agents de nuit" sleep 12h
```
Vérification (dans un autre terminal) :
```bash
systemd-inhibit --list | grep "agents de nuit"
```
À sauter si le superviseur de la nuit s'en occupe déjà.

## Seulement si tu as déjà le matériel ce soir

Carte SD sous la main : la flasher avec `rpi-imager` (« Utiliser une image personnalisée » → le fichier ci-dessus), en réglant dans les options : nom d'hôte `radar-pi`, utilisateur `pi`, SSH activé avec ta clé publique, Wi-Fi `Hackathon_54`.

HackRF ou RTL-SDR sous la main :
```bash
hackrf_info        # attendu : « Found HackRF »
rtl_test -t        # attendu : « RTL-SDR Blog V4 Detected »
```

## Demain matin (rien à préparer ce soir)

- Sur la Pi : `scripts/pi_setup.sh` installe `hackrf`, `rtl-sdr`, `python3-numpy`, `chrony` (il faut Internet sur la Pi : Wi-Fi du hackathon, lien `pi-link`, ou partage de connexion d'un téléphone).
- Les agents préparent cette nuit un dossier `radar/bundle/` (source du pilote V4, numpy pour la Pi) qui sert de secours hors ligne.
- À emprunter au comptoir : un **second kit d'antenne RTL-SDR** (pour le HackRF), des câbles SMA, un adaptateur SMA vers N pour le RSA306B, une plaque métallique, une alimentation ou batterie 5 V / 3 A, un câble Ethernet.

## Hors périmètre de ce fichier

Le SDK Tektronix du RSA306B et tout ce qui concerne la chaîne passive sont dans le fichier d'installation de l'autre chaîne.
