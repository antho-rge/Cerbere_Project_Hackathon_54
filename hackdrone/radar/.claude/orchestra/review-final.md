# Revue adversariale FINALE — dépôt `radar` (`main` @ `0c200fe`) vs `docs/SPEC.md`

- **Branche / commit audités** : `main` (`0c200fe`), plage analysée en priorité : `0df8991..0c200fe` + vérification complète des 25 constats de `.claude/orchestra/review-mvp.md`.
- **Exécution `uv run pytest -q`** : **414 succès, 4 ignorés** (218,36 s) — les 4 tests ignorés sont dans `tests/test_plot.py` (`matplotlib` absent du venv par défaut).
- **Méthode** : audit ligne par ligne de tous les fichiers ajoutés/modifiés (`channelizer.py`, `doppler.py`, `tracker.py`, `hackrf_tx.py`, `pipeline.py`, `sources.py`, `sim.py`, `config.py`, `messages.py`, `diag.py`, `calibrate.py`, `plot.py`, `scripts/pi_setup.sh`, `tools/*`, `tests/*`), inspection de `bundle/rtl-sdr-blog-master.tar.gz` (`CMakeLists.txt`, `src/CMakeLists.txt`, `src/rtl_sdr.c`), et reproduction empirique de chaque constat par scripts Python isolés dans `/tmp` (aucun fichier du dépôt modifié, aucun binaire matériel exécuté).

---

## 1. Vérification des 25 corrections de la revue MVP (`review-mvp.md`)

| Statut | Constats | Détails |
|---|---|---|
| **Corrigés et vérifiés sans régression** | `#3`, `#4`, `#5`, `#8`, `#9`, `#10`, `#11`, `#12`, `#13`, `#14`, `#16`, `#18`, `#19`, `#20`, `#21`, `#22`, `#23`, `#24` | Boucle alpha-bêta 2e ordre + retrait DC + contrôle périodique : invariance bit-à-bit (`rel_err = 0.00e+00`) entre `1×2 s`, `10×0,1 s` et `100×0,01 s`, `20/20` détections sur `weak −70 dBc` même à `500 Hz/s` de dérive. Contrat UDP §4 strictement conforme (fixtures octet pour octet). Sécurité TX `SIGTERM`/`SIGHUP`/`kill -9` (`PR_SET_PDEATHSIG`) et `atexit` vérifiées (`_read_stderr` maintient la référence tant que le sous-processus vit). |
| **Corrigés avec trou résiduel** | `#1` (voir **F5**), `#2` (voir **F3**), `#6` (voir **F4**), `#7` (voir **F7**), `#15` (voir **F8**), `#25` (voir **F11**) | Voir les constats détaillés ci-dessous. |
| **NON corrigé** | **`#17`** (voir **F1**) | `scripts/pi_setup.sh` n'a reçu aucun commit depuis `95284ed` (L8). |

---

## 2. Synthèse des nouveaux constats et résidus

| Gravité | Nombre | Constats |
|---|---|---|
| **Haute** | 2 | **F1** `scripts/pi_setup.sh` : conflit `librtlsdr` Debian vs `/usr/local` jamais corrigé (`#17`) · **F2** `wide3` : 3e ton à `+400 kHz` = 1er repli CIC (`100 kHz`) avec `+500 kHz` ⇒ −36 dBc et aveuglement `slow_clutter` / fausses alarmes `calibrate` |
| **Moyenne** | 5 | **F3** `pipeline.py` : `ValueError` non interceptés dans `radar run` (`--notch` couvrant la bande, `tx.start()`) · **F4** `sources.py` : `proc.wait()` sans timeout dans `RtlSdrSource.close()` (blocage infini en état `D` USB) · **F5** `sources.py`/`diag.py` : `RTL_MIN_MANUAL_GAIN = 0.05` laisse `[0,05 ; 0,1)` en AGC · **F6** `channelizer.py` : `_stronger_elsewhere` sans compensation de chute CIC · **F7** `plot.py` : `radar plot *.cu8` ignore encore `*.cu8.json` |
| **Basse** | 5 | **F8** `sim.py` : `--config` absent non intercepté (`#15`) · **F9** `diag.py`/`plot.py` : `FloorEstimator` et spectrogramme ignorent `--notch` (+ limite lobes Hann à > 45 dB de 50 Hz) · **F10** `tracker.py` : `sign_source` non remis à `"none"` si non confirmé · **F11** Tests faibles / angles morts (`confirm` en `replay`, `read_timeout_s`, `wide3` sans ppm, `#25.1/#25.2`) · **F12** `docs/RUNBOOK.md` obsolète |

