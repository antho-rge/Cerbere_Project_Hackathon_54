# MORNING — chaîne RADAR

Dernière mise à jour : 12/12 04:45 — orchestrateur `orch-radar`.

**En bref : la spec est implémentée en entier sur `main`, testée de bout en bout sur simulateur (414 tests verts, Python 3.11/3.12, numpy 1.24/2.x), revue deux fois par un agent adverse (25 constats corrigés et revérifiés ; 12 constats de la 2e revue en cours de correction), bonus B1–B5 faits. Rien n'a jamais tourné sur le vrai matériel.** Le runbook du matin est `docs/RUNBOOK.md` (aide-mémoire en tête).

## Décisions à valider par Nathan
- Aucune décision bloquante. Toutes les décisions de la nuit sont dans `docs/DECISIONS.md` (une ligne chacune, préfixée par le lot).
- À savoir : l'émission par défaut est le profil `wide` (868,95 + 869,95 MHz) ; sans accord des organisateurs, ajouter `--profile legal` partout.

## Ce qui marche (sur `main`)
| Sous-commande | Rôle |
|---|---|
| `radar fake` / `radar listen` | messages UDP simulés (contrat gelé §4) / écoute + validation |
| `radar sim` / `radar budget` | fichier IQ simulé / bilan de liaison et portées |
| `radar txgen` / `radar tx` | fichier d'émission sans raccord / émission HackRF |
| `radar run` / `radar replay` | radar temps réel (rtl, sim, fichier ; `--tx`, `--record`, `--record-iq`, `--mirror`) / rejeu |
| `radar gain-scan` / `check` / `calibrate` | mise en route : gain, « isolomètre », calibration de distance |
| `radar plot` | figures d'un enregistrement (`uv sync --extra plot`) ; exemples dans `docs/figures/` |

