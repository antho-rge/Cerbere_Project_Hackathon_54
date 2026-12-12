# Revue adversariale finale — `passive-fusion` (`main` @ `dc37b9b` vs `docs/SPEC.md`)

Revue exécutée sur `main` sans modification du dépôt (`uv run pytest` : 538 passed, 2 skipped, 42,03 s).
Vérifications conformes (hors défauts) : correctifs R1–R4 de `review-mvp.md` (sauf les deux points incomplets #3 et #4 ci-dessous), forme de Joseph et stabilité numérique de `RangeKalman.constrain_velocity` autour de `_TRUNC_MIN_MASS`, chemin vectorisé NaN de `_window_stats`, conservation de puissance de `RsaSource` sur segments partiels, fermeture USB séparée `Stop`/`Disconnect` de `TekRsaDevice`, `pf-report` sur sauts de `t_rx` (R3 #20), sentinelle WS sur file pleine (R4 #3), tampon `RECENT_RSA_S = 180 s` (R4 #5), verrou calibration non bloquant + 409 `busy` (R4 #15.3 / U1).

Les 15 constats ci-dessous sont classés du plus grave au moins grave.

---

## Gravité haute

### 1. F1 (`_doppler_blind`) piège la piste à ~15 m si la portée radar réelle est < 25 m (ou radar muet), sans option CLI de réglage
- **Emplacement** : `src/pf/fusion/tracker.py:59-61`, `src/pf/fusion/tracker.py:459-482`, `src/pf/fusion/tracker.py:508-512`, `src/pf/cli/fusion.py:39-54`
- **Gravité** : haute
- **Scénario concret qui casse (reproduit)** :
  1. La spec §1 indique une portée radar réelle de `~10–30 m`. Si demain le radar réel ne porte qu'à **15 m** (ou perd un drone en éloignement à 15–18 m par lobe d'antenne / SNR) pendant que le drone repart à `+5 m/s` de 6 m vers 45 m+, dès `t = 2,4 s` (`r_vrai = 18 m`, `r_est = 16 m < 25 m`), `_doppler_blind` s'active et applique `|v| ≤ 2 m/s` toutes les 0,5 s.
  2. La troncature répétée force `v ≈ 0,01 m/s` et maintient `σ_r` bas (`1,7 → 4,4 m`), gardant `r + 2σ_r < 25 m` pendant **16+ s**. Reproduit : à `t = 16 s` (`r_vrai = 86 m`, `passive_range_m = 84,8 m`), la fusion affiche **`16,9 m ± 4,4 m`** (erreur ×5, à 15,7 σ) ; le piège ne cède qu'autour de `r_vrai = 106 m`.
  3. Même blocage sur une piste **purement passive** si le radar envoie des `detected:false` sans jamais détecter (`_last_radar_det_t = -inf` → `blind_s = +inf ≥ 0,5`), dès que `r + 2σ_r < 25 m` (après calibration).
  4. `_blind` n'est remis à `False` ni dans `_new_track()` (ligne 508) ni quand la piste sort de `radar_max_range_m` : il reste `True` jusqu'à une confirmation radar ultérieure et y injecte un faux `add_velocity_change`.
  5. Aucun des 3 paramètres F1 (`radar_max_range_m`, `radar_min_speed_mps`, `radar_blind_after_s`) n'est exposé sur la CLI `pf-fusion` : impossible d'adapter ou couper F1 sur le terrain sans modifier le code.
- **Correctif proposé** :
  - N'activer `_doppler_blind` que si le radar a récemment accroché cette piste (ex. `t - self._last_radar_accept_t` fini et `≤ 10 s`), borner la durée/répétition de la contrainte ou la relâcher quand `passive_range_m` contredit nettement `< radar_max_range_m`.
  - Remettre `self._blind = False` (et `_last_blind_t = -math.inf`) dans `_new_track()` et dès que `r + 2 * sigma_r > cfg.radar_max_range_m`.
  - Ajouter `--radar-max-range` (`0` = désactive F1) et `--radar-min-speed` à `pf-fusion`.