---

## 3. Constats détaillés

### Gravité HAUTE

#### F1 — `scripts/pi_setup.sh:48,56-66,85-90` (constat `#17` non corrigé)
- **Gravité** : **haute** (risque bloquant à l'installation sur la Raspberry Pi 4 demain matin)
- **Explication** : `scripts/pi_setup.sh` n'a pas été retouché depuis L8 (`95284ed`). L'étape 1 installe le paquet Debian `rtl-sdr` (`/usr/bin/rtl_sdr`, `/usr/lib/aarch64-linux-gnu/librtlsdr.so.0` sous Debian 12 Bookworm ou `.so.2` sous Debian 13 Trixie). Lorsque `has_v4_driver()` échoue (cas normal sous Bookworm), l'étape 2 compile `bundle/rtl-sdr-blog-master.tar.gz` — qui installe `/usr/local/lib/librtlsdr.so.0` (`CMakeLists.txt:45` : `MAJOR_VERSION 0`) et `/usr/local/bin/rtl_sdr` — **sans purger** les paquets système `rtl-sdr` / `librtlsdr0` / `librtlsdr2`. Sur Debian aarch64, `/etc/ld.so.conf.d/aarch64-linux-gnu.conf` est chargé alphabétiquement **avant** `libc.conf` (`/usr/local/lib`). Par conséquent :
  1. `has_v4_driver()` (ligne 58 : `ldconfig -p | awk '/librtlsdr.so/{print $NF; exit}'`) continue de lire uniquement `/usr/lib/aarch64-linux-gnu/librtlsdr.so.0` (ancien pilote) et échoue même après une compilation réussie.
  2. Les binaires `rtl_sdr` et `rtl_test` chargent l'ancienne `librtlsdr.so.0` sans support du tuner R828D Blog V4 (et sous Trixie, `/usr/bin/rtl_sdr` cherche `.so.2` alors que `rtl-sdr-blog` produit `.so.0`).
- **Scénario concret vérifié** : Vérifié par `git log -- scripts/pi_setup.sh` (aucun changement depuis `95284ed`), lecture de `scripts/pi_setup.sh:48,58,87-90`, et inspection de `bundle/rtl-sdr-blog-master.tar.gz` (`CMakeLists.txt:45`, `src/CMakeLists.txt:25` confirmant `SOVERSION 0`). Parade immédiate demain matin : purger `rtl-sdr` et `librtlsdr*` avant `make install` si la compilation V4 est déclenchée.

#### F2 — `src/radar/config.py:32-36` et `src/radar/channelizer.py:290-300`
- **Gravité** : **haute** (erreur de plan de fréquences / DSP dans le nouveau profil `wide3`)
- **Explication** : Le nouveau profil B4 `wide3` place ses trois tons à `868,950`, `869,850` et `869,950 MHz` (`rx_offsets_hz = -500 kHz, +400 kHz, +500 kHz`). Le 3e ton (`+400 kHz`) est espacé d'exactement **`100 kHz = stage1_rate`** du ton haut (`+500 kHz`). Or, après décimation de l'étage 1 à `100 kHz`, tout multiple de `100 kHz` se replie exactement sur la porteuse utile :
  - Pour `wide` (`Δf = 1 MHz`, 10e repli CIC), le CIC d'ordre 3 rejette l'autre ton à `~−98 dBc`.
  - Pour `wide3` (`100 kHz`, **1er repli CIC**), la réjection CIC d'ordre 3 n'est plus que de **`−45,1 dBc` à `CFO = −15 kHz`** et **`−36,1 dBc` à `CFO = −20 kHz`** (et symétriquement pour `+400 kHz` replié sur `+500 kHz` à `CFO = +15 / +20 kHz`, valeurs dans la plage `±20 kHz` du §5.3).
  Sur matériel réel, les horloges d'échantillonnage HackRF/RTL-SDR diffèrent de ~20 à 40 ppm (SPEC §5.4 : ~20 ppm), soit un battement de **2 à 4 Hz** à `−36 dBc` (`+45` à `+50 dB` au-dessus du bruit !) dans l'enveloppe `|z_k|`, qui tombe directement dans la bande `slow_clutter` (`[4 ; 11,6 Hz]`) ou dans la bande de recherche de `radar calibrate` (`f_min = 2,9 Hz`). Déplacer le 3e ton de seulement 50 kHz vers `869,800 MHz` (`rx +350 kHz`, `tx +125 kHz`, toujours multiple de `25 kHz` ⇒ `m = 5` dans `txgen`, mais espacé de `150 kHz` ≠ multiple de `100 kHz`) élimine entièrement le problème.
- **Scénario concret vérifié** (`/tmp/check_wide3_alias.py`, `/tmp/audit_deep_dsp.py`) :
  - `wide3`, cible `approach` à `−60 dBc`, `v_min = 2,0 m/s`, `CFO = −20 kHz` (ou `+20 kHz`, ou `−15 kHz`), `40 ppm` (battement `4,0 Hz`) : **0/20 trames détectées (`20/20 slow_clutter`)**, contre **20/20** en `wide` et **20/20** avec le 3e ton à `869,800 MHz` (`+350 kHz`).
  - `wide3`, `radar calibrate` (`v_min = 0,5 m/s` ⇒ `f_min = 2,9 Hz`), ciel **vide**, `CFO = −20 kHz`, `30 ppm` (battement `3,0 Hz`) : **20/20 fausses détections à `SNR = 45,0–46,6 dB`** (contre **0/20** à `869,800 MHz`).
  - Même à exactement `20 ppm` (SPEC §5.4), `weak −70 dBc`, `CFO = −20 kHz` : perte de **3 à 4/20 trames** en `slow_clutter` (lobe Hann de la raie `2 Hz` à `−36,1 dBc` débordant sur `4 Hz`).

---

### Gravité MOYENNE

#### F3 — `src/radar/pipeline.py:446,467-472`
- **Gravité** : **moyenne**
- **Explication** : `cfg.validate()` ne vérifie pas que la bande Doppler reste non vide après application de `--notch` (ni que `tx_buffer_length` existe pour un `tx_sample_rate` personnalisé). Dans `pipeline.main()` :
  1. Ligne 470 : `run_pipeline()` n'est protégé que par `except RuntimeError`, pas `ValueError`. Une configuration `--notch` couvrant la bande Doppler (valide pour `cfg.validate()`) laisse `radar run --tx` démarrer l'émission HackRF et le RTL-SDR, lire le premier bloc, puis crasher sur un traceback `ValueError` non géré (code 1 au lieu d'un refus de configuration code 2 avant émission).
  2. Ligne 446 : `tx.start()` n'intercepte que `(RuntimeError, OSError)` au lieu de `(RuntimeError, OSError, ValueError)` (comme `hackrf_tx.py:243`).
- **Scénario concret vérifié** (`/tmp/audit_checks.py`, `/tmp/audit_extra.py`) :
  - `python -m radar run --source sim --no-realtime --max-seconds 0.5 --v-min 2 --v-max 4 --notch 14,20 --port 59999` → code 1 avec traceback `ValueError: bande Doppler entièrement couverte par --notch`.
  - `python -m radar run --source sim --no-realtime --max-seconds 0.2 --tx --config bad_txrate.json` (`tx_sample_rate=3000000`, décalage `1000 Hz` ⇒ `m = 375 > 125`) → code 1 avec traceback `ValueError: aucune longueur de tampon ≤ 125×131072...`.

#### F4 — `src/radar/sources.py:332`
- **Gravité** : **moyenne** (risque terrain sur gel USB Raspberry Pi 4)
- **Explication** : Dans `RtlSdrSource.close()`, après expiration du `SIGINT` (2 s) et appel à `proc.kill()`, la ligne 332 appelle `proc.wait()` **sans timeout** (contrairement à `hackrf_tx.py:188` qui borne à `timeout=5.0`). Sur Pi 4, quand un dongle RTL-SDR gèle côté pilote noyau USB (`D` state, *uninterruptible sleep*), `SIGKILL` ne termine pas le processus avant le débranchement USB. Comme `pipeline.py:481` exécute `_close_all(tx, source, recorder, udp)` avec `SIGINT`/`SIGTERM`/`SIGHUP` mis à `SIG_IGN` (lignes 371-378), `source.close()` bloque indéfiniment : `tx.stop()` s'est heureusement déjà exécuté en premier, mais `recorder.close()` **n'est jamais atteint** (perte du dernier `slow_*.npz` tamponné et de `iq.cu8.json`) et Ctrl-C ne répond plus.
- **Scénario concret vérifié** : Comparaison directe de `sources.py:328-332` (`proc.wait()`) avec `hackrf_tx.py:187-190` (`proc.wait(timeout=5.0)`) et `pipeline.py:368-383,481` ; un blocage noyau sur le dongle (cas même visé par `RTL_READ_TIMEOUT_S = 3.0`) garantit le blocage définitif de `close()`.

#### F5 — `src/radar/sources.py:33,59-65` et `src/radar/diag.py:129` (résidu `#1`)
- **Gravité** : **moyenne**
- **Explication** : `RTL_MIN_MANUAL_GAIN = 0.05` laisse passer tout `rx_gain_db` dans `[0,05 ; 0,1)` tel quel dans `-g`. Or le vrai `rtl_sdr` (`bundle/rtl-sdr-blog-master.tar.gz:src/rtl_sdr.c:137`) calcule `gain = (int)(atof(optarg) * 10);` (troncature entière vers zéro, reproduite à l'identique dans `tools/fake_rtl_sdr.py:37`), donc toute valeur `< 0,1` donne `gain == 0` ⇒ **AGC automatique activé**. Le seuil correct est `0.1` (non `0.05`).
- **Scénario concret vérifié** (`/tmp/audit_checks.py`) : `rtl_gain_arg(0.05)` renvoie `'0.05'`, `rtl_gain_arg(0.09)` renvoie `'0.09'` → dans `rtl_sdr.c` et `fake_rtl_sdr.py`, `int(0.09 * 10) == 0` active l'AGC.

#### F6 — `src/radar/channelizer.py:150-160`
- **Gravité** : **moyenne**
- **Explication** : Le contrôle périodique `_stronger_elsewhere()` calcule `P = self._spectrum(buf)` sur le signal de l'étage 1 **avant** compensation de la chute du CIC d'ordre 3 (`_boxcar_gain(f, 24, 2.4e6)**3`). Or à `±38–40 kHz`, le CIC atténue le ton suivi de **−6,5 à −7,3 dB** par rapport au centre `0 Hz`. Un parasite situé près de `0 Hz` qui n'est que **+3 à +4 dB** plus fort en RF dépasse donc le seuil de `+10 dB` (`CHECK_STRONGER_DB`) dans `P` et fait décrocher le canaliseur du ton utile vers le parasite.
- **Scénario concret vérifié** (`/tmp/audit_deep_dsp.py`) : Ton utile à `+38 kHz` (`−12 dBFS`) + parasite CW apparu à `t = 0,5 s` à `0 Hz` et `−8 dBFS` (seulement `+4 dB` au-dessus du ton en RF) → au bloc 10, `locked0` passe à `False` et au bloc 11 le canaliseur s'accroche sur le parasite à `0,0 Hz`.

#### F7 — `src/radar/plot.py:284-286` (résidu `#7`)
- **Gravité** : **moyenne**
- **Explication** : `radar plot fichier.cu8` appelle `config_from_args(args)` au lieu de `_config_for_replay(args, path)` (corrigé dans `pipeline.py` pour `radar replay` et `radar run --source file`). Il ignore donc les métadonnées `<fichier>.cu8.json` (et `config.json`) et applique le profil `wide` par défaut sur un enregistrement `legal`, `wide3` ou `cw`.
- **Scénario concret vérifié** (`/tmp/audit_checks.py`) : Un fichier généré par `radar sim --profile legal --scenario approach --echo-dbc -50 --seconds 2 --out legal.cu8` puis passé par le chemin `plot.py` (`config_from_args` ⇒ `wide`) produit **0/12 détections (`100 % unlocked`)** et des courbes vides.

---

### Gravité BASSE

#### F8 — `src/radar/sim.py:387-392` (résidu `#15`)
- **Gravité** : **basse**
- **Explication** : Contrairement aux 6 sous-commandes corrigées pour `#15`, `sim.main()` n'intercepte toujours que `ValueError` (pas `OSError`) autour de `config_from_args(args)`.
- **Scénario concret vérifié** (`/tmp/audit_checks.py`) : `python -m radar sim --config /tmp/does_not_exist_xyz.json --out /tmp/x.cu8` termine en code 1 avec un traceback brut `FileNotFoundError` au lieu d'un message français et code 2.

#### F9 — `src/radar/diag.py:230`, `src/radar/plot.py:103` et `src/radar/doppler.py:73-77`
- **Gravité** : **basse** (risque terrain modéré sur alimentation secteur bruitée)
- **Explication** :
  1. `FloorEstimator.floor_dbc()` (`diag.py:230`) et `doppler_spectrogram()` (`plot.py:103`) calculent le bruit médian sur `band_lo:band_hi` sans utiliser `dp.noise_bins`, ignorant donc `cfg.notch_hz` bien que `radar check` accepte `--notch`.
  2. (Limite documentée dans `DECISIONS.md` mais à garder en tête sur la Pi 4) : avec `--notch 50,100` (demi-largeur `3,9 Hz`), une ondulation secteur 50 Hz de 1 % (`m = 0,01`, raie à `47 dB` SNR) fuit par les lobes secondaires de Hann (`−31 dB` à `±4,7 Hz`) au-dessus du seuil de `13 dB` et crée des fausses détections à `54,7 Hz`.
- **Scénario concret vérifié** (`/tmp/audit_extra.py`, `/tmp/audit_deep_dsp.py`) : Avec deux raies 50/100 Hz (`m = 0,003`), `FloorEstimator` remonte le plancher de `+0,98 dB` malgré `notch_hz=(50.0, 100.0)` ; avec une raie 50 Hz `m = 0,01` (`47,0 dB`), `DopplerProcessor(notch_hz=(50, 100))` détecte faussement à `+54,7 Hz` (`SNR = 15,5 dB`).

#### F10 — `src/radar/tracker.py:69-70`
- **Gravité** : **basse**
- **Explication** : Lorsqu'une détection est supprimée par `MOfNConfirmer` (`detected=False`, `reason="unconfirmed"`), `sign_source` n'est pas réinitialisé à `"none"` (contrairement à `DopplerProcessor` pour toutes les autres non-détections). Sans effet sur le contrat UDP §4 (`sign_source` n'y figure pas), mais incohérent dans `detections.jsonl`.
- **Scénario concret vérifié** (`/tmp/audit_checks2.py`) : `MOfNConfirmer(3, 5)(Detection(1.0, True, 29.0, -5.0, 20.0, 25.0, 1.5, sign_source="mt"))` rend `detected=False, reason='unconfirmed', sign_source='mt'`.

#### F11 — Tests qui ne testent pas ce qu'ils prétendent et angles morts (`tests/test_pipeline.py:110-115,427-443,667-691`, `tests/test_sources.py:284-292`, `tests/test_bonus_dsp.py:77-92`)
- **Gravité** : **basse** (impact indirect : a laissé passer **F2** et **F7**)
- **Scénarios concrets vérifiés** :
  1. `tests/test_pipeline.py:667-691` (`test_cli_run_and_replay_with_confirm`) : lance `--confirm 3/5` uniquement sur `--scenario empty` (0 détection avec ou sans confirmation) ; aucun test du dépôt n'exerce `replay_slow(..., confirm=...)` sur de vraies détections ni la remise à zéro de l'historique sur discontinuité.
  2. `tests/test_sources.py:284-292` (`test_rtl_source_read_timeout`) : ne teste que `start_timeout_s` (processus muet dès le début), jamais `read_timeout_s` (gel en cours de flux après bascule `_got_data = True`).
  3. `tests/test_bonus_dsp.py:77-92` (`test_three_tones_approach_m60_vs_wide`) : n'utilise que `IQSimulator` (0 ppm d'écart d'horloge TX/RX et `cfo = 7,3 kHz`), manquant complètement le repli CIC `100 kHz` de `wide3` (**F2**).
  4. `tests/test_pipeline.py:110-115` (`#25.1`, marge `0,5 s` > durée du test) et `tests/test_pipeline.py:427-443` (`#25.2`, 50× le même bloc sans sinks) sont restés inchangés depuis la revue MVP.
  5. `tests/test_plot.py` : 4 tests ignorés faute de `matplotlib` et aucun test de `radar plot legal.cu8` (masquant **F7**).

#### F12 — `docs/RUNBOOK.md:42-46,196,368,373,416,442,450`
- **Gravité** : **basse**
- **Explication** : `docs/RUNBOOK.md` reflète l'état antérieur aux corrections (`0df8991`) : il affirme encore que `SIGTERM` laisse `hackrf_transfer` tourner, que `radar run --tx` produit un traceback si le HackRF manque, que `--notch` et `radar plot` ne sont pas implémentés et que `fake_rtl_sdr` ignore `-g`.
- **Scénario concret vérifié** : Lecture directe des lignes 42-46, 196, 368, 373, 442 et 450 de `docs/RUNBOOK.md`.

---

## 4. Contrat UDP §4 et risques terrain demain matin (Raspberry Pi 4)

- **Contrat UDP §4** : **100 % conforme**. Clés exactes dans l'ordre, pas de `NaN`/`Infinity`, couplage `range_m`/`range_sigma_m` null, `range_m ≥ 0`, `doppler_hz = v_radial_mps = 0.0` et `range_m = null` si non détecté (y compris avec `--confirm`, `--notch`, `wide3`), signes opposés vérifiés, fixtures `fixtures/radar_messages.jsonl` identiques octet pour octet à SPEC §4.
- **Priorités avant le terrain demain matin** :
  1. **Corriger `scripts/pi_setup.sh` (`F1`)** : purger `rtl-sdr` et `librtlsdr*` avant d'installer `rtl-sdr-blog` dans `/usr/local`, sinon la Pi OS Bookworm risque de rester bloquée sur l'ancien pilote sans support Blog V4.
  2. **Ne pas utiliser `--profile wide3` en l'état (`F2`)** (ou déplacer le 3e ton de `869,850` à `869,800 MHz`). Les profils **`wide`** (défaut) et **`legal`** sont sains, robustes au continu DC, aux fortes dérives thermiques (jusqu'à 500 Hz/s) et aux rafales LoRa.
  3. **Protéger `RtlSdrSource.close()` avec un timeout sur `proc.wait(timeout=5.0)` (`F4`)** pour ne pas perdre les enregistrements `runs/` si le dongle USB gèle en état `D`.
  4. **Alimentation Pi 4** : alimentation 5 V / 3 A propre ou batterie pour éviter les raies 50/100 Hz > 45 dB au-delà de la limite de `--notch 50,100` (`F9`), et lancer les commandes longues dans `tmux`.
