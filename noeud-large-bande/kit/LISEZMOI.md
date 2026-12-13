# Relais SDR : hackdrone vers la plateforme

Ce dossier envoie à la carte tactique en ligne ce que hackdrone détecte. Il lit le tableau de bord de `pf-fusion` (`http://127.0.0.1:8000/api/state`) deux fois par seconde et transmet chaque émetteur à la plateforme, suit son spectre en direct (`/ws/fft`) et relaie les extraits I/Q que hackdrone capture. Il n'émet rien sur les ondes et ne modifie rien dans hackdrone.

## En un lancement

```bash
./demarrer.sh
```

Le script lance hackdrone (`scripts/run_live.sh`) puis le relais, affiche les deux journaux (`[hackdrone]`, `[relais]`) et les garde dans `journaux/`. Ctrl-C arrête les deux. Si hackdrone tourne déjà, seul le relais démarre.

- Rien à saisir : la plateforme et la position de l'antenne (`{{POSITION}}`) sont déjà dans `relais.env`.
- Le jeton est demandé une seule fois, en saisie masquée, puis gardé dans `jeton.txt`.
- hackdrone est cherché dans `DOSSIER_HACKDRONE`, `../passive-fusion`, `../hackdrone/passive-fusion`, `~/hackdrone/passive-fusion`, puis dans la copie de secours `hackdrone/passive-fusion` du kit.
- Au premier lancement, hackdrone apprend sa référence pendant 30 s : aucun drone ni radiocommande allumé. Pour la refaire : `./demarrer.sh --nouvelle-reference`.
- Sans récepteur : `./demarrer.sh --source sim`. Attention, un drone simulé apparaît alors sur la carte de l'équipe.

Il faut `uv` et un accès Internet sortant. Pour le RSA306B, la bibliothèque Tektronix n'est pas dans le kit (voir `passive-fusion/docs/INSTALL.md`).

Avec Claude sur ce PC : « Lis `relais-sdr/PROMPT-CLAUDE.md` et suis-le. »

Le relais seul, quand hackdrone est lancé à la main : `./relais-hackdrone.sh` (mêmes réglages).

## Ce qu'on doit voir

Dans le terminal :

```
position fixe du poste : 48.81019, 7.83826
pf-detect apprend sa référence, aucune détection avant la fin
pf-detect armé, émetteurs relayés
flux de spectre suivi en direct sur ws://127.0.0.1:8000/ws/fft
```

Puis, toutes les 5 s, un bilan qui compte les détections, les spectres par bande (`2g4`, `5g8`) et les extraits I/Q envoyés. Une ligne s'ajoute à chaque changement : radar muet, récepteur muet, spectre saturé, capture I/Q en erreur, et leur retour à la normale.

Sur la plateforme : le poste « SDR hackdrone » posé à sa position, puis une piste par émetteur. Pour la cible principale, un anneau autour du poste montre la distance estimée par hackdrone. Le spectre du poste s'affiche quand on le choisit.

## Réglages

| Besoin | Comment |
|---|---|
| Antenne ailleurs | `POSITION="48.81019,7.83826"` dans `relais.env` |
| Antenne directive | `AZIMUT="90"` (degrés depuis le nord) |
| Autre nom sur la carte | `NOM="SDR toit"` |
| HackRF au lieu du RSA306B | `SOURCE_SDR="hackrf"` |
| Capture I/Q et analyse de la famille de signal | `CAPTURE_IQ="1"`, ou `./demarrer.sh --iq` pour un essai (désactivée par défaut, RSA306B et simulation seulement) |
| Cadence du flux de spectre | `CADENCE_FFT_HZ="5"` (images par seconde publiées par `pf-detect` ; vide = 2) |
| Dépôt hackdrone ailleurs | `DOSSIER_HACKDRONE="/chemin/vers/passive-fusion"` |
| Tableau de bord sur un autre port | `PORT_TABLEAU="8001"` |
| Options de `pf-detect` | `OPTIONS_HACKDRONE="--margin 8 --ignore 2400:2480"` |
| Voir aussi les émetteurs par salves | `OPTIONS_RELAIS="--envoyer-wifi"` |
| Moins de spectres (liaison lente) | `OPTIONS_RELAIS="--flux-spectre-hz 1"` |
| Aucun spectre | `OPTIONS_RELAIS="--sans-flux-spectre"` |
| Débit des extraits I/Q | `OPTIONS_RELAIS="--budget-iq 50000"` (octets par seconde, défaut 150 000) |
| Changer de jeton | supprimer `jeton.txt` et relancer |

