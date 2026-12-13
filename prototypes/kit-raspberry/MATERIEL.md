# Matériel de la station Raspberry Pi

Verdict : un Pi 4 avec l'Alfa AWUS036AXML tient **4 à 6 h** sur une batterie de 10 000 mAh si la batterie sort franchement 5 V 3 A. Le point faible est le budget USB du Pi, pas l'autonomie : Alfa et téléphone en recharge sur les ports du Pi peuvent provoquer des sous-tensions. Le RSA306B ne tourne pas sur un Pi. Le HackRF One devrait y tourner, mais personne ne l'a mesuré.

Avertissement sur les sources : pendant la rédaction, la machine ne pouvait ouvrir aucune page web (délais dépassés sur tous les sites). Les chiffres ci-dessous viennent de résumés de moteur de recherche, avec le lien à ouvrir. Ils sont marqués « non vérifié » quand c'est le cas, c'est-à-dire presque partout.

## Liste

| Élément | Rôle | Remarque |
|---|---|---|
| Raspberry Pi 4 (2 Go suffisent) | Linux, mode moniteur, Bluetooth interne | carte SD de 16 Go ou plus |
| Alfa AWUS036AXML (MT7921AUN, pilote `mt7921u`) | réception Wi-Fi 2,4, 5 et 6 GHz en moniteur | sur un port **USB 3 (bleu)**, câble court |
| Batterie USB-C 10 000 mAh, sortie **5 V 3 A** | alimentation | beaucoup de batteries ne sortent que 2,1 à 2,4 A en 5 V : sous-tension garantie |
| Câble USB-C court et épais | alimentation | un câble fin fait chuter la tension |
| Téléphone Android | 4G, position, cap | partage USB |
| GPS USB (facultatif) | position d'une station fixe sans téléphone | voir plus bas |

## Consommation et autonomie

| Poste | Puissance | Source |
|---|---|---|
| Pi 4 au repos | 2,7 W (540 mA à 5 V) | [pidramble](https://pidramble.com/node/27), non vérifié ; [raspi.tv](https://raspi.tv/2019/how-much-power-does-the-pi4b-use-power-measurements) donne 575 mA, non vérifié |
| Pi 4, 4 cœurs à fond | 6,4 W (1 280 mA) | pidramble, non vérifié |
| Pi 4 avec le nœud (estimation) | 3,5 W | estimation : repos + un cœur partiellement chargé par la capture (environ 200 trames/s en rejeu) ; **à mesurer** |
| Alfa AWUS036AXML | 2,7 W au maximum (540 mA) | [fiche Alfa](https://alfa-network.eu/media/sparsh/product_attachment/AWUS036AXML.pdf), non vérifié ; en réception seule, sans doute moins, **aucun chiffre trouvé** |
| Téléphone en recharge par le partage USB | 2,5 W et plus | estimation (500 mA) ; dépend du téléphone |

Énergie utile de la batterie : 10 000 mAh × 3,7 V = 37 Wh dans les cellules. La conversion vers 5 V perd environ 15 % : il reste environ 31 Wh, soit 6 300 mAh à 5 V. C'est l'ordre de grandeur habituel (60 à 70 % de la capacité affichée, comptée à 5 V).

| Cas | Puissance | Autonomie = 31 Wh / puissance |
|---|---|---|
| Pi + nœud + Alfa en réception, liaison par point d'accès 5 GHz | 3,5 + 2,0 = 5,5 W | **5,6 h** |
| idem, Alfa à son maximum | 3,5 + 2,7 = 6,2 W | 5,0 h |
| partage USB, téléphone qui se recharge sur le Pi | 5,5 + 2,5 = 8,0 W | **3,9 h** (l'énergie va en partie dans la batterie du téléphone) |
| pire cas : Pi à fond, Alfa au maximum, téléphone en recharge | 6,4 + 2,7 + 2,5 = 11,6 W | 2,7 h |

Budget USB. Le Pi 4 partage environ 1,2 A entre ses quatre ports USB (chiffre de mémoire, **non vérifié** cette fois). Alfa (jusqu'à 540 mA) plus téléphone en recharge (500 mA et plus) s'en approchent. Symptôme : `vcgencmd get_throttled` différent de `0x0`, carte Alfa qui disparaît, éclair à l'écran. Parades : batterie 5 V 3 A et câble court ; si ça ne suffit pas, passer la liaison au point d'accès 5 GHz du téléphone (plus de recharge par le Pi) ou désactiver la recharge du téléphone si son système le permet. Le diagnostic vérifie `get_throttled`.

## GPS USB (facultatif)

Une clé GPS USB (u-blox 7 ou 8, 10 à 20 €) avec `gpsd` donne la position d'une station posée sans téléphone. Elle ne donne **pas le cap** : pour un relèvement, il faut la boussole du téléphone. Le nœud ne lit pas encore `gpsd` : aujourd'hui, une station fixe utilise `POSITION_FIXE="oui"` avec `LAT` et `LON` relevés à la main. Lire `gpsd` (son flux JSON sur le port 2947) et envoyer une `pose` toutes les 5 s, c'est une trentaine de lignes à ajouter au nœud.

## Ce qui ne marche pas sur un Pi

| Matériel | Sur Pi 4 | Pourquoi |
|---|---|---|
| Tektronix RSA306B | **non** | l'API RSA de Tektronix n'est publiée que pour Windows et pour « 64-bit Linux », testée sur CentOS 7, Debian 10 et Ubuntu 18.04, en bibliothèques `.so` compilées ([page Tektronix](https://www.tek.com/en/support/software/application/rsa-application-programming-interface-api-for-64bit-linuxv200096), non ouverte). Aucune mention d'ARM ou d'aarch64 : très probablement x86_64 seulement. Le RSA306B reste sur un PC x86 (Windows ou Linux). |
| HackRF One + `hackrf_sweep` | **probablement oui, non mesuré** | outils libres, paquet `hackrf` présent dans Debian Trixie ([page de manuel](https://dyn.manpages.debian.org/trixie/hackrf/hackrf_sweep.1), non ouverte ; version arm64 non confirmée). USB 2.0 à 20 Méch/s : le Pi 4 a le débit. Le balayage annoncé de 8 GHz/s ([rtl-sdr.com](https://www.rtl-sdr.com/?p=14959)) est mesuré sur PC ; sur Pi, la FFT sur quatre cœurs ARM le ralentira, chiffre inconnu. Alimentation : HackRF et Alfa ensemble sur les ports du Pi dépassent probablement le budget USB, il faut un hub alimenté. |
| BLE Long Range (PHY codé) | **probablement non** | la puce CYW43455 n'implémente pas le PHY codé d'après [Argenox](https://argenox.com/library/bluetooth-low-energy/using-raspberry-pi-ble) (écrit pour le Pi 5, même puce ; non vérifié pour le Pi 4). Le Remote ID BLE 4 classique est reçu. |
| Mode moniteur **actif** du MT7921 | non | fait planter le pilote ([openwrt/mt76 #839](https://github.com/openwrt/mt76/issues/839), cité par le README du nœud). Le kit n'utilise que le moniteur passif. |

Essai HackRF sur place (10 min) :

```sh
sudo apt install -y hackrf
hackrf_info
time hackrf_sweep -f 2400:2500 -w 500000 -1 > /dev/null
hackrf_sweep -f 2400:2500 -w 500000 -N 20 | wc -l
vcgencmd get_throttled
```

Attendu : `hackrf_info` voit la carte ; un balayage de 100 MHz en bien moins d'une seconde ; `get_throttled` à `0x0`. Notez le temps : c'est le chiffre qui manque.
