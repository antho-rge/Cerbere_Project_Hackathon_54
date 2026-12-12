# Plan pivot (12/12) : détection + distance par fusion passive / radar

Objectif de la démo : répondre à deux questions. **Y a-t-il un drone ?** et **à quelle distance est-il ?**
Deux sources de distance indépendantes, fusionnées sur le PC.

## Matériel (sûr demain matin)

| Matériel | Rôle | Où il tourne |
|---|---|---|
| Tektronix RSA306B (9 kHz – 6,2 GHz, 40 MHz temps réel) | Écoute passive large bande : trouver la bande du drone (2,4 / 5,8 GHz), décider « drone oui/non », puissance → distance | PC Linux (API RSA = x86_64 seulement) |
| HackRF One | **Émetteur** du radar (CW / multi-tons) | Raspberry Pi 4 (8 Go) |
| RTL-SDR V4 (≤ ~1,76 GHz, 2,4 MS/s, ADC 8 bits) | **Récepteur** du radar | Raspberry Pi 4 |
| Raspberry Pi 4 8 Go + carte SD | Héberge le radar, envoie ses mesures au PC | — |
| PC Linux (un seul) | RSA + fusion + affichage | — |

Conséquences :
- Plus de trilatération (un seul récepteur large bande utile côté passif).
- Le radar doit fonctionner **sous 1,7 GHz** (le RTL-SDR reçoit). Candidat : bande SRD 869,7–870 MHz (5 mW, sans limite de duty cycle, à vérifier) ou 433 MHz basse puissance. **Confirmer l'autorisation d'émettre avec les organisateurs.**
- Émetteur (HackRF) et récepteur (RTL-SDR) ont des oscillateurs indépendants : on prend le **trajet direct comme référence de phase/fréquence** (auto-référencé), donc pas besoin de partager l'horloge.
- Limites radar attendues : portée ~10–30 m (fuite directe + dynamique 8 bits du RTL-SDR). Isolation TX/RX (espacement, antennes directives, plaque métal), réflecteur en coin sur le drone pour la démo.

## Deux chaînes

**A. Passive (RSA306B, PC)** — agent « passif »
1. Balayage 2,4 GHz et 5,8 GHz, spectre de référence sans drone, détection d'un nouvel émetteur large/persistant (ou à sauts de fréquence).
2. Sortie : bande (centre, largeur), puissance reçue.
3. Puissance → distance : modèle log-distance `P = P0 − 10·n·log10(d/d0)`, calibré en vol (stationnaire à 20 / 50 / 100 m). Incertitude ≈ facteur 2 → toujours sortir `range_m` + `range_sigma_m`.
4. Repli si l'API RSA ne s'installe pas en 1 h : `hackrf_sweep` (mais alors le HackRF ne peut plus émettre pour le radar).

**B. Radar (HackRF TX + RTL-SDR RX, Raspberry Pi)** — agent « radar »
1. CW Doppler : détection d'une cible mobile (pic Doppler hors 0 Hz), vitesse radiale.
2. Distance : CW multi-tons (2–3 tons dans les ~2 MHz du RTL-SDR, Δf = 1 MHz → ambiguïté 150 m), `R = c·Δφ / (4π·Δf)` en monostatique (TX/RX proches).
3. Enregistrer de l'IQ dès le premier jour, développer hors ligne avec un simulateur.

## Fusion (PC)

- Filtre de Kalman 1D sur la distance (état : distance, vitesse radiale), mesures pondérées par leur variance.
- Le radar est précis mais court (< ~30 m) ; le passif porte loin mais est grossier.
- **Idée clé** : quand les deux voient le drone en même temps, la distance radar sert à **recalibrer P0** (puissance émise inconnue du drone) du modèle passif, qui devient alors plus juste au-delà de la portée radar.
- Le Doppler radar (vitesse radiale) et la pente de la puissance passive confirment « il approche / il s'éloigne ».

## Contrat d'interface (à respecter par les deux chaînes)

JSON, une ligne par message, en UDP vers le PC, port **5005** (`--host` configurable ; `127.0.0.1` en test).

```json
{"src":"rsa","t":1765500000.12,"detected":true,"f_center_hz":2.44e9,"bw_hz":1.0e7,"p_dbm":-62.5,"range_m":85.0,"range_sigma_m":40.0}
{"src":"radar","t":1765500000.15,"detected":true,"range_m":18.2,"range_sigma_m":2.5,"doppler_hz":12.4,"v_radial_mps":-2.1,"snr_db":14.0}
```

- `t` = horodatage Unix (secondes, float). Synchroniser le Pi et le PC par NTP/chrony.
- `range_m` / `range_sigma_m` = `null` si pas d'estimation.
- Chaque chaîne fournit aussi un **simulateur** qui émet ces messages, pour que la fusion avance sans matériel.

## Ordre de marche (ce soir → demain)

Ce soir, sans matériel : simulateurs, squelettes de code, fusion sur données simulées, préparation de la carte SD du Pi (Raspberry Pi OS 64 bits, `hackrf`, `rtl-sdr` v4 drivers, numpy/scipy).
Demain matin : brancher, valider chaque chaîne seule, puis calibration en vol, puis fusion en réel.
