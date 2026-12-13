# Mettre la détection SDR en ligne sur la plateforme, en un lancement

Tu es sur le PC qui porte le récepteur SDR (Tektronix RSA306B ou HackRF One) d'une équipe, pendant un hackathon de détection de drones. Tu n'as aucun autre contexte que ce texte : il contient tout ce qu'il faut.

**But** : ce que le logiciel SDR de l'équipe, « hackdrone », détecte doit apparaître sur la plateforme de l'équipe, une carte tactique en ligne. Une seule commande fait tout : `./demarrer.sh`.

## Les trois pièces

| Pièce | Rôle |
|---|---|
| **hackdrone** (dossier `passive-fusion` du dépôt de l'équipe) | `pf-detect` écoute les bandes 2,4 et 5,8 GHz et repère les émetteurs larges. `pf-fusion` fusionne avec un radar et sert un tableau de bord local, `http://127.0.0.1:8000`, dont l'état est lisible en JSON sur `/api/state`. |
| **Le kit `relais-sdr`** | Programme Python autonome. Il lit `/api/state` deux fois par seconde et envoie chaque émetteur à la plateforme par WebSocket sortant (port 443), avec la position fixe de l'antenne. Il ne modifie rien dans hackdrone. |
| **La plateforme** | `{{SERVEUR}}`. Tout accès exige un jeton secret. |

`demarrer.sh`, dans le kit, lance hackdrone (`scripts/run_live.sh`) puis le relais, affiche leurs deux journaux côte à côte (`[hackdrone]`, `[relais]`) et les garde dans `journaux/`. Ctrl-C arrête les deux. Si hackdrone tourne déjà sur le port du tableau de bord, il ne lance que le relais.

## Réglages déjà faits

Tout est dans `relais-sdr/relais.env`. Rien n'est à saisir au lancement.

| Clé | Valeur livrée | Sens |
|---|---|---|
| `SERVEUR` | `{{SERVEUR}}` | adresse de la plateforme, sans jeton |
| `POSITION` | `{{POSITION}}` | latitude,longitude de l'antenne, **pré-définie** |
| `NOM` | `SDR hackdrone` | nom du poste sur la carte |
| `SOURCE_SDR` | `rsa` | `rsa` (RSA306B), `hackrf`, ou `sim` (sans récepteur) |
| `CAPTURE_IQ` | vide | `1` : hackdrone capture aussi des échantillons I/Q de l'émetteur et en déduit la famille de signal |
| `CADENCE_FFT_HZ` | `5` | images de spectre par seconde publiées par `pf-detect` et relayées à la plateforme (vide = 2) |
| `DOSSIER_HACKDRONE` | vide | chemin du dossier `passive-fusion` s'il n'est pas trouvé seul |
| `PORT_TABLEAU` | `8000` | port du tableau de bord de `pf-fusion` |
| `AZIMUT`, `ALTITUDE` | vides | visée d'une antenne directive (degrés depuis le nord), hauteur (m) |
| `OPTIONS_HACKDRONE` | vide | options passées à `pf-detect`, par exemple `--margin 8 --ignore 2400:2480` |
| `OPTIONS_RELAIS` | vide | par exemple `--envoyer-wifi` |

La position est celle relevée par l'équipe pour l'antenne. Ne la change que si je te dis que l'antenne est ailleurs.

## Règles

- **Écoute seule.** N'ajoute aucune émission radio, aucun brouillage, aucune action sur un drone.
- **Le jeton est un secret.** Ne me le demande pas dans la conversation, ne lis pas `jeton.txt`, ne l'affiche pas, ne le recopie nulle part, ne le committe pas. C'est moi qui le saisis dans mon terminal, une seule fois.
- **Ne modifie rien dans hackdrone** (`passive-fusion`, `radar`). Si un champ de `/api/state` a changé, signale-le : c'est le relais qui doit suivre.
- **Pas de fausses détections sur la carte de l'équipe.** `--source sim` envoie un drone simulé à la plateforme réelle : ne l'utilise que si je te le demande.
- Ne committe pas le dossier `relais-sdr` sans me le demander.

## Étapes

### 1. Prérequis

Vérifie `bash`, `curl`, `unzip` et `uv` (`uv --version`). Si `uv` manque, propose-moi : `curl -LsSf https://astral.sh/uv/install.sh | sh`. Le PC doit avoir un accès Internet sortant.

### 2. Récupérer le kit, s'il n'est pas déjà là

Si tu es dans le dépôt hackdrone, le dossier `relais-sdr/` en fait partie : fais `git pull` pour avoir la dernière version et passe à l'étape 3. S'il existe déjà ailleurs (on me l'a transmis directement), passe aussi à l'étape 3. Sinon, donne-moi cette commande à lancer moi-même dans un terminal **bash**, depuis le dossier où poser le kit. Elle me demande le jeton en saisie masquée, télécharge le kit et range le jeton pour les lancements suivants :

```bash
read -rsp "Jeton de la plateforme : " JETON && echo && curl -fsSL -H "x-jeton: $JETON" -o relais-sdr.zip {{SERVEUR}}/api/relais-sdr.zip && unzip -q relais-sdr.zip && (umask 077 && printf '%s\n' "$JETON" > relais-sdr/jeton.txt); unset JETON
```

Une erreur 401 signifie que le jeton est faux.

### 3. Vérifier le kit

```bash
cd relais-sdr && uv run --python 3.12 --extra dev pytest -q
```

Attendu : 118 tests réussis, sans matériel. Sinon, arrête-toi et montre-moi l'erreur.

### 4. Vérifier hackdrone et le récepteur

`demarrer.sh` cherche le dossier `passive-fusion` dans cet ordre : `DOSSIER_HACKDRONE`, `../passive-fusion`, `../hackdrone/passive-fusion`, `~/hackdrone/passive-fusion`, puis la copie de secours livrée dans `relais-sdr/hackdrone/passive-fusion` (code du 12 décembre).

- Si le dépôt hackdrone de cette machine est ailleurs, écris son chemin dans `DOSSIER_HACKDRONE`. Préfère toujours le dépôt de la machine : il a sa référence, sa calibration et la bibliothèque Tektronix.
- RSA306B : la bibliothèque Tektronix (`libRSA_API.so`) n'est pas dans le kit, elle est propriétaire. Son installation est décrite dans `passive-fusion/docs/INSTALL.md`. Vérifie le récepteur depuis `passive-fusion` : `uv sync --extra rsa && uv run pf-rsa-check`.
- HackRF en repli : `hackrf_info` doit voir la carte, puis mets `SOURCE_SDR="hackrf"`.
- Si le tableau de bord n'est pas sur le port 8000 (`PF_HTTP_PORT`), mets ce port dans `PORT_TABLEAU`.

### 5. Lancer

```bash
./demarrer.sh
```

- Si `jeton.txt` n'existe pas encore, le script demande le jeton : c'est donc à moi de faire ce premier lancement dans mon terminal. Ensuite tu peux le relancer toi-même, en arrière-plan, et lire `journaux/`.
- Au premier lancement, hackdrone apprend une référence pendant 30 s : **aucun drone ni radiocommande allumé** pendant ce temps. Préviens-moi avant de lancer. Pour la refaire plus tard : `./demarrer.sh --nouvelle-reference`.
- **Capture I/Q** : désactivée par défaut, car elle n'a jamais tourné sur le vrai RSA306B. Fais d'abord un lancement normal. Quand la détection marche, essaie `./demarrer.sh --iq` et surveille les lignes `[hackdrone]` : si la capture échoue trois fois de suite, hackdrone la coupe seul et la détection continue. Si le balayage se fige, arrête et relance sans `--iq`, puis dis-le-moi. Détails : `passive-fusion/docs/IQ.md`.
- Arrêt : Ctrl-C, ou `kill -TERM` sur le processus `demarrer.sh`. Vérifie ensuite qu'il ne reste ni `pf-fusion`, ni `pf-detect`, ni `largebande`.

## Ce qu'on doit voir

```
 Poste      : « SDR hackdrone » à {{POSITION}}
[relais]    … position fixe du poste : …
[relais]    … connecté à wss://…/ws (jeton ab…yz (32 caractères))
[hackdrone] Référence : 0/30 s …
[relais]    … pf-detect apprend sa référence, aucune détection avant la fin
[relais]    … pf-detect armé, émetteurs relayés
[relais]    … détection externe dji 5800.000 MHz, 20.0 MHz de large, -62 dB, SNR 18 dB, conf 0.70 (vidéo DJI (forme du spectre) · ≈ 120 m ± 60 m)
[relais]    … relais externe … | envoyés : detection 12 | perdus 0 | …
```

Sur la plateforme, que j'ouvre dans mon navigateur : le poste « SDR hackdrone » posé à sa position, une piste par émetteur, et pour la cible principale un anneau autour du poste qui montre la distance estimée.

## Ce que le relais lit et envoie

Champs lus dans `/api/state` :

- `spectrum.state` (`armed` attendu), `spectrum.t`, `spectrum.t_rx`
- `spectrum.emitters[]` : `f_center_hz`, `bw_hz`, `p_dbm`, `excess_db`, `kind`, `stale`, `primary`, `signature`
- `state.verdict`, `state.detected`, `state.sources`, `state.range_m`, `state.range_sigma_m`
- `server.t`

| hackdrone annonce | La plateforme reçoit |
|---|---|
| signature `dji_video` | piste `dji` |
| émetteur large continu, sans étiquette | piste `unknown` |
| émetteur par salves (`bursty`) qui n'est pas la cible principale | `wifi`, écarté sauf `--envoyer-wifi` |
| cible principale vue par la fusion | distance et incertitude (`range_m`, `range_sigma_m`) |
| verdict `confirmed` | confiance relevée et mention « confirmé par le radar » |
| émetteur `stale` | rien |

Une détection part par émetteur et par seconde, avec la vitesse radiale et l'origine de la distance (passif, radar ou les deux). Le spectre part en continu, une image par bande. Avec la capture I/Q, l'analyse (`spectrum.emitters[].analysis`) et un extrait I/Q par émetteur et par minute partent aussi. La plateforme n'ouvre une piste qu'à partir de 10 dB de dépassement (`excess_db`).

## Si ça ne marche pas

| Ce que tu vois | Cause et remède |
|---|---|
| `Dépôt hackdrone introuvable` | renseigner `DOSSIER_HACKDRONE` |
| `hackdrone s'est arrêté (code N)` | lire les lignes `[hackdrone]` : récepteur absent, bibliothèque Tektronix manquante, port déjà pris |
| `pf-fusion injoignable` qui dure | hackdrone n'a pas démarré, ou `PORT_TABLEAU` est faux |
| `pf-detect ne publie plus` | `pf-detect` s'est arrêté alors que `pf-fusion` tourne encore : lire les lignes `[hackdrone]`, puis relancer |
| `CONNEXION REFUSÉE : jeton refusé` | je dois supprimer `jeton.txt` et relancer pour ressaisir le jeton |
| `serveur injoignable ou perdu` | pas d'accès Internet sortant vers la plateforme |
| Poste sur la carte, aucune piste | émetteur sous 10 dB, ou seulement des salves ; comparer avec `curl -s http://127.0.0.1:8000/api/state` |
| Sous macOS, `OSError: Message too long` côté hackdrone | `sudo sysctl -w net.inet.udp.maxdgram=65535`, puis relancer |

## État connu du kit

Essayé le 12 décembre sur un Mac : lancement unique avec hackdrone en simulation, arrêt propre des deux, détections reçues par un serveur d'essai, connexion et position vérifiées sur la plateforme réelle. Jamais essayé avec un vrai RSA306B ou HackRF, ni sous Linux : le premier lancement réel est le tien.

## Pour finir

Dis-moi en quelques lignes : le résultat des tests du kit, quel dossier hackdrone et quelle source ont servi, les lignes du journal qui prouvent l'envoi, ce que tu n'as pas pu vérifier, et tout ce que tu as laissé tourner.