Options bonus (désactivées par défaut) : `--confirm 3/5` (publie une détection seulement si 3 des 5 dernières trames concordent : moins de fausses alarmes), `--notch 50,100` (ignore les raies secteur ; tient jusqu'à ~40 dB), profil `wide3` (trois tons, gain de précision faible), scénario simulé `lora` (rafales LoRa/Meshtastic : aucune dégradation mesurée).

Résultats de bout en bout sur simulateur (`docs/E2E_RESULTS.md`) :

| Scénario | Détection | Erreur Doppler | Erreur distance médiane | Signe |
|---|---|---|---|---|
| approach −60 dBc (`wide`) | 100 % | 0,03 Hz | 0,66 m | 100 % |
| weak −70 dBc (limite de détection) | 100 % | — | 2,8 m | ok |
| recede −60 dBc | 100 % | — | — | 100 % négatif |
| approach `legal` −60 dBc | — | — | 3,8 m | — |
| empty 30 s / hover / walker | 0 fausse détection | | | |

Charge : traitement seul ≈ ×25 temps réel sur le PC (≈ 4 % d'un cœur) ; estimation Pi 4 : 20–35 % d'un cœur (non mesuré).

Robustesse ajoutée après la revue adverse (`.claude/orchestra/review-mvp.md`) :
- **sécurité émission** : `kill`, coupure SSH (SIGHUP), `kill -9` du parent ⇒ `hackrf_transfer` s'arrête (testé avec le faux binaire) ; l'ampli exige `--allow-amp` ; `radar run --tx` s'arrête si l'émetteur meurt ;
- `rtl_sdr -g 0` = AGC : un gain 0 dB est envoyé en `-g 0.1` ; `gain-scan` ne recommande jamais 0 ;
- lecture rtl_sdr avec délai d'attente (clé USB gelée ⇒ erreur claire) ;
- channelizer : retrait du continu (résidu DC du RTL-SDR), boucle de suivi du 2e ordre (dérive à froid jusqu'à 200 Hz/s sans fausse raie), ré-acquisition si un parasite avait été accroché avant l'allumage de l'émetteur.

## Comment lancer
```bash
cd ~/hackdrone/radar
uv sync                 # (uv sync --extra plot pour radar plot)
uv run pytest -q        # ~2 min
uv run radar --help
```
Sur la Pi (sans uv) : `scripts/radar <sous-commande>` ; installation : `scripts/deploy_pi.sh pi@radar-pi.local` puis `bash scripts/pi_setup.sh` sur la Pi (`bundle/` contient le pilote rtl-sdr-blog et les roues numpy aarch64, pour une Pi sans Internet).

## Démo (sans matériel)
```bash
uv run radar listen --port 5005 --validate          # terminal 1 (seulement si la fusion n'écoute pas déjà sur 5005)
uv run radar run --source sim --scenario flyby       # terminal 2 : lignes DET, Doppler ≈ ±29 Hz, distance qui décroît puis croît
uv run radar fake --scenario flyby --loop            # variante sans traitement du signal (messages seulement)
```
Comme sur la Pi, avec les faux binaires :
```bash
FAKE_RTL_FAST=1 RADAR_RTL_SDR_BIN=$PWD/tools/fake_rtl_sdr.py RADAR_HACKRF_BIN=$PWD/tools/fake_hackrf_transfer.py \
  uv run radar run --tx --max-seconds 10
```

## Démo / mise en route avec le matériel
Suivre `docs/RUNBOOK.md` (étapes 0 à 7). Les commandes clés : `pi_setup.sh` → `gain-scan` (TX éteint puis allumé, `--save`) → `check --seconds 30` (déplacer les antennes pour faire baisser le niveau direct, plancher ≤ −70 dBc) → `calibrate --true-range 10` → `run --tx --record --host PC_IP`.
Toujours arrêter l'émetteur avec Ctrl-C, vérifier `pgrep -a hackrf_transfer`.

## À valider avec le matériel (jamais testé)
Spec §7 : puissance réelle du HackRF à `-x 30` ; écart de fréquence HackRF/RTL réel et dérive à chaud ; couplage direct et isolation (fixe la portée : ~10 m à −27 dB, ~20 m à −40 dB, ~35 m à −50 dB) ; bruit de phase/amplitude réels (plancher en dBc) ; raccord du fichier rejoué (pas de raie à ~3 Hz) ; support V4 de rtl-sdr sur la Pi ; charge CPU de la Pi ; SER réelle des drones ; biais de distance (calibration) ; parasites 50/100 Hz.

## Problèmes connus / limites
- **Ne pas utiliser `--profile wide3` avant la correction en cours** (3e ton sur un repli du CIC : fausses raies avec un écart d'horloge réel). `wide` (défaut) et `legal` sont sains.
- **`pi_setup.sh` (correction en cours)** : sur Raspberry Pi OS Bookworm, la compilation du pilote V4 peut coexister avec le `librtlsdr` Debian et `rtl_sdr` charger l'ancien. Parade manuelle : `sudo apt-get purge -y rtl-sdr librtlsdr0 librtlsdr-dev` avant de relancer `pi_setup.sh`, puis `rtl_test -t` doit afficher « RTL-SDR Blog V4 Detected ».
- Le radar ne voit que ce qui s'approche ou s'éloigne (> 2 m/s) ; vol stationnaire ou passage de travers ⇒ `detected:false` (attendu).
- Distance bruitée près du seuil (σ ≈ 5 m à 13 dB de SNR, 1 m à 30 dB) : c'est la physique (§3.3) ; la fusion doit lisser (`range_sigma_m` est fourni).
- Sans distance (profil `cw`, ou SNR < 10 dB sur un ton), le signe du Doppler peut être `default` (approche supposée) : peu fiable.
- Un très gros biais de calibration négatif (> distance de la cible) peut inverser le signe (`mt`) : documenté dans DECISIONS ; recalibrer si les antennes bougent.
- `docs/SPEC.md` §5.4 étape 4 décrit l'ancien suivi de fréquence (1er ordre) ; le code utilise désormais une boucle du 2e ordre (voir DECISIONS `[fix-chan]`).
- Tests de performance sensibles à la charge machine (ils mesurent le temps CPU, mais un échec isolé sous forte charge n'est pas un bug).

## Interface avec la fusion (vérifiée)
- 176/176 messages réels de `radar run` / `radar fake` acceptés par le décodeur de la fusion (`pf.contract.decode`).
- Même convention de signe des deux côtés (approche ⇒ `doppler_hz > 0`, `v_radial_mps < 0`) : `pf-fusion --radar-v-sign 1` (défaut) est correct.

## En cours cette nuit
- Corrections de la 2e revue (`.claude/orchestra/review-final.md`) : `pi_setup.sh`, `wide3`, petites robustesses (fermeture rtl_sdr bornée, seuil du gain 0,1 dB, etc.).

## Décisions de la nuit
Voir `docs/DECISIONS.md` ; résultats chiffrés dans `docs/E2E_RESULTS.md`.