Tout se règle dans `relais.env`.

## Ce qui part vers la plateforme

Une détection par émetteur et par seconde : fréquence, largeur, niveau, dépassement au-dessus de la référence, rythme (continu ou par salves), analyse du signal quand hackdrone en a fait une, et pour la cible principale la distance avec son origine (passif, radar ou les deux) et la vitesse radiale. Une phrase courte résume le tout, par exemple « OFDM 15 kHz de type DJI OcuSync · 18 MHz · ≈ 120 m ± 40 m (radar + passif) · s'approche à 4 m/s, arrivée dans 29 s ».

| hackdrone annonce | La plateforme reçoit |
|---|---|
| signature `dji_video` | piste `dji` |
| analyse `dji_ocusync`, `wifi`, `analog_video`, `fhss_chirp` | piste `dji`, `wifi`, `analog-video`, `elrs` |
| émetteur large continu, sans étiquette | piste `unknown` |
| émetteur par salves qui n'est pas la cible principale | `wifi`, écarté sauf `--envoyer-wifi` |
| émetteur `stale` | rien |

La confiance se calcule sur ce qui est mesuré : dépassement sur la référence, forme du spectre, confiance de l'analyse, confirmation radar ; elle baisse quand le spectre sature. Formule dans le `README.md` du nœud.

Le spectre part en continu, un message par bande, à la cadence de hackdrone (2 par seconde) et 5 au plus. Si `/ws/fft` ne répond pas, le relais lit `/api/fft/snapshot` à la place.

Les extraits I/Q partent quand hackdrone en capture : un par émetteur et par minute au plus, dans un budget de 150 000 octets par seconde. Un hackdrone qui ne capture pas l'I/Q ne gêne rien : une ligne dans le journal, c'est tout.

La plateforme n'ouvre une piste qu'à partir de 10 dB de dépassement (`excess_db`).

## Pannes courantes

| Message | Cause et remède |
|---|---|
| `Dépôt hackdrone introuvable` | renseigner `DOSSIER_HACKDRONE` |
| `hackdrone s'est arrêté (code N)` | lire les lignes `[hackdrone]` : récepteur absent, bibliothèque Tektronix manquante, port pris |
| `pf-fusion injoignable` qui dure | hackdrone n'a pas démarré, ou `PORT_TABLEAU` est faux |
| `pf-detect apprend sa référence` qui dure | normal pendant 30 s au premier lancement de `run_live.sh` |
| `pf-detect ne publie plus` | `pf-detect` s'est arrêté, voir son terminal |
| `radar muet` | pas de radar branché, ou radar arrêté : les distances restent passives |
| `spectre saturé (overrange)` | signal trop fort pour le récepteur : baisser le gain ou le niveau de référence, éloigner l'antenne |
| `flux /ws/fft indisponible` | hackdrone trop ancien : le relais lit le spectre en instantanés, rien à faire |
| `CONNEXION REFUSÉE : jeton refusé` | mauvais jeton : supprimer `jeton.txt`, relancer |
| Poste visible, aucune piste | émetteur sous 10 dB, ou seulement des salves (`--envoyer-wifi`) |
| Sous macOS, `pf-detect` s'arrête avec `Message too long` | `sudo sysctl -w net.inet.udp.maxdgram=65535` avant de lancer hackdrone |

## Vérifier le kit sans matériel

```bash
uv run --python 3.12 --extra dev pytest -q
```

## État des essais

Essayé le 12 décembre sur un Mac : lancement unique avec hackdrone en simulation, arrêt propre des deux, détections reçues par un serveur d'essai, connexion et position vérifiées sur la plateforme en ligne. Jamais essayé avec un vrai RSA306B ou HackRF, ni sur le PC Linux de l'équipe.
