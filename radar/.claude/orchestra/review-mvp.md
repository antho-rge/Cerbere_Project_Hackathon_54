# Revue adversariale — dépôt `radar` (branche `main`) vs `docs/SPEC.md`

- **Branche auditée** : `main` (`/home/nathan/hackdrone/radar`)
- **Exécution `uv run pytest -q`** : **1 échec, 266 succès** (160,7 s) — échec sur `tests/test_sim.py::test_speed_at_least_twice_realtime` (`3 s de signal en 1.74 s`, soit ×1,72 < ×2,0).
- **Méthode** : lecture complète de `docs/SPEC.md`, `docs/DECISIONS.md`, tous les modules `src/radar/*.py`, `tools/*.py`, `scripts/*`, `fixtures/*`, `tests/*.py`, inspection de `rtl-sdr-blog-master/src/rtl_sdr.c` dans `bundle/rtl-sdr-blog-master.tar.gz`, et vérifications empiriques par scripts Python dans `/tmp` (aucun binaire matériel réel exécuté, aucun fichier du dépôt modifié).

## Synthèse par gravité

| Gravité | Nombre | Constats |
|---|---|---|
| **Haute** | 8 | `#1` `-g 0` = AGC sur vrai `rtl_sdr` · `#2` `radar run --tx` contourne `--allow-amp`, omet l'avertissement RF et crashe sur `tx.start()` · `#3` `radar run --tx` ne surveille pas la mort de `hackrf_transfer` · `#4` Repliement DC en profil `legal` → 81–100 % fausses détections · `#5` Artefact 10 Hz du canaliseur sous dérive CFO → fausses détections & aveuglement `slow_clutter` · `#6` `RtlSdrSource` sans timeout USB / race Ctrl-C / `rx_sample_rate` figé · `#7` `radar replay *.cu8` ignore `*.cu8.json` · `#8` `test_speed_at_least_twice_realtime` échoue sur `main` |
| **Moyenne** | 9 | `#9` Crash `IndexError` `doppler.py` si `f_max < 4 Hz` & `slow_clutter` inactif en `calibrate` · `#10` `range_m` négatif avec `range_offset_m < 0` & inversion de signe sous biais de fouillis négatif · `#11` Trous du contrat UDP §4 (`messages.py`) · `#12` Accrochage bloqué sur parasite faible puis TX allumé · `#13` Tons dupliqués acceptés / corruption `profile` `--config`+`--profile` / désaccord `slow_rate` · `#14` `replay_slow` réutilise un mauvais `t0` sur fichiers discontinus · `#15` Tracebacks `FileNotFoundError` non gérés sur `--config` absent · `#16` `diag.py` (`frame_len > slow_rate` & Ctrl-C dans `gain-scan`) · `#17` Conflit `librtlsdr` Debian vs `/usr/local` dans `pi_setup.sh` |
| **Basse** | 8 | `#18` Interpolation parabolique `_acquire` non bornée · `#19` `txgen` liste vide / amplitude ≤ 0 · `#20` `Target.velocity_at` après clamp à 1 m · `#21` `iqformat` `RuntimeWarning` sur `NaN` · `#22` `_slow_step` figé à 1000 Hz · `#23` `t0 == 0.0` écrasé dans `main_replay` · `#24` `fake_udp` cadencé sur `time.time()` · `#25` Tests qui ne testent rien & angles morts |

---

## Gravité HAUTE