### 2. `Detector._on_grid` (`np.interp`) crée un faux drone permanent de 80 MHz (verrouillé par B3) quand `--ref` couvre plus de bandes que `--bands`
- **Emplacement** : `src/pf/detect/detector.py:234-244`
- **Gravité** : haute
- **Scénario concret qui casse (reproduit)** :
  1. `scripts/run_live.sh` enregistre `runs/reference.npz` sur les 2 bandes par défaut (`2400:2480,5725:5885`). Sur un RSA306B, le bruit de fond à 5,8 GHz est naturellement supérieur de ~6–8 dB à celui de 2,4 GHz (ex. −98 vs −106 dBm).
  2. Si le balayage est trop lent, l'opérateur applique le runbook §2 : `bash scripts/run_live.sh --bands 5725:5885` (sans `--new-ref` → `--ref runs/reference.npz` est rechargé).
  3. `Detector._on_grid` appelle `np.interp(self._freqs, freqs, power)` sans `left=np.nan, right=np.nan` : toutes les 400 cases de 2,4 GHz sont clampées à `power[0]` (−98 dBm, soit +8 dB au-dessus de la référence 2,4 GHz).
  4. **Reproduit sans aucun drone** : `Detection(detected=True, f_center_hz=2440 MHz, bw_hz=80 MHz, p_dbm=-69,0, kind='continuous', excess_db=8,0)` et B3 verrouille `locked_band_hz = (2400, 2480 MHz)`. Ce fantôme à −69 dBm masque en plus tout vrai drone à 5,8 GHz plus faible que −69 dBm (> ~70 m). Le symétrique (`--bands 2400:2480`) produit un fantôme de 160 MHz à 5,8 GHz.
- **Correctif proposé** :
  Passer `left=np.nan, right=np.nan` à `np.interp`, et mettre à `NaN` toute case de `self._freqs` tombant dans un trou inter-bandes de `freqs` (distance au point le plus proche de `freqs` > `1,5 * frame.bin_hz`).

### 3. Correctif R4 #8 incomplet : une seule fausse détection radar isolée (non confirmée) détourne une piste passive, corrompt `P0` et enclenche F1
- **Emplacement** : `src/pf/fusion/tracker.py:443-448`
- **Gravité** : haute
- **Scénario concret qui casse (reproduit)** :
  1. Le correctif R4 #8 n'a bloqué les détections radar non confirmées que pour la création de piste (`confirmed or self._kf is not None`, ligne 443) : dès qu'une piste passive existe, une détection radar isolée (`len(dets) == 1 < radar_confirm=2`) continue de mettre à jour le filtre, `_last_radar_range` et `_last_radar_accept_t`.
  2. **Reproduit** : drone à 40 m en suivi passif (`verdict="passive"`, `r = 40,0 ± 33,1 m`). Une unique fausse détection radar isolée (`range_m=15,0, range_sigma_m=2,5`) arrive. L'innovation (25 m) passe la porte (`0,75 σ < 4 σ`) : la piste saute de **40,0 m → 13,7 m ± 2,5 m**, `radar_range_m = 15,0 m` s'affiche, et le seau passif suivant (puissance vraie à 40 m vs `r_ref = 13,7 m`) **décale `P0` de −4,69 dB** (`passive_range_m` tombe à 23,3 m), alors que le verdict n'est jamais passé à `confirmed`. Si le radar renvoie ensuite `detected:false`, F1 fige en plus la piste vers 13 m.
- **Correctif proposé** :
  Exiger `confirmed` (ou `confirmed or (self._kf is not None and t - self._last_radar_accept_t < cfg.fresh_s)`) aux lignes 443 et 448 avant de mettre à jour `_last_radar_range`, la distance ou la vitesse.

### 4. `run_live.sh` et `demo_tmux.sh live` sautent `uv sync --extra rsa` dès que `.venv` existe déjà (correctif R3 #14.3 inopérant)
- **Emplacement** : `scripts/run_live.sh:22-24`, `scripts/demo_tmux.sh:22-24`, `src/pf/cli/detect.py:688-698`, `src/pf/spectrum/rsa.py:168, 184-194`
- **Gravité** : haute
- **Scénario concret qui casse (reproduit sur le dépôt actuel)** :
  1. `.venv/bin/pf-fusion` existe déjà (après `uv sync`, `pytest` ou `demo_sim.sh`), mais `rsa_api` (`tekrsa-api-wrap`) n'y est **pas** installé (vérifié dans `.venv/lib/python3.12/site-packages/`).
  2. `run_live.sh:22` et `demo_tmux.sh:22` testent uniquement `if [[ ! -x .venv/bin/pf-fusion ]]` : `uv sync -q --extra rsa` est **sauté**.
  3. `pf-detect --source rsa` échoue sur `ImportError` → `RsaError`, **réessaie 5 fois × 2 s (10 s perdues sur une erreur permanente)**, sort en code 2, et `run_live.sh:96-97` reste bloqué sur `wait "$FUSION"`. Même boucle de 10 s si `libRSA_API.so` manque ; de plus, ligne 190 de `rsa.py`, une exception hors `OSError` levée par `rsa_api.RSA(...)` n'est pas encapsulée dans `RsaError`.