### #1 — `src/radar/sources.py:187`, `src/radar/diag.py:20`
- **Gravité** : **haute**
- **Explication** : `RtlSdrSource.build_command()` formate le gain avec `"-g", f"{self.cfg.rx_gain_db:g}"`, ce qui produit `"-g", "0"` lorsque `rx_gain_db == 0.0` (qui est la première valeur de `RTL_GAINS_DB` dans `diag.py:20`). Or dans le vrai `rtl_sdr` (vérifié dans `bundle/rtl-sdr-blog-master.tar.gz:rtl-sdr-blog-master/src/rtl_sdr.c:137,217-224`), `gain = (int)(atof(optarg) * 10); if (0 == gain) verbose_auto_gain(dev);` : **`-g 0` active l'AGC automatique**, et non un gain manuel de 0,0 dB (pour obtenir 0,0 dB manuel il faudrait p. ex. `-g 0.1`, qui passe `gain = 1 != 0` puis `nearest_gain(dev, 1) → 0`).
- **Scénario concret qui échoue** : Sur la Pi, `scripts/radar gain-scan --save` lance `rtl_sdr ... -g 0 -` pour la ligne `0.0 dB` : le récepteur passe en AGC (gain élevé). Si la fuite directe est forte, l'AGC écrête ou fausse la table ; pire, si `0.0 dB` est recommandé et sauvé dans `radar_calib.json`, `radar run` tourne ensuite en AGC, qui pompe le trajet direct et détruit la stabilité d'enveloppe `|z_k|`.

### #2 — `src/radar/pipeline.py:384-396`
- **Gravité** : **haute**
- **Explication** : Trois défauts graves sur `radar run --tx` :
  1. Ligne 392 : `tx = HackrfTx(cfg, allow_amp=cfg.tx_amp_enable)` passe `cfg.tx_amp_enable` au lieu de `bool(args.allow_amp)`. Cela court-circuite totalement le garde-fou SPEC §5.2 (« `-a 1` n'est accepté qu'avec `--allow-amp` »), alors que `hackrf_tx.py:139` le respecte.
  2. Lignes 393-396 : `tx.start()` n'est pas entouré d'un `try/except RuntimeError` ; lorsque `hackrf_transfer` est absent ou ne trouve pas de carte, `tx.start()` lève `RuntimeError`, qui remonte jusqu'au top-level en traceback brut (et les lignes 394-396 `if not tx.is_alive():` sont du code mort).
  3. Lignes 384-408 : `radar run --tx` n'affiche ni les fréquences, ni le gain TX, ni le rappel obligatoire SPEC §5.2 « émission RF : accord des organisateurs requis » avant d'émettre.
- **Scénario concret qui échoue** :
  - Vérifié : avec `amp.json` contenant `{"tx_amp_enable": true}`, `radar run --source sim --no-realtime --max-seconds 0.2 --tx --config amp.json` (sans `--allow-amp`) lance `hackrf_transfer ... -a 1 -x 30` (code 0) sans afficher d'avertissement RF.
  - Vérifié : avec `FAKE_HACKRF_FAIL=noboard`, `radar run --source sim --max-seconds 0.2 --tx` crashe avec un traceback `RuntimeError` non intercepté.