- **Correctif proposé** :
  - Dans `run_live.sh` et `demo_tmux.sh` (`live`, `SOURCE=rsa`), tester `if [[ ! -x .venv/bin/pf-fusion ]] || ! .venv/bin/python -c 'import rsa_api' 2>/dev/null; then uv sync -q --extra rsa; fi`.
  - Lever une erreur non retentée (`SourceError` ou sous-classe fatale de `RsaError`) quand `rsa_api` ou les `.so` manquent, et capturer `Exception` autour de `rsa_api.RSA(...)`.

### 5. Cadence RSA < 2 balayages/s : `Detector` se bloque silencieusement (référence figée à 100 % ou « RAS » permanent avec pastille verte)
- **Emplacement** : `src/pf/detect/detector.py:260-268`, `src/pf/cli/detect.py:357-377`, `src/pf/cli/detect.py:421`, `src/pf/cli/detect.py:469-488`
- **Gravité** : haute
- **Scénario concret qui casse (reproduit)** :
  1. Avec 6 segments réaccordés par `DEVICE_Stop()` + `SetCenterFreq()` + `DEVICE_Run()`, le RSA306B réel peut tourner sous 2 balayages/s (~85 ms/segment → 1,9 balayage/s, risque §8.3 / §10.2).
  2. Avec le défaut `--window 1.0`, la fenêtre glissante (`t - win[0][0] < 1,0`) contient au plus 2 trames (`len(win) < 3` ligne 267) : `Detector.push()` renvoie `None` indéfiniment.
  3. **Reproduit** (`dt = 0,53 s`, `baseline_s = 5 s`) : `baseline_progress` atteint `1,00` (ligne 263), l'écran affiche « Référence en cours… 100 % » et `pf-detect` affiche « Référence : 30/30 s », mais `state` reste bloqué sur `"baseline"` pour toujours sans armer ni écrire `--save-ref`. Avec `--ref`, la pastille « Passif » est verte, le spectre brut (ligne 421) montre le pic du drone, mais le verdict reste « RAS » **sans aucun avertissement**.
- **Correctif proposé** :
  Dans `Pipeline.push()`, après ≥ 3 trames et un délai sans évaluation (`> max(2.0, 2 * window_s)`), journaliser une alerte explicite sur stderr indiquant la cadence mesurée et la commande (`--window 2` ou `--bands`), et ne pas laisser `baseline_progress` atteindre `1.0` tant que `_n_baseline_evals == 0`.

### 6. B3 + `min_samples = 3` : sous ~7 balayages complets/s, le balayage complet 1-sur-5 est jeté en `NaN` — B6 est aveugle hors bande verrouillée
- **Emplacement** : `src/pf/detect/detector.py:53`, `src/pf/detect/detector.py:607`, `src/pf/spectrum/rsa.py:46`, `src/pf/spectrum/rsa.py:459-463`
- **Gravité** : haute
- **Scénario concret qui casse (reproduit)** :
  1. Verrouillé sur 2 segments (`FULL_SWEEP_EVERY = 5`), un cycle complet coûte 14 segments (4×2 + 6). Pour avoir `min_samples = 3` échantillons par fenêtre de `1,0 s` sur les cases hors focus, il faut ≥ 3 balayages complets/s verrouillé, soit **≥ 42 segments/s** (≥ 7 balayages complets/s avant verrou, < 24 ms/segment). `test_band_lock.py:19` utilise 48 segments/s, juste au-dessus du seuil.
  2. **Reproduit** à 4 balayages complets/s (24 segments/s → 8,6 balayages/s verrouillé, 1,7 balayage complet/s) : verrouillé sur un drone à 5800 MHz (−60 dBm), un second drone de **−40 dBm à 2440 MHz** émet 23 s (200 balayages). Toutes les cases hors focus ont `n = 1..2 < 3` → `stats = NaN` → **`seen_2g4 = False`**, B6 ne le détecte jamais et le spectre hors focus reste figé à l'écran, alors que le RSA paie pourtant 43 % de son temps en balayages complets 1-sur-5.