### #3 — `src/radar/pipeline.py:210-238,415-416`
- **Gravité** : **haute**
- **Explication** : Dans `radar run --tx`, l'état du sous-processus émetteur `tx.is_alive()` n'est jamais vérifié pendant l'exécution de `run_pipeline()`. La ligne 415 ne le teste qu'après la sortie de `run_pipeline` (donc seulement à Ctrl-C en fonctionnement continu).
- **Scénario concret qui échoue** : Sur Raspberry Pi 4 (micro-coupure d'alimentation USB lorsque HackRF et RTL-SDR tournent ensemble), `hackrf_transfer` meurt en cours de démo. `radar run --tx` continue indéfiniment à tourner et à envoyer `detected:false` (`unlocked`) sur le port 5005 sans jamais alerter ni s'arrêter jusqu'à l'intervention manuelle.

### #4 — `src/radar/channelizer.py:252-261`
- **Gravité** : **haute**
- **Explication** : Le canaliseur ne retire pas la composante continue (DC) du RTL-SDR avant l'étage 1. En profil `legal` (`o_k = ±120 kHz`), le résidu DC du RTL-SDR se retrouve après mélange à `∓120 kHz`, qui n'est **pas** un zéro du filtre CIC de longueur 24 (`24 × 120 / 2400 = 1,2` période → atténuation seulement ≈ −45 dB, contre un zéro exact pour `±500 kHz` en `wide`), et se replie à `∓20 kHz` après décimation à 100 kHz. Quand `cfo_hz` est proche de `±20 kHz` (dans la plage ±20 kHz du §5.3), le DC replié tombe dans la bande passante de l'étage 2 (1 kHz) et bat avec la porteuse directe.
- **Scénario concret qui échoue** : Vérifié par simulation sur profil `legal`, scénario `empty` (aucune cible), `cfo_hz = -20 020 Hz` :
  - Avec un offset DC réaliste de `2 LSB` (−36 dBFS) : **35/43 trames (81 %)** sont faussement détectées comme un drone à `doppler_hz ≈ +20,0 Hz` (`v ≈ −3,45 m/s`, `SNR` jusqu'à `17,2 dB`).
  - Avec `5 LSB` : **43/43 trames (100 %)** en fausse alarme (`SNR 24,4 dB`).

### #5 — `src/radar/channelizer.py:98,182-195`
- **Gravité** : **haute**
- **Explication** : Le suivi de fréquence est purement proportionnel (`delta += 0.5 * f_res`) et appliqué par paliers discrets tous les blocs internes de 0,1 s (cadence 10 Hz). Sous une dérive linéaire de fréquence `D` (chauffe à froid HackRF/RTL-SDR : 50–200 Hz/s, soit 0,06–0,23 ppm/s), l'erreur de suivi en régime permanent est non nulle (`f_res ≈ D × 0,1 / 0,5`) et évolue en **dents de scie à 10 Hz**. La réponse en `sinc(f_res / 1000)` de la moyenne de l'étage 2 (plus le saut de compensation `g` à fort CFO) injecte directement une modulation d'amplitude parasite à 10 Hz (et harmoniques 20, 30 Hz) dans l'enveloppe `|z_k|`.
- **Scénario concret qui échoue** : Vérifié par simulation :
  - Avec `--v-min 1.0` (test terrain SPEC §9 étape 5) ou `--v-min 0.5` (défaut de `radar calibrate`), ciel vide (`empty`), `cfo_hz = 20 kHz` (ou même `0 Hz`), `cfo_drift_hz_s = 100 Hz/s` → **10/20 trames (50 %) en fausse détection à 10,0 Hz (`SNR 14,9 dB`)** ; à `200 Hz/s` → **20/20 (100 %, `SNR 22,5 dB`)**.
  - Avec `v_min = 2.0` par défaut et un vrai drone faible (`−70 dBc`, 29 Hz, SNR propre 18,3 dB) : à `drift = 100 Hz/s`, la raie parasite à 10 Hz provoque `3/20` rejets `slow_clutter` ; à `drift = 200 Hz/s`, elle **aveugle totalement le radar : 0/20 détections (`20/20 slow_clutter`)**.

### #6 — `src/radar/sources.py:173,186,198,238-250,266-286`
- **Gravité** : **haute**
- **Explication** : Plusieurs faiblesses de robustesse dans `RtlSdrSource` sur matériel réel :
  1. `_read_exact()` (lignes 238-249) fait un `proc.stdout.readinto()` bloquant sans aucun timeout ni thread lecteur tamponné (le pipe Linux par défaut fait 64 Ko = 13,6 ms à 4,8 Mo/s). Si le dongle RTL-SDR gèle sur USB (fréquent sur Pi 4), `radar run` ou `radar gain-scan` reste bloqué indéfiniment.
  2. `start()` (ligne 198) n'isole pas le sous-processus du groupe de processus terminal (`start_new_session=True`). Lors d'un Ctrl-C, `rtl_sdr` reçoit `SIGINT` directement et peut fermer `stdout` avant que Python ne lève `KeyboardInterrupt` : `_read_exact` voit EOF (`k == 0`) et lève `RuntimeError: rtl_sdr s'est arrêté (code 0)` → sortie en erreur (code 1) au lieu d'un arrêt propre (code 0).
  3. Lignes 173 et 186 : `RTL_SAMPLE_RATE = 2_400_000` est codé en dur au lieu de `cfg.rx_sample_rate`.
  4. `close()` (ligne 266) ne remet pas `self._proc = None` : tout appel ultérieur à `read()` lève `ValueError: I/O operation on closed file`.
- **Scénario concret qui échoue** :
  - Vérifié : `RadarConfig.from_profile("wide", rx_sample_rate=1_200_000)` passe `cfg.validate()`, mais `RtlSdrSource(cfg)` lance `rtl_sdr -s 2400000` et `run_pipeline` échoue immédiatement (`ValueError: débit de la source 2400000 ≠ rx_sample_rate 1200000`).
  - Vérifié : `src.read(2400); src.close(); src.read(2400)` lève `ValueError: I/O operation on closed file`.

### #7 — `src/radar/pipeline.py:428-443,470-478`
- **Gravité** : **haute**
- **Explication** : `_config_for_replay()` ne lit que `config.json` dans le répertoire parent (format `Recorder`), en ignorant complètement les métadonnées `<fichier>.cu8.json` écrites par `radar sim` (`sim.py:302`) et contenant `"config"`. De même, `radar run --source file --file x.cu8` n'exploite pas non plus les fréquences/profil de `x.cu8.json`.
- **Scénario concret qui échoue** : Vérifié : `radar sim --profile legal --scenario approach --echo-dbc -50 --seconds 2 --out legal.cu8` suivi de `radar replay legal.cu8` applique silencieusement le profil `wide` au lieu de `legal` → **0/12 détections, toutes les trames `(non accroché)`**.

### #8 — `tests/test_sim.py:168-176` (`src/radar/sim.py:144-190`)
- **Gravité** : **haute**
- **Explication** : Le test de performance `test_speed_at_least_twice_realtime` (critère d'acceptation SPEC §6.7 / §8 L2 : « cible ≥ 2× le temps réel sur le PC ») **échoue actuellement sur `main`** lors de `uv run pytest -q` : 3 s de signal sont générées en **1,74 s** (×1,72 temps réel < ×2,0). En cause : calculs `complex128` (`np.exp(1j * phi)` sur 24 000 échantillons + aller-retour `complex_to_cu8`/`cu8_to_complex` en `float64` par bloc de 10 ms).
- **Scénario concret qui échoue** : `uv run pytest -q` sur `main` retourne code 1 (`FAILED tests/test_sim.py::test_speed_at_least_twice_realtime - AssertionError: 3 s de signal en 1.74 s`).

---

## Gravité MOYENNE

### #9 — `src/radar/doppler.py:58-60`
- **Gravité** : **moyenne**
- **Explication** : `wide_min = max(self.f_min / 2.0, 4.0)` suivi de `wide = np.nonzero((self.freqs >= wide_min) & (self.freqs <= self.f_max))[0]` et `int(wide[0])` sans vérifier `wide.size > 0`.
  - Si `f_max < 4.0 Hz`, `band` est non vide mais `wide` est vide → crash `IndexError`.
  - Si `f_min < 4.0 Hz` (notamment dans `radar calibrate`, dont la valeur par défaut `--v-min 0.5` donne `f_min = 2,90 Hz`), `wide_lo > band_lo` : la règle `slow_clutter` (`self.freqs[i_wide] < self.f_min`) devient silencieusement impossible à déclencher.
- **Scénario concret qui échoue** : Vérifié : `cfg = RadarConfig.from_profile("wide", v_min_mps=0.2, v_max_mps=0.6); cfg.validate(); DopplerProcessor(cfg)` crashe avec `IndexError: index 0 is out of bounds for axis 0 with size 0`.

### #10 — `src/radar/doppler.py:208-220`
- **Gravité** : **moyenne**
- **Explication** :
  1. Ligne 216 : la porte `0.0 < r_est <= self.max_range` est testée *avant* l'ajout de `baseline_m / 2.0 + range_offset_m` (ligne 217). Avec un `range_offset_m` négatif (calibré sur fouillis fixe), `range_m` publié peut être **strictement négatif** (ou dépasser `max_range_m` si `range_offset_m > 0`).
  2. Lignes 208-213 : la correction `range_offset_m` est appliquée *après* le repliement `(-d_theta) % 2π` et le test `rho < R_u / 2`. Si le fouillis fixe induit un déphasage de référence négatif supérieur à la distance réelle (ex. biais −15 m pour une cible à 10 m), `rho` passe de l'autre côté de 0 (`R_u − 5,5 m > R_u / 2`), ce qui **inverse le signe du Doppler** (`sign_source="mt"`) et fausse irrémédiablement la distance.
- **Scénario concret qui échoue** :
  - Vérifié : `range_offset_m = -10.0`, cible à `R = 5 m` → `doppler.py` publie `range_m = -4.96` (accepté par `messages.validate()`).
  - Vérifié : cible approchant à `R = 10 m, v = -5 m/s` (`+29 Hz`) avec déphasage de fouillis fixe équivalent à `−15 m` → `doppler.py` renvoie `doppler_hz = -29.0 Hz` (signe inversé !), `sign_source="mt"`, `range_m = 5.92 m`.

### #11 — `src/radar/messages.py:38-62,92-121`
- **Gravité** : **moyenne**
- **Explication** :
  1. `detection_to_message()` remet `doppler_hz` et `v_radial_mps` à `0.0` quand `detected=False`, mais ne remet **pas** `range_m` et `range_sigma_m` à `None` (SPEC §5.6 : « La distance n'est publiée que si `detected` »).
  2. `detection_to_message()` ne vérifie pas `range_sigma_m >= 0` : si `det.range_sigma_m < 0`, il produit un message qui échoue ensuite à `validate()`.
  3. `validate()` accepte `detected=False` avec `range_m`/`range_sigma_m` non `null`, accepte `range_m < 0` (cf. #10), et ne vérifie pas que `doppler_hz` et `v_radial_mps` sont de signes opposés (ou tous deux nuls, SPEC §2.11 / §4).
- **Scénario concret qui échoue** :
  - Vérifié : `msg = detection_to_message(Detection(1.0, False, 12.0, -2.0, 5.0, 15.0, 2.0))` produit `detected: False` avec `range_m: 15.0, range_sigma_m: 2.0`, et `validate(msg)` ne lève aucune erreur.
  - Vérifié : `validate(detection_to_message(Detection(1.0, True, 12.0, -2.0, 15.0, 15.0, -1.0)))` lève `ValueError: range_sigma_m négatif`.

### #12 — `src/radar/channelizer.py:187-194`
- **Gravité** : **moyenne**
- **Explication** : La perte d'accrochage ne teste que `level < ref_level - 20 dB` ou `|f_res| > 300 Hz`. Si le récepteur démarre avant le HackRF et s'accroche sur un parasite CW faible (≥ 20 dB au-dessus du plancher de bruit dans ±40 kHz), l'apparition ultérieure du vrai signal TX (p. ex. +48 dB plus fort, à quelques kHz de là) ne déclenche pas de ré-acquisition tant que son lobe replié en bande de base tombe dans `|f_res| ≤ 300 Hz` : la boucle tire `delta` vers un zéro de l'étage 2 (en restant `locked=True` sur plusieurs blocs, ou indéfiniment si le parasite persiste).
- **Scénario concret qui échoue** : Vérifié : bloc 0 avec parasite à `+5000 Hz` (`−60 dBFS`), puis blocs 1..5 avec vrai TX à `+7050 Hz` (`−12 dBFS`) → le canaliseur reste `locked=True` sur tous les blocs 1..5 avec `delta ≈ 5048 Hz` (faux de 2 kHz !) et `level` qui plonge vers `−69 dBFS` au lieu de ré-acquérir le vrai TX.

### #13 — `src/radar/config.py:151-183,248-255` & `src/radar/fake_udp.py:69-72`
- **Gravité** : **moyenne**
- **Explication** : Trois incohérences de configuration/validation :
  1. `cfg.validate()` accepte deux tons identiques (`tones_hz=(868.95e6, 868.95e6)` → `n_tones == 2` mais `delta_f_hz == 0.0`). `fake_udp.py:72` divise alors par `cfg.delta_f_hz` sans garde → `ZeroDivisionError`.
  2. `config_from_args()` (lignes 248-255) : si `--config full.json` contient un dictionnaire complet (`RadarConfig.to_dict()`, incluant `tones_hz`, `tx_center_hz`, `rx_center_hz`) et que l'utilisateur passe `--profile cw`, `merged.update(file_cfg)` écrase les fréquences du profil `cw` par celles du fichier puis force `merged["profile"] = "cw"`. On obtient un objet incohérent (`profile == "cw"` avec 2 tons du profil `legal`).
  3. `cfg.validate()` vérifie que les décalages sont multiples de 1 kHz, alors que `Channelizer.__init__` (`channelizer.py:211-213`) exige un nombre entier de périodes sur `unit = rx_sample_rate // slow_rate` (soit multiple de `slow_rate`).
- **Scénario concret qui échoue** :
  - Vérifié : `radar fake --tones 868.95e6,868.95e6 --scenario approach --no-realtime` crashe avec `ZeroDivisionError: float division by zero`.
  - Vérifié : `config_from_args` avec `--config legal_full.json --profile cw` retourne `profile='cw'`, `tones_hz=(869.73e6, 869.97e6)`.
  - Vérifié : `cfg = RadarConfig.from_profile("wide", slow_rate=2000, tones_hz=(868.951e6, 869.951e6)); cfg.validate()` réussit, puis `Channelizer(cfg)` lève `ValueError`.

### #14 — `src/radar/pipeline.py:264-270`
- **Gravité** : **moyenne**
- **Explication** : Dans `replay_slow()`, lorsqu'on rejoue plusieurs enregistrements `slow_*.npz` non contigus (`framer.end_index != index0`), la variable paramètre `t0` (initialement `None`) est écrasée dès le premier fichier (`t0 = rec["t0"] - index0 / slow_rate`). Pour le deuxième fichier discontinu, `if t0 is None:` est faux : son `rec["t0"]` est ignoré et ses horodatages sont calculés à partir du `t0` du premier fichier.
- **Scénario concret qui échoue** : Vérifié : rejeu de deux fichiers `(index0=0, t0=1000.0)` et `(index0=2000, t0=5000.0)` → les trames du second fichier sortent à `t ≈ 1002.304` au lieu de `5000.304` (décalage de 3998 s).

### #15 — `src/radar/pipeline.py:378`, `src/radar/hackrf_tx.py:144`, `src/radar/diag.py:148,332`, `src/radar/calibrate.py:136`, `src/radar/link.py:84`
- **Gravité** : **moyenne**
- **Explication** : Contrairement à `fake_udp.py:116` et `txgen.py:126` (qui capturent `(ValueError, OSError)`), ces 6 sous-commandes ne capturent pas `OSError` autour de `config_from_args(args)` (et `link.py:84` ne capture rien ni ne valide `cfg`). Un chemin `--config` inexistant ou illisible provoque un traceback Python brut.
- **Scénario concret qui échoue** : Vérifié sur les 6 sous-commandes (`radar run`, `tx`, `check`, `gain-scan`, `calibrate`, `budget`) avec `--config /tmp/inexistant.json` : toutes crashent avec un traceback `FileNotFoundError` et code 1 (au lieu d'un message français et code 2).

### #16 — `src/radar/diag.py:156,257,268`
- **Gravité** : **moyenne**
- **Explication** :
  1. `run_check()` (lignes 257, 268) accumule `zbuf` sur `cfg.frame_len` échantillons mais ne vérifie `locked.all()` que sur le bloc de la seconde courante (`1000` échantillons). Si `cfg.frame_len > cfg.slow_rate` (p. ex. 1024), des échantillons non accrochés de la seconde précédente entrent dans `FloorEstimator`.
  2. `main_gain_scan()` (ligne 156) ne capture pas `KeyboardInterrupt` (contrairement à `main_check`, `calibrate.main`, `pipeline.main`), laissant un traceback brut si l'utilisateur interrompt le balayage des 29 gains (~38 s sur matériel réel).
- **Scénario concret qui échoue** : `radar check` avec `frame_len=1024, nfft=2048` où la seconde 1 est décrochée et la seconde 2 accrochée calcule un plancher biaisé sur une fenêtre partiellement décrochée ; Ctrl-C pendant `radar gain-scan` produit un traceback non géré.

### #17 — `scripts/pi_setup.sh:48,56-66,87-90`
- **Gravité** : **moyenne**
- **Explication** : L'étape 1 installe `rtl-sdr` via `apt-get` (`/usr/bin/rtl_sdr` et `/usr/lib/aarch64-linux-gnu/librtlsdr.so.*`). Si le pilote V4 n'est pas détecté (cas attendu sur Debian 12 Bookworm), l'étape 2 compile et installe `rtl-sdr-blog` dans `/usr/local` sans désinstaller (`apt purge`) le paquet `rtl-sdr`/`librtlsdr0` système. Selon le soname (`librtlsdr.so.0` vs `.so.2`) et l'ordre de `ldconfig` / `PATH`, `/usr/bin/rtl_sdr` peut continuer à charger l'ancienne bibliothèque sans support V4 (et `has_v4_driver()` ne teste que la première ligne de `ldconfig -p`).
- **Scénario concret qui échoue** : Sur Raspberry Pi OS Bookworm (Debian 12), après `pi_setup.sh`, `rtl_sdr` utilise une bibliothèque `librtlsdr` incompatible ou ancienne, faisant échouer la réception sur le RTL-SDR Blog V4 (tuner R828D non initialisé correctement en bande 869 MHz).

---

## Gravité BASSE

### #18 — `src/radar/channelizer.py:112-116`
- **Gravité** : **basse**
- **Explication** : L'interpolation parabolique dans `_ToneTracker._acquire()` ne borne pas le décalage dans `[-0.5, 0.5]` (contrairement à `doppler.py:167`) et lit `P[k - 1]` / `P[k + 1]` potentiellement hors de `self._acq_idx` (±40 kHz).
- **Scénario concret qui échoue** : Avec une porteuse forte juste au-delà de ±40 kHz (p. ex. `cfo_hz = 40 050 Hz`), le pic tombe au bord de `_acq_idx` et l'extrapolation parabolique sort de la bande de recherche.

### #19 — `src/radar/txgen.py:32-45,59-61`
- **Gravité** : **basse**
- **Explication** : `tx_buffer_length([], 2_000_000)` évalue `all(...)` sur une séquence vide (`True`) et renvoie `131072` au lieu de lever `ValueError`. Dans `make_tone_buffer()`, seul `amp * len(offsets) > 127` est vérifié, pas `amp > 0`.
- **Scénario concret qui échoue** : Vérifié : `tx_buffer_length([], 2_000_000)` retourne `131072` ; `make_tone_buffer([50_000.0], 2_000_000, amplitude=-10)` génère sans erreur un tampon de signe inversé (et `amplitude=0` un fichier silencieux).

### #20 — `src/radar/sim.py:45-52`
- **Gravité** : **basse**
- **Explication** : `Target.range_at(t)` borne la distance à `MIN_RANGE_M = 1.0`, mais `Target.velocity_at(t)` continue à renvoyer `v_mps + accel * tau` (non nul) alors que la cible est immobile dans le signal IQ (Doppler nul).
- **Scénario concret qui échoue** : Sur `approach` au-delà de `t = 7,8 s`, `sim.truth(10.0)` renvoie `[(1.0, -5.0)]` alors que le signal IQ généré a un Doppler de `0 Hz`.

### #21 — `src/radar/iqformat.py:25,34`
- **Gravité** : **basse**
- **Explication** : `complex_to_cu8` et `complex_to_cs8` ne filtrent pas `NaN` avant `.astype(np.uint8)` / `.astype(np.int8)`, ce qui émet un `RuntimeWarning: invalid value encountered in cast` et produit `0` (comptabilisé comme échantillon écrêté en `cu8`).
- **Scénario concret qui échoue** : Vérifié : `complex_to_cu8(np.array([complex(float("nan"), 0.0)]))` émet un `RuntimeWarning` et renvoie `[0, 128]`.

### #22 — `src/radar/sources.py:49-51`
- **Gravité** : **basse**
- **Explication** : `_slow_step(sample_rate)` calcule `sample_rate // 1000` en dur au lieu de `sample_rate // cfg.slow_rate`.
- **Scénario concret qui échoue** : Avec `cfg.slow_rate = 500` (`unit = 4800`), le dernier bloc tronqué de `FileSource` ou `SimSource(stop_at_end=True)` peut être multiple de 2400 mais pas de 4800, provoquant un `ValueError` dans `diag.run_check` (qui n'effectue pas la seconde troncature de `pipeline.py:219`).

### #23 — `src/radar/pipeline.py:478`
- **Gravité** : **basse**
- **Explication** : `t0=getattr(source, "t0", None) or time.time()` remplace un `t0 == 0.0` valide par l'heure courante car `0.0` est falsy.
- **Scénario concret qui échoue** : Rejeu d'un `.cu8` dont les métadonnées fixent `"t0": 0.0` : les messages sortent avec l'horodatage Unix courant au lieu de `0.256, 0.384, ...`.

### #24 — `src/radar/fake_udp.py:132,140-143`
- **Gravité** : **basse**
- **Explication** : Le cadencement temps réel de `radar fake` utilise `time.time()` (`delay = t0 + t_elapsed - time.time()`) au lieu de `time.monotonic()`.
- **Scénario concret qui échoue** : Si `chrony`/`date -s` recule ou avance l'horloge système sur la Pi pendant l'exécution de `radar fake`, l'émission gèle (recul) ou envoie une rafale sans délai (avance).

### #25 — Tests qui ne testent rien & angles morts de la suite
- **Gravité** : **basse** (impact indirect élevé sur la détection des bugs ci-dessus)
- **Constats précis** :
  1. `tests/test_pipeline.py:110-115` (`test_default_t0_is_arrival_minus_block_duration`) : la marge `before - 0.1 - 0.5 < dets[0].t - 0.256 < time.time()` est plus large que la durée du test (~0,3 s) ; supprimer `- len(x) / fs` dans `pipeline.py:225` laisse le test vert.
  2. `tests/test_pipeline.py:428-443` (`test_throughput_at_least_twice_realtime`) : répète 50 fois le *même* bloc de 0,1 s (sauts de phase périodiques) avec `sinks=[]` (ni UDP, ni console, ni `Recorder`).
  3. `tests/test_diag.py:102-108` (`test_gain_scan_rtl_fake`) : `tools/fake_rtl_sdr.py` ignore l'option `-g`, donc le test ne vérifie aucun changement de signal avec le gain et rate le bug critique `#1` (`-g 0` = AGC).
  4. `tests/test_calibrate.py:32-49` (`test_calibrate_recovers_4m_bias`, `test_calibrate_adds_existing_offset`) : `--sim-bias` ajoute une constante *après* dépliement dans `doppler.py` au lieu d'injecter un vrai déphasage sur le trajet direct `A_k`, masquant le bug de repliement/inversion de signe `#10`.
  5. `tests/test_fake_udp.py:105-108` (`test_fake_loop_with_duration`) : ne vérifie que `len(msgs) == 156`, qui passe même si `--loop` est complètement inopérant (sans vérifier le redémarrage de la cinématique après 7,8 s).
  6. `tests/test_config.py:125` (`test_priority`) : ne contrôle que `.profile == "cw"` avec un `c.json` sans `tones_hz`, manquant le bug `#13` sur les fichiers `config.json` complets.
  7. `tests/test_sim.py:128-137` (`test_scenarios`) : ne lit que 0,01 s et ne teste que `np.isfinite(x)`, sans vérifier la cinématique/Doppler des scénarios `recede`, `hover`, `walker`, `flyby`.
  8. **Manque global sur `main`** : `tests/test_e2e.py` (lot L10) n'est pas présent sur `main` ; aucun test de `main` ne valide la chaîne complète `IQSimulator → Channelizer → DopplerProcessor → messages` ni `radar run --tx` avec les deux faux binaires.