- **Correctif proposé** :
  Maintenir un petit tampon glissant des 3–5 derniers échantillons finis par case (ou une fenêtre plus longue pour les cases hors focus) afin d'exploiter les balayages complets 1-sur-5 même à 2–5 balayages/s, ou ajuster `FULL_SWEEP_EVERY` / `min_samples` hors focus selon la cadence.

---

## Gravité moyenne

### 7. B3 `_set_lock` ignore `--ignore` (+30 dB d'erreur sur `p_dbm`) et élargit `_core` sans borne ni retour arrière
- **Emplacement** : `src/pf/detect/detector.py:419-443`, `src/pf/detect/detector.py:525-543`
- **Gravité** : moyenne
- **Scénario concret qui casse (reproduit)** :
  1. Un brouilleur fort (−50 dBm/case à 5754 MHz) est masqué via `--ignore 5725:5755`. Un drone émet à 5756–5766 MHz (−73,0 dBm total). Avant verrou : `p_dbm = −73,4 dBm`, `f_center = 5761,0 MHz`. Après 4 évaluations, `_set_lock` ajoute `lock_margin_hz = 2 MHz` sans filtrer `self._ignore` → `self._lock = 5754–5768 MHz`. **Reproduit** : `_measure` intègre le brouilleur ignoré, `p_dbm` saute à **−43,0 dBm (+30,4 dB, distance ×30 trop courte)** et `f_center_hz` bascule à **5754,5 MHz** (dans la bande ignorée). Même biais (moindre : +1,5 à +8 dB) avec un canal Wi-Fi de la référence dans la marge de 2 MHz.
  2. Ligne 425 (`_set_lock(min(c_lo, ref.lo), max(c_hi, ref.hi), ...)`): si un brouilleur/émetteur temporaire plus fort touche la marge de 2 MHz de `self._lock`, `_core` s'étend à l'union sans aucune borne maximale et **ne rétrécit jamais** après extinction du brouilleur (`bw_hz` et `p_dbm` restent corrompus jusqu'au relâchement complet).
- **Correctif proposé** :
  Stopper l'élargissement de marge de `_set_lock` sur `self._ignore`, exclure `self._ignore` dans `_measure`, n'élargir `_core` que si `ref` recouvre `_core` (pas seulement la marge) et borner sa largeur maximale.

### 8. `demo_sim.sh`, `demo_full.sh` et `demo_tmux.sh sim` chargent `runs/calibration.json` du vol réel — la calibration terrain casse le plan B
- **Emplacement** : `scripts/demo_sim.sh:79, 93`, `scripts/demo_full.sh:119, 149`, `scripts/demo_tmux.sh:30, 49`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. Après une calibration en vol réel (ou sur le repli HackRF en dBFS relatifs, où `p0_dbm` diffère de > 10–30 dB des valeurs simulées), `runs/calibration.json` est présent.
  2. Si l'équipe bascule sur le plan B devant le jury (`bash scripts/demo_sim.sh`, `demo_full.sh` ou `demo_tmux.sh sim`), `pf-fusion` et `pf-detect` utilisent le défaut `--cal runs/calibration.json` (contrairement aux tests qui passent un dossier temporaire).
  3. Les puissances simulées sont alors converties avec le modèle du vrai drone/HackRF : la distance passive initiale devient aberrante (jusqu'à 5000 m) et fausse toute la démo §1.
- **Correctif proposé** :
  Passer dans les scripts simulés un chemin de calibration isolé/temporaire (ex. `--cal "$WORK/calibration.json"` dans `demo_full.sh`, fichier temporaire dans `demo_sim.sh` / `demo_tmux.sh sim`, ou ajouter `--no-cal`).

### 9. `run_live.sh` : écrasement de `.npz` dans la même minute, `--new-ref` cassé hors position 1, et référence RSA réutilisée sous `PF_SOURCE=hackrf`
- **Emplacement** : `scripts/run_live.sh:20`, `scripts/run_live.sh:82-91`, `scripts/demo_tmux.sh:35-41`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. `RECORD="runs/spectra-$(date +%H%M).npz"` (ligne 82, `demo_tmux.sh:41`) : deux lancements dans la même minute (réglage de `--margin` / `--ref-level` / `--bands`) écrasent silencieusement le premier enregistrement.
  2. `if [[ "${1:-}" == "--new-ref" ]]` (ligne 20) : `bash scripts/run_live.sh --margin 8 --new-ref` transmet `--new-ref` à `pf-detect`, qui plante (`unrecognized arguments: --new-ref`).
  3. Bascule de repli `PF_SOURCE=hackrf bash scripts/run_live.sh` quand `runs/reference.npz` a été pris au RSA : `pf-detect` compare le spectre relatif HackRF (~−50 dB) à une référence RSA en dBm (~−105 dBm) → fausse alerte permanente sur tout le spectre (malgré l'avertissement sur stderr).
- **Correctif proposé** :
  Horodater en `%Y%m%d-%H%M%S`, séparer la référence par source (`runs/reference-${SOURCE}.npz`), et extraire `--new-ref` quelle que soit sa position dans `"$@"`.

### 10. `decimate_max` propage `NaN` au lieu de l'ignorer : un seul `NaN` efface un pic réel du spectre affiché
- **Emplacement** : `src/pf/cli/detect.py:199-201`, `src/pf/detect/detector.py:465`
- **Gravité** : moyenne
- **Scénario concret qui casse (reproduit)** :
  1. `decimate_max` réduit 1 200 cases en paquets de `k = 3` par `rs.max(axis=1)`.
  2. **Reproduit** : si une case d'un paquet vaut `NaN` (case corrompue, premier affichage partiel, ou `Reference.levels_db` sauvegardée avec `NaN` car `detector.py:465` enregistre `self._levels` avant `_fill_non_finite`), `rs.max(axis=1)` retourne `NaN` (`null` en JSON) même si la case voisine dans le même paquet porte un pic drone à −60 dBm : le pic disparaît du spectre et crée un trou dans la chute d'eau.
- **Correctif proposé** :
  Calculer le maximum en ignorant les `NaN` (sans `RuntimeWarning` sur paquet tout-`NaN` : masquer `NaN` par `-np.inf`, puis remettre `NaN` là où tout le paquet est `NaN`).

### 11. `demo_full.sh` envoie sur le port UDP cible avant de vérifier qu'il est libre et omet `-u UV_PROJECT_ENVIRONMENT`
- **Emplacement** : `scripts/demo_full.sh:111-116`, `scripts/demo_full.sh:129`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. L'étape 1 apprend la référence sur `none` en envoyant des datagrammes `rsa` et `rsa_spectrum` sur `127.0.0.1:$PORT` / `$TELEMETRY_PORT` avant de démarrer `pf-fusion`. Si un `pf-fusion` tourne déjà sur 5005/5006, il reçoit des faux messages `detected:false` et un spectre simulé avant que l'étape 2 n'échoue.
  2. Ligne 129 : contrairement à `tests/test_integration_radar.py:71`, `UV_PROJECT_ENVIRONMENT` n'est pas retiré (`env -u VIRTUAL_ENV -u PYTHONPATH` seul). S'il est défini dans le shell, `uv run --no-sync radar fake` pointe vers le mauvais `.venv` et échoue.
- **Correctif proposé** :
  Envoyer l'étape 1 vers un port discard ou ajouter `--no-send` à `pf-detect`, et ajouter `-u UV_PROJECT_ENVIRONMENT` ligne 129.

---

## Gravité basse

### 12. T1 : tests en recouvrement fragiles sous forte charge (seuils 40 s / 60 s) et course TOCTOU sur le port UDP
- **Emplacement** : `tests/test_cli_detect.py:424-443, 474`, `tests/test_cli_fusion.py:245-262`
- **Gravité** : basse
- **Scénario concret qui casse** :
  1. `test_cli_detect.py:418-443` démarre deux `pf-detect --record` dès le début du module ; si les tests précédents prennent > 60 s (charge CPU ou débogueur), `FrameRecorder` vide sur disque et `assert not record.exists()` (ligne 474) échoue faussement. De même `test_cli_fusion.py:251` lance `pf-fusion --max-seconds 40` au début du module, qui s'auto-arrête si les tests précédents dépassent 40 s.
  2. `test_cli_detect.py:433-436` (et `test_smoke_processes.py:205-209`) ferme le socket UDP avant de transmettre son numéro de port au sous-processus (course TOCTOU possible avec les autres threads de test).
- **Correctif proposé** :
  Porter `--max-seconds` à `120` dans `test_cli_fusion.py:251`, ne pas supposer `< 60 s` écoulées à la ligne 474 (ou vérifier la croissance du `.npz` après signal), et garder le socket `UdpReceiver` ouvert jusqu'au nettoyage.

### 13. B6 : un drone unique qui s'éteint apparaît pendant 1,5 s dans « Autres émetteurs (1) … (perdu) »
- **Emplacement** : `src/pf/detect/detector.py:351-376`, `src/pf/ui/static/app.js:460-462`
- **Gravité** : basse
- **Scénario concret qui casse (reproduit)** :
  1. Lorsqu'un drone unique s'éteint, pendant les 3 évaluations de délai de relâchement (`release = 4`), `self._detected` reste `True` mais `reported` vaut `None`.
  2. `_update_tracks` met `primary = None` et émet la piste du drone unique avec `stale=True, primary=False`. `app.js:461` filtrant `!e.primary`, le panneau affiche soudain « Autres émetteurs (1) : 5800,0 MHz … (perdu) » alors qu'il n'y a jamais eu qu'un seul émetteur.
- **Correctif proposé** :
  Conserver le dernier `_Track` principal (`self._primary_track`) afin qu'il reste `primary=True` pendant son délai `stale` quand `reported is None`.

### 14. Saut d'horloge NTP en arrière fige `pf-detect` ; `--use-msg-time` avec Pi légèrement en avance casse `_radar_sees` et le recalage `P0`
- **Emplacement** : `src/pf/detect/detector.py:265`, `src/pf/cli/detect.py:365-369`, `src/pf/fusion/tracker.py:285, 407, 524`
- **Gravité** : basse
- **Scénario concret qui casse** :
  1. `RsaSource` horodate avec `time.time()`. Un recul d'horloge NTP de `Δt` s bloque `Detector.push` (`t < self._next_eval`) et `Pipeline.push` (`t < self.next_msg_t`) pendant `Δt` s (aucun battement de cœur, pastille « Passif » grise), seul le saut en avant étant rattrapé ligne 368.
  2. Avec `pf-fusion --use-msg-time`, `server.py:240` appelle `engine.state(time.time())`. Si le Pi est en avance de ne serait-ce que 50 ms sur le PC, `td <= t` (`tracker.py:285`) et `ta <= t` (`tracker.py:524`) excluent tous les messages radar récents (verdict jamais `confirmed`, débit `0,0 msg/s`) et `0.0 <= t_meas - _last_radar_accept_t` (`tracker.py:407`) bloque `P0`.
- **Correctif proposé** :
  Réancrer `_next_eval` / `next_msg_t` en cas de recul de `t` dans `Detector` et `Pipeline`, et évaluer `state()` à `max(now, last_msg_t)` en mode `--use-msg-time` (ou signaler cette limite dans `RUNBOOK.md`).

### 15. `pf-calibrate add` : validation incomplète de `--seconds` et `--lookback` (`NaN`, hors bornes)
- **Emplacement** : `src/pf/cli/calibrate.py:120-132`
- **Gravité** : basse
- **Scénario concret qui casse** :
  1. `cmd_add` ne vérifie que `args.seconds < 0` : `--seconds nan` passe le test (`nan < 0` est `False`) et échoue plus loin sur `timeout=nan` ou `422` JSON invalide ; `--seconds 150` ou `--lookback -5` déclenche un `422` Pydantic brut en anglais après requête HTTP.
- **Correctif proposé** :
  Valider `math.isfinite(args.seconds)` dans `[0, 120]` et `math.isfinite(args.lookback)` dans `[0, 60]` dans `cmd_add()`, comme `PointRequest` dans `calibration_api.py`.
