# Revue adversariale — `passive-fusion` (`main` vs `docs/SPEC.md`)

Revue exécutée sur la branche `main` sans modification du dépôt (`uv run pytest` : 339 passed, 1 skipped).
Points vérifiés conformes à la spec (non listés en défauts) : forme de Joseph et matrice `Q` de `RangeKalman`, ordre des clés et arrondis de `contract.encode`, tolérance en lecture de `contract.decode` (y compris `NaN`/`Infinity`/`1e999`, UTF-8 invalide, `bool` rejeté comme nombre), rejet du `doppler_hz=0.0`/`v_radial_mps=0.0` sur `radar` `detected:false` dans `FusionEngine._on_radar`, conservation de puissance nominale dans `SimSource` et `RsaSource` sur bandes disjointes.

Les constats ci-dessous sont classés du plus grave au moins grave.

---

## Gravité haute

### 1. Fuite de processus `hackrf_sweep`, perte d'enregistrement `.npz` et blocage possible à l'arrêt
- **Emplacement** : `scripts/run_live.sh:29-36`, `scripts/demo_sim.sh:34-41`, `src/pf/cli/detect.py:529-536`, `src/pf/cli/sim.py:108-113`
- **Gravité** : haute
- **Scénario concret qui casse** :
  1. Lancer `PF_SOURCE=hackrf bash scripts/run_live.sh` (ou `bash scripts/run_live.sh` avec RSA + `--record`).
  2. Arrêter le script par `SIGTERM` (ou `Ctrl-C` qui exécute `cleanup()`). `cleanup()` envoie `kill "$pid"` (`SIGTERM`) à `pf-detect`, puis fait `wait "$pid"` sans délai ni repli `SIGKILL`.
  3. `pf-detect` (et `pf-sim`) n'installe aucun gestionnaire `SIGTERM` et n'intercepte que `KeyboardInterrupt` (`SIGINT`). Python termine immédiatement sans exécuter les blocs `finally:` :
     - `HackrfSweepSource.close()` n'est jamais appelé → le sous-processus `hackrf_sweep` devient orphelin et continue de tourner en tenant le périphérique USB HackRF.
     - `FrameRecorder.close()` n'est jamais appelé → toutes les trames accumulées depuis le dernier vidage (jusqu'à 60 s) sont perdues.
     - `RsaSource.close()` n'est jamais appelé → le périphérique USB RSA reste ouvert.
  4. À l'inverse, si la bibliothèque C Tektronix bloque et ignore `SIGTERM` (risque explicitement cité en §10.2), `wait "$pid"` dans `cleanup()` se fige indéfiniment après avoir désarmé `trap - INT TERM EXIT`.
- **Correctif proposé** :
  - Installer dans `pf/cli/detect.py` et `pf/cli/sim.py` un gestionnaire `signal.signal(signal.SIGTERM, ...)` (et `SIGHUP`) qui lève `KeyboardInterrupt` (ou positionne un drapeau d'arrêt) pour déclencher proprement tous les `finally:`.
  - Dans `scripts/run_live.sh` et `scripts/demo_sim.sh`, envoyer `TERM`, attendre au plus 3–5 s (boucle courte sur `kill -0`), puis `kill -9` en dernier recours sur les survivants (ou tuer le groupe de processus).

### 2. Race condition au démarrage de `pf-fusion` (`IndexError`, tâche uvicorn orpheline, signal perdu)
- **Emplacement** : `src/pf/cli/fusion.py:159-204`
- **Gravité** : haute
- **Scénario concret qui casse** :
  1. Reproduit directement via `pf-fusion --bind 127.0.0.1 --port 0 --telemetry-port 0 --http-port 0 --no-log --max-seconds 0` (ou un `SIGINT`/`SIGTERM` arrivant durant la fenêtre d'initialisation de `uvicorn`) :
     - `on_signal()` met `server.should_exit = True` pendant la boucle d'attente `while not server.started and not serve_task.done()`, ou alors que `server` commence à s'arrêter ; à la ligne 189 `server.servers[0].sockets[0].getsockname()[1]` lève **`IndexError: tuple index out of range`** (non rattrapé) et laisse `serve_task` non annulée/non attendue.
     - Si le signal arrive avant l'affectation `server = _Server(...)` (ligne 181), `server is None` : `stop.set()` est appelé mais jamais testé dans la branche HTTP (`await serve_task`), donc le signal d'arrêt est complètement perdu et `pf-fusion` reste bloqué.
     - Si `run()` est annulée (`CancelledError`) pendant la boucle d'attente ou `await serve_task`, `serve_task` n'est pas dans `tasks` et n'est pas annulée dans `finally:`, laissant sockets UDP et fichier journal ouverts.
     - Le timer `loop.call_later(args.max_seconds, on_signal)` (ligne 171) n'est jamais annulé dans `finally:`.
- **Correctif proposé** :
  - Vérifier `stop.is_set()` avant de lancer `server.serve()` et immédiatement après la boucle d'attente ; sortir en code `0` si `stop.is_set()`.
  - Garder le handle de `loop.call_later(...)` et appeler `handle.cancel()` dans `finally:`.
  - Ajouter `serve_task` au nettoyage du `finally:` (positionner `server.should_exit = True`, puis `await serve_task` ou `cancel()`).
  - Protéger l'accès `server.servers` / `sockets` (vérifier non vide avant indexation).

### 3. Blocage de l'arrêt du serveur WebSocket quand la file d'un client lent est pleine
- **Emplacement** : `src/pf/ui/server.py:317-319`, `src/pf/ui/server.py:366-370`
- **Gravité** : haute
- **Scénario concret qui casse** :
  1. Un client WebSocket est lent ou suspendu (onglet en arrière-plan ou lien réseau lent) : sa file `q` (`maxsize=16`) se remplit.
  2. `pf-fusion` reçoit `SIGINT`/`SIGTERM`. Le `finally:` du `lifespan` (lignes 317-319) exécute :
     ```python
     for q in list(hub.subscribers):
         with contextlib.suppress(asyncio.QueueFull):
             q.put_nowait(None)
     ```
  3. Comme `q` est pleine, `QueueFull` est levée puis silencieusement ignorée : la sentinelle `None` n'est **jamais** déposée (vérifié : `None in items == False`).
  4. Le handler `ws()` draine les 16 messages puis reste bloqué indéfiniment sur `item = await q.get()`, empêchant uvicorn de terminer l'arrêt proprement.
- **Correctif proposé** :
  Avant `q.put_nowait(None)`, vider au moins un élément (ou toute la file) :
  ```python
  while q.full():
      with contextlib.suppress(asyncio.QueueEmpty):
          q.get_nowait()
  q.put_nowait(None)
  ```

### 4. Un seul `NaN` dans une trame d'apprentissage aveugle tout le canal « continu » du détecteur
- **Emplacement** : `src/pf/detect/detector.py:188-193`, `src/pf/detect/detector.py:240-245`, `src/pf/spectrum/rsa.py:332`
- **Gravité** : haute
- **Scénario concret qui casse** :
  1. Pendant la phase `baseline`, une seule case d'une seule trame vaut `NaN` (ex. trace RSA corrompue, car `rsa.py:332` fait `np.maximum(lin, 1e-30)` qui laisse passer `NaN`).
  2. `np.median` / `np.percentile` (lignes 188-189) et `np.maximum(self._levels, stats)` (ligne 193) propagent `NaN` dans `self._levels` sur cette case.
  3. À l'armement, `_arm()` (ligne 242) calcule `spread = float(np.median(diff[use]))`. Avec un seul `NaN` dans `diff[use]`, `np.median` renvoie `NaN`.
  4. Ligne 244 : `thr[0] = np.maximum(levels[0], levels[1] - nan)` → **tout le tableau `self._thr[0]` (toutes les fréquences) devient `NaN`** (reproduit).
  5. Ensuite `excess[0] = stats[0] - self._thr[0]` vaut `NaN` partout : `excess[0] > margin_db` est toujours `False`, le détecteur « continu » est définitivement aveugle sur toutes les bandes.
- **Correctif proposé** :
  - Dans `RsaSource.sweep()` (`rsa.py:332`), remplacer les valeurs non finies avant `log10` (`np.where(np.isfinite(lin), np.maximum(lin, 1e-30), 1e-30)`).
  - Dans `Detector._on_grid()` ou `_evaluate()`, filtrer/remplacer les `NaN`/`Inf` (ou utiliser `np.nanmedian` / `np.nanpercentile` / `np.fmax`), et dans `_arm()` utiliser `np.nanmedian` avec repli numérique fini (ex. `0.0`) si aucune valeur finie.

### 5. Troncature silencieuse des mesures de calibration quand `seconds + lookback_s > 60 s`
- **Emplacement** : `src/pf/ui/server.py:27`, `src/pf/ui/server.py:154-156`, `src/pf/ui/calibration_api.py:29`, `src/pf/ui/calibration_api.py:117-120`, `src/pf/ui/calibration_api.py:146-150`
- **Gravité** : haute
- **Scénario concret qui casse** :
  1. `PointRequest` autorise `seconds <= 120.0` et `lookback_s <= 60.0` (soit jusqu'à 180 s de collecte).
  2. Dans `server.py:155`, `recent_rsa` évince tout message plus vieux que `RECENT_RSA_S = 60.0` s.
  3. Un appel `POST /api/calibration/point` avec `{"ground_m":50,"alt_m":10,"seconds":90}` (ou `seconds=20, lookback_s=50`) dort 90 s puis lit `request.app.state.recent_rsa` : les 30 premières secondes (ou 10 premières secondes du lookback) ont été silencieusement purgées pendant le `sleep`. L'utilisateur croit moyenner sur 90 s mais n'obtient que les 60 dernières secondes, ou reçoit une erreur 409 si le drone s'est coupé en fin de créneau.
- **Correctif proposé** :
  Porter `RECENT_RSA_S` à au moins `180.0` (soit `MAX_SECONDS + MAX_LOOKBACK_S`), ou accumuler directement les messages entrants dans un tampon dédié à la collecte active pendant l'appel.

### 6. `TekRsaDevice` : échec assuré si le RSA ajuste `traceLength`, et fuite du descripteur USB en cas d'erreur
- **Emplacement** : `src/pf/spectrum/rsa.py:179-182`, `src/pf/spectrum/rsa.py:203-205`, `src/pf/spectrum/rsa.py:220-221`, `src/pf/spectrum/rsa.py:224-230`, `src/pf/spectrum/rsa.py:295-298`
- **Gravité** : haute
- **Scénario concret qui casse** :
  1. **Écart à §7.8.1 sur `traceLength`** : `configure()` lit `settings = rsa.SPECTRUM_GetSettings()`, mais ignore `settings["traceLength"]` et force `self._trace_points = int(trace_points)` (ligne 203). Si l'API Tektronix renvoie un `traceLength` effectif différent du nombre demandé (ex. ajustement matériel), `acquire()` (ligne 220 : `if int(n_valid) != self._trace_points`) lève `RsaError` à chaque segment sans jamais produire de trame.
  2. **Fuite USB dans `close()`** : lignes 228-230 placent `rsa.DEVICE_Stop()` et `rsa.DEVICE_Disconnect()` dans le **même** bloc `with contextlib.suppress(Exception):`. Si `DEVICE_Stop()` échoue (appareil déjà arrêté ou erreur USB), `DEVICE_Disconnect()` est sauté : la session USB reste verrouillée et bloque les 5 tentatives de reconnexion de `pf-detect`.
  3. **Fuite USB à l'init** : si `CONFIG_Preset()` échoue dans `connect()` (ligne 182) ou si `device.configure()` / la validation de grille échoue dans `RsaSource.__init__()` (lignes 295-320), `DEVICE_Disconnect()` / `device.close()` n'est jamais appelé.
- **Correctif proposé** :
  - Lire `self._trace_points = int(settings.get("traceLength") or trace_points)` (et exposer `actual_trace_points` à `RsaSource`).
  - Séparer `DEVICE_Stop()` et `DEVICE_Disconnect()` chacun dans son propre `with contextlib.suppress(Exception):`.
  - Entourer `CONFIG_Preset()` dans `connect()` et la suite de `device.connect()` dans `RsaSource.__init__()` d'un `try ... except: device.close(); raise`.

### 7. Effondrement du plancher anti-Wi-Fi de `Detector._arm()` sur bande unique 2,4 GHz, et mauvaise classification 50 % rapport cyclique
- **Emplacement** : `src/pf/detect/detector.py:188`, `src/pf/detect/detector.py:240-245`, `tests/test_detector.py:195-205`
- **Gravité** : haute
- **Scénario concret qui casse** :
  1. **Échec du plancher Wi-Fi en bande 2,4 GHz seule** : le runbook (§10.2) préconise d'utiliser une seule bande via `--bands` si le RSA est lent. En 2,4 GHz (`2400:2480`, 80 MHz), les 3 canaux Wi-Fi de 20 MHz occupent 60 MHz soit **75 % des cases**. Si le Wi-Fi est modérément actif pendant l'apprentissage (ex. `p = 0,15`), `levels[0]` reste proche du bruit tandis que `levels[1]` capte le Wi-Fi (−80 dBm). Comme > 50 % des cases sont du Wi-Fi, `spread = np.median(levels[1] - levels[0])` grimpe à **~15 dB** (reproduit : `14,78 dB` au lieu de ~6 dB), abaissant `thr[0]` sur le Wi-Fi à −91 dBm (−11 dB sous le Wi-Fi). Dès que le trafic Wi-Fi augmente ensuite, il déclenche en fausse alerte « continu ».
  2. **Émetteur 50 % classé « continu » sur fenêtre paire** : avec `window_s=1.0` à 8 Hz (8 trames), un émetteur à 50 % de rapport cyclique (4 trames ON à −85 dBm, 4 OFF à −105 dBm) donne `np.median` = moyenne des 4e et 5e valeurs en dB = `(−105 + −85)/2 = −95 dBm`, soit +10 dB au-dessus du bruit (`> margin_db=5`). L'émetteur en rafales est classé **`"continuous"`** (reproduit dès +15 dB au-dessus du bruit). `test_half_duty_emitter_is_bursty` ne passe que parce qu'il utilise un émetteur faible (+10 dB, où la moyenne en dB tombe juste sous le seuil).
- **Correctif proposé** :
  - Dans `_arm()`, estimer `spread` avec un centile bas (ex. `np.percentile(diff[use], 20)` borné dans `[3.0, 9.0]` dB, cohérent avec l'écart théorique p95 − médiane d'un bruit exponentiel ≈ 6,3 dB) plutôt que la médiane.
  - Pour la statistique « continu » sur fenêtre de taille paire, utiliser une médiane inférieure (`np.percentile(frames_db, 50, method="lower")` ou fenêtre de taille impaire) afin qu'un signal présent ≤ 50 % du temps ne tire pas la statistique vers la moyenne en dB entre bruit et signal.

---

## Gravité moyenne

### 8. Une détection radar isolée (non confirmée) crée une piste active affichée sous bandeau vert « RAS »
- **Emplacement** : `src/pf/fusion/tracker.py:398-412`, `src/pf/ui/static/app.js:132-135`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. Un unique message radar faux positif (`detected=True, range_m=18.0`) arrive sans aucune autre détection dans la seconde (`radar_confirm = 2`).
  2. `_on_radar` appelle inconditionnellement `self._mark_seen(t)` (ligne 402) et `self._range_measurement("radar", 18.0, 2.5, t)` (ligne 412) avant même que `len(dets) >= cfg.radar_confirm`.
  3. `engine.state(t)` renvoie immédiatement `detected=False, verdict="none"` **et** `status="tracking", range_m=18.0, range_sigma_m=2.5` (reproduit).
  4. Le tableau de bord affiche simultanément un bandeau vert **« RAS »** et une distance géante **« 18 m ± 3 m »** pendant `coast_s = 3,0 s` (car `_mark_seen(t)` retarde la suppression de la piste de 3 s).
- **Correctif proposé** :
  Ne pas appeler `_mark_seen(t)` tant que `len(dets) < cfg.radar_confirm`, et ne créer une nouvelle piste radar (`self._kf is None`) que lorsque le radar confirme (`len(dets) >= cfg.radar_confirm`), ou conditionner la mise à jour radar à la confirmation quand aucune piste n'existe.

### 9. Empoisonnement permanent par `NaN`/`Inf` dans `RangeKalman`, `P0Recalibrator` et `OverflowError` dans `LogDistanceModel`
- **Emplacement** : `src/pf/fusion/kalman.py:58`, `src/pf/fusion/kalman.py:88-101`, `src/pf/fusion/p0.py:27-40`, `src/pf/model.py:20-28`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. **`RangeKalman._update` (`kalman.py:88-101`)** : un appel `update_range(50.0, math.inf)` passe `s > 0.0`, donne `k0 = k1 = 0.0`, puis calcule `k0 * k0 * var_meas = 0.0 * inf = NaN` (ligne 99) → toute la covariance devient `NaN` définitivement (reproduit).
  2. **`RangeKalman.predict` (`kalman.py:58`)** : `predict(math.nan)` calcule `min(max(nan, 0.0), 10.0)` = `nan` en Python → empoisonne `r`, `v`, `P` et `t` (reproduit).
  3. **`P0Recalibrator.update` (`p0.py:27-40`)** : `r_ref_m = math.inf` passe `r_ref_m > 0.0` (`offset_db = inf`) ; `sigma_r_ref_m = math.nan` ou `t = math.nan` propage `NaN` dans `offset_db` et `sigma_db` (reproduit) ; `sigma_prior_db = sigma_meas_db = sigma_r_ref_m = 0` lève `ZeroDivisionError`.
  4. **`LogDistanceModel.range_from_power` (`model.py:25-26`)** : `10.0 ** ((p0 - p_dbm) / (10 * n))` lève `OverflowError` pour `p_dbm = -7000` avant le bornage `[1, 5000]`, et `range_from_power(math.nan)` retourne `(nan, nan)` car `min(max(nan, 1.0), 5000.0) == nan` (reproduit). `power_at(0.0)` lève `ValueError`.
- **Correctif proposé** :
  - `kalman.py` : dans `_update`, exiger `math.isfinite(z) and math.isfinite(sigma) and sigma >= 0 and math.isfinite(s) and s > 0.0 and math.isfinite(gate)` ; dans `predict`, ignorer si `not math.isfinite(t)`.
  - `p0.py` : vérifier `math.isfinite` sur `t`, `p_dbm`, `r_ref_m`, `sigma_r_ref_m`, garder `var + r_var > 0.0`, et sécuriser `math.sqrt(max(0.0, (1.0 - gain) * var))`.
  - `model.py` : valider `math.isfinite(p_dbm)` et `n > 0`, borner l'exposant `(p0 - p_dbm) / (10 * n)` avant `10.0 ** ...` (ex. dans `[-10.0, 10.0]`), et valider `range_m > 0` dans `power_at`.

### 10. Recalage `P0` possible sur une référence radar future (horloge décalée avec `--use-msg-time`) et biais temporel de fin de seau
- **Emplacement** : `src/pf/fusion/tracker.py:375-388`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. **Horloge radar en avance avec `--use-msg-time`** : si le Pi est en avance de 2 s sur le PC, un message radar arrive à `t = 12,5 s` (`_last_radar_accept_t = 12,5`, `kf.t = 12,5`), puis un seau RSA couvrant `[10,0 ; 11,0]` se vide à `t_meas = 11,0`. Le test ligne 384 `t_meas - self._last_radar_accept_t < cfg.p0_max_radar_age_s` vaut `-1,5 < 1,0` (`True` !). `kf.predict(11.0)` ne recule pas le filtre : `P0Recalibrator` compare la puissance de `t = 10..11 s` à la position du drone à `t = 12,5 s` (décalage de 6–10 m, plusieurs dB d'erreur sur `P0`).
  2. **Biais temporel du seau passif** : les échantillons `p_dbm` du seau `[t_start, t_end]` (moyenne temporelle ~`t_start + 0,25..0,5 s`) sont tous datés à la borne de fin `t_meas = min(t, t_end)` (ligne 375). Lors d'une approche unidirectionnelle (`approach`, 2,4 m/s à 10–25 m), la puissance moyenne correspond à une distance plus grande que `kf.r_m` à `t_end`, introduisant un biais négatif systématique sur `P0` (~0,5–1,5 dB) et 0,5 s de retard supplémentaire sur la piste passive.
- **Correctif proposé** :
  - Remplacer la condition ligne 384 par `0.0 <= t_meas - self._last_radar_accept_t < cfg.p0_max_radar_age_s` (ou `abs(...) < cfg.p0_max_radar_age_s`).
  - Stocker les timestamps des échantillons du seau et utiliser leur moyenne (ou `(b.t_start + min(t, t_end)) / 2`) comme `t_meas` pour la prédiction/comparaison, ou documenter l'écart dans `NOTES.md`.

### 11. `RsaSource` : doublons de fréquences et puissance doublée (+3 dB) sur bandes chevauchantes, et coupure de bande si `actualFreqStepSize` ne divise pas `span_hz`
- **Emplacement** : `src/pf/spectrum/rsa.py:264-270`, `src/pf/spectrum/rsa.py:305-318`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. Lancer `pf-detect --source rsa --bands 2400:2435,2425:2480` (ou deux sous-bandes séparées de moins de `span_hz=40 MHz`, ex. `2400:2420,2420:2480`). `segment_plan()` génère des segments de 40 MHz qui se chevauchent ; `RsaSource.__init__` ne déduplique pas `freqs` (contrairement à `hackrf.py:85`). Résultat reproduit : **75 fréquences en double**, violation de l'invariant `freqs_hz` strictement croissant (§7.5) et **double comptage (+3 dB)** de la puissance intégrée dans la zone de recouvrement.
  2. Si le RSA réel retourne un `actualFreqStepSize` tel que `n_used // per_bin` tronque 3 points de 50 kHz en bout de segment (150 kHz perdus), l'écart entre la dernière case d'un segment et la première du suivant dépasse `1,5 × bin_hz` (300 kHz) : `Detector._set_grid` (`detector.py:131`) y voit un saut de bande et scinde en deux tout émetteur à cheval sur la frontière de segment.
- **Correctif proposé** :
  - Fusionner les intervalles chevauchants/adjacents dans `segment_plan()` et dédupliquer `freqs` (comme `hackrf.py:85-88`).
  - Dans `RsaSource`, ajuster le pas des segments du plan à `n_bins * bin_hz` (plutôt que `span_hz` brut) lorsque `n_bins * bin_hz < span_hz`, afin d'éviter tout trou artificiel entre segments.

### 12. Grille vide non gérée (`--source sim --bands 5150:5250`) et division par zéro potentielle dans `Detector`
- **Emplacement** : `src/pf/cli/detect.py:199-213`, `src/pf/cli/detect.py:543-544`, `src/pf/detect/detector.py:128-136`, `src/pf/detect/detector.py:155`, `src/pf/detect/detector.py:292-300`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. Lancer `pf-detect --source sim --bands 5150:5250` (bande 5,2 GHz citée dans §11.2) : `SimSource` construit toujours sa grille sur `BANDS_HZ` (2,4 et 5,8 GHz), puis `_restrict` filtre toutes les cases et produit une `SpectrumFrame` vide (`freqs_hz.size == 0`).
  2. `Detector._set_grid` crée `self._segment` de longueur `1` pour `freqs` de longueur `0` ; `_arm()` émet des `RuntimeWarning: Mean of empty slice` et calcule `spread = nan` (reproduit). Si une trame non vide arrive ensuite ou avec une `--ref` chargée, `np.interp(self._freqs, freqs, power)` (ligne 155) lève `ValueError: array of sample points is empty`.
  3. Dans `Detector._measure` (lignes 292-299), si toutes les cases d'un groupe sont très basses (`-inf` ou `< -3200 dBm`, `mean_lin == 0.0`), `total == 0.0` provoque `0/0 -> nan` pour `f_center_hz` et `log10(0) -> -inf` pour `p_dbm`.
  4. `_restrict` (`detect.py:201`) met le masque en cache sur `id(frame.freqs_hz)` : fragile si une source alloue un nouveau tableau par trame (réutilisation d'adresse mémoire par l'allocateur).
- **Correctif proposé** :
  - Passer `bands_hz` à `SimSource` ou lever `SourceError` dans `_restrict` dès que le masque est vide (`not mask.any()`).
  - Valider `freqs.size > 0` dans `Detector._set_grid` / `_on_grid`, et garder `total > 0` dans `_measure`.
  - Mettre en cache par référence forte ou comparaison de forme + bornes `(freqs[0], freqs[-1], freqs.size)` au lieu de `id()`.

### 13. Crash possible de `pf-detect` sur envoi télémétrie non finie et boucle infinie dans `decimate_max`
- **Emplacement** : `src/pf/cli/detect.py:148`, `src/pf/cli/detect.py:391-405`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. Dans `_telemetry()`, `p_dbm` et `ref_dbm` passent par `_round_list` (qui convertit `NaN`/`Inf` en `None`), mais `t` (ligne 391), `f_out` (ligne 397 : `round(float(f))`), `baseline_progress` (ligne 394) et `measured.excess_db` (ligne 404) ne vérifient pas `math.isfinite`. Si `excess_db` ou `f_out` vaut `NaN`/`Inf`, `round()` ou `UdpSender.send_raw(..., allow_nan=False)` lève `ValueError` non rattrapée et tue `pf-detect`.
  2. Dans `decimate_max` (ligne 148) : `while sum(math.ceil((b - a) / k) for a, b in segs) > max_points: k += 1` boucle à l'infini si `len(segs) > max_points`.
- **Correctif proposé** :
  Protéger chaque champ numérique de `_telemetry()` par un helper `_finite_round(v, nd)` retournant `None` si non fini, et borner la boucle `decimate_max` (`if len(segs) > max_points: ...` ou `k` borné au max des longueurs de segments).

### 14. `scripts/demo_sim.sh` et `scripts/run_live.sh` : code retour d'erreur masqué par `exit 0` et fenêtre de fuite de PID
- **Emplacement** : `scripts/demo_sim.sh:34-41`, `scripts/demo_sim.sh:48-51`, `scripts/demo_sim.sh:60-66`, `scripts/run_live.sh:29-43`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. Dans `demo_sim.sh:48-51`, si `pf-fusion` échoue à démarrer (port occupé), le script exécute `exit 1`, ce qui déclenche `trap cleanup EXIT`, et `cleanup()` se termine par **`exit 0`** : le script renvoie un succès (`0`) au lieu de `1`. Même défaut dans `run_live.sh:35`, qui en plus ne vérifie même pas `kill -0 "$FUSION"` après `sleep 1.5` et lance `pf-detect` dans le vide.
  2. Dans `demo_sim.sh:60-66`, `$DETECT` et `$SIM` ne sont ajoutés à `PIDS` qu'après le lancement des deux processus (ligne 66). Un signal reçu entre les lignes 62 et 66 laisse `$DETECT` orphelin.
  3. Dans `scripts/demo_tmux.sh:22-24`, `uv sync -q` est lancé **sans** `--extra rsa` même en mode `live`, contrairement à `run_live.sh:23`.
- **Correctif proposé** :
  - Capturer `rc=$?` en entrée de `cleanup()` et terminer par `exit "$rc"` (avec `exit 0` uniquement sur `INT`/`TERM`).
  - Faire `PIDS+=("$DETECT")` immédiatement après `DETECT=$!` et `PIDS+=("$SIM")` immédiatement après `SIM=$!`.
  - Ajouter la vérification `kill -0 "$FUSION"` dans `run_live.sh` et `--extra rsa` en mode `live` dans `demo_tmux.sh`.

### 15. Fuites mineures de descripteurs dans `server.py` et `hackrf.py`, et verrou bloquant 120 s dans `calibration_api.py`
- **Emplacement** : `src/pf/ui/server.py:295-305`, `src/pf/spectrum/hackrf.py:293-306`, `src/pf/ui/calibration_api.py:145-162`
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. **`server.py:295-305`** : `hub.open_log()` ouvre `runs/msgs-*.jsonl` avant de lier les ports UDP ; si `create_datagram_endpoint` échoue (`OSError` : port déjà pris), `hub.close_log()` n'est jamais appelé (fichier journal vide créé et FD ouvert).
  2. **`hackrf.py:293-306`** : si `hackrf_sweep` est déjà terminé quand `close()` est appelée (`proc.poll() is not None`), `close()` retourne ligne 294 sans fermer `proc.stdout` / `proc.stderr` (fuite de pipes) ni joindre `_stderr_thread`.
  3. **`calibration_api.py:145-162`** : `POST /api/calibration/point` garde `async with lock:` pendant tout `await asyncio.sleep(req.seconds)` (jusqu'à 120 s), bloquant `POST /api/calibration/reset` (et retardant l'arrêt propre d'uvicorn) durant toute la collecte.
- **Correctif proposé** :
  - Ouvrir le journal dans `server.py` seulement après le bind réussi des deux ports UDP (ou fermer dans le `except OSError:`).
  - Dans `hackrf.py:close()`, toujours fermer `stdout`/`stderr` et joindre `_stderr_thread` même si `proc.poll() is not None`.
  - Ne prendre le verrou `calibration_api` que autour de la lecture/écriture du fichier et `_apply()`, ou utiliser un verrou dédié à la collecte qui n'empêche pas la lecture/réponse 409 immédiate si une collecte est déjà en cours.

### 16. Tests insuffisants, assertions trop lâches ou masquant des défauts réels
- **Emplacement** :
  - `tests/test_detector.py:195-205` (`test_half_duty_emitter_is_bursty`)
  - `tests/test_detector.py:250-257` (`test_confirm_needs_consecutive_positives`)
  - `tests/test_e2e_engine.py:98-105` (`test_c_passive_before_recalibration_factor_3_pooled`)
  - `tests/test_kalman.py:10, 22-36` (`_track_constant_velocity`)
  - `tests/test_smoke_processes.py:100-108` (`test_fusion_and_sim_processes_detect_and_stop_cleanly`)
  - `tests/test_cli_fusion.py:158` (`test_fusion_app_verdicts_from_generated_messages`)
  - `tests/test_report.py:72-88` (`test_track_and_p0`)
  - `tests/test_replay_cli.py:151` (`test_replay_of_server_log_gives_same_verdict`)
- **Gravité** : moyenne
- **Scénario concret qui casse** :
  1. `test_detector.py:195-205` : n'utilise qu'un signal déterministe `k % 2 == 0` à +10 dB au-dessus du bruit, masquant le fait qu'un émetteur 50 % à +15/+20 dB est classé `"continuous"` (constat #7).
  2. `test_detector.py:250-257` : envoie un signal continu et vérifie seulement `i_first >= 2`. Ne vérifie jamais qu'une évaluation négative réinitialise `_pos` (un détecteur avec `confirm=1` qui met 1 s à remplir sa fenêtre passerait quand même).
  3. `test_e2e_engine.py:98-105` : la spec §9.3 L11 (c) demande ≥ 90 % par graine (0..4) avec au plus 30 % d'assouplissement (§8.1 → ≥ 63 %). Le test regroupe les 5 graines et abaisse le plancher individuel à **50 %** (graine 1 à 54 %).
  4. `test_kalman.py:10` : teste la convergence avec `sigma_a=0.1` au lieu du défaut `2.0` (noté dans `NOTES.md`, mais aucune assertion de précision n'existe avec la valeur par défaut).
  5. `test_smoke_processes.py:100-108` : accepte n'importe quel verdict (`passive`, `confirmed`, `radar_only`), ne vérifie pas la distance, accepte n'importe quel code retour non `None` pour `pf-sim` (`assert _stop(sim) is not None`, y compris un crash `-15` ou `1`), et ne lance jamais `pf-detect`.
  6. `test_cli_fusion.py:158` : sous verdict `confirmed` (radar à ~15–25 m), l'assertion `0 < state["range_m"] < 100` passerait même si la fusion ignorait complètement le radar.
  7. `test_report.py:76-87` : tolérances très larges (`5.0 <= r_min <= 20.0` pour une vérité à 10 m, `1.5 <= max_approach <= 6.0`, erreur médiane relative `< 60 %`).
  8. `test_replay_cli.py:151` : 25 % de tolérance sur la distance en rejouant le même journal.
  9. Aucun test sur `server.serve()`, sur l'arrêt WS à file pleine, sur `seconds + lookback_s > 60`, ni sur `pf-fusion --max-seconds 0`.
- **Correctif proposé** :
  - Tester `duty=0.5` à +20 dB et avec tirage aléatoire ; tester une séquence `pos, pos, neg, pos, pos` pour `confirm=3`.
  - Resserrer `test_cli_fusion.py:158` (`range_m < 35`, `range_sigma_m < 5`), vérifier `pf-sim` code retour et ajouter un test de fumée incluant `pf-detect --source sim`.
  - Ajouter des tests unitaires dédiés aux régressions des constats #2, #3, #4, #5, #6, #8, #9.

---

## Gravité basse

### 17. `calibration.py` : `NaN` dans `p_std_db`/`t` écrit en JSON non standard (`allow_nan=True`)
- **Emplacement** : `src/pf/calibration.py:40-41`, `src/pf/calibration.py:166`
- **Gravité** : basse
- **Scénario concret qui casse** :
  `_valid_point()` ne vérifie la finitude que de `range_m` et `p_dbm`, pas de `p_std_db` ni `t`. `json.dump(data, f, indent=1)` utilise par défaut `allow_nan=True` : un `CalPoint` avec `p_std_db=nan` produit du JSON contenant le littéral `NaN`, ce qui casse `JSON.parse()` côté navigateur dans le tableau de bord.
- **Correctif proposé** :
  Vérifier `math.isfinite` sur `p_std_db` et `t` dans `_valid_point()` et passer `allow_nan=False` à `json.dump()`.

### 18. `calibration_api.py` : une bande calibrée dont le modèle coïncide avec le défaut est affichée « défaut »
- **Emplacement** : `src/pf/ui/calibration_api.py:95`
- **Gravité** : basse
- **Scénario concret qui casse** :
  Ligne 95 : `calibrated = band in labels and model != DEFAULT_MODELS.get(band)`. Si un opérateur prend 1 point de calibration dont `p_dbm + 20·log10(d)` tombe exactement sur `-32.0` dBm (`n=2.0`, `sigma_db=6.0`), `model == DEFAULT_MODELS["5g8"]`, donc `/api/calibration` renvoie `"source": "default"` alors qu'un point calibré est bien enregistré.
- **Correctif proposé** :
  Définir `calibrated = band in labels and labels[band] not in ("", "default")` (ou `bool(points.get(band))`).

### 19. `server.py` : `GET /api/state` renvoie l'état pré-reset pendant jusqu'à `1 / push_hz` après `POST /api/track/reset`
- **Emplacement** : `src/pf/ui/server.py:337-354`
- **Gravité** : basse
- **Scénario concret qui casse** :
  Après `POST /api/track/reset`, `api_reset()` appelle `engine.reset()` mais ne met pas à jour `hub.last_state`. Un `GET /api/state` immédiat retourne l'ancien `hub.last_state` (ancienne piste non effacée) jusqu'au prochain tick de `_push_loop` (200 ms).
- **Correctif proposé** :
  Dans `api_reset()`, recomputer `hub.last_state = hub.compute_state(time.time())` (ou le remettre à `None`).

### 20. `pf-report` : boucle non bornée / OOM sur saut d'horloge `t_rx` dans le journal
- **Emplacement** : `src/pf/cli/report.py:173-187`
- **Gravité** : basse
- **Scénario concret qui casse** :
  Si un journal contient une ligne corrompue avec `t_rx: 0` suivie de lignes à `t_rx: 1765500000` (saut NTP ou ligne synthétique), la boucle `tg = report.t_first + k * dt` à 5 Hz itère ~8,8 milliards de fois jusqu'à saturer la mémoire.
- **Correctif proposé** :
  Vérifier une durée maximale raisonnable (ou plafonner / sauter les trous vides > `drop_s` quand la piste est déjà `no_drone`, ou refuser les durées aberrantes avec un message clair).

### 21. `pf-calibrate fit-log` : distances négatives et `--from nan` acceptés silencieusement
- **Emplacement** : `src/pf/cli/calibrate.py:179-184`, `src/pf/cli/calibrate.py:195-209`
- **Gravité** : basse
- **Scénario concret qui casse** :
  - `pf-calibrate fit-log log.jsonl --ground -20 --alt 10 ...` calcule `math.hypot(-20, 10) = +22,36 m` sans erreur (alors que l'API HTTP rejette les valeurs négatives en 422).
  - `--from nan` passe `float("nan")` sans erreur dans `parse_time()`, `t1 < t0` vaut `False`, et la commande répond « pas assez de mesures » au lieu de « heure invalide ».
- **Correctif proposé** :
  Rejeter `args.ground < 0` ou `args.alt < 0` (et `not math.isfinite(...)`), et exiger `math.isfinite(val)` dans `parse_time()`.

### 22. `Reference.save()` non atomique et sans création du répertoire parent ; `SimSource` non borné à `r > 0` ; `FakeRsaDevice` `bw <= 0`
- **Emplacement** : `src/pf/detect/detector.py:47-56`, `src/pf/spectrum/sim.py:24-30`, `src/pf/spectrum/sim.py:124`, `src/pf/spectrum/rsa.py:127`, `src/pf/spectrum/rsa.py:184, 219, 243`
- **Gravité** : basse
- **Scénario concret qui casse** :
  - `Reference.save(Path("runs/reference.npz"))` appelé directement hors `pf-detect` lève `FileNotFoundError` si `runs/` n'existe pas, et une coupure pendant l'écriture corrompt le fichier existant (contrairement à `calibration.py` et `FrameRecorder`).
  - `SimSource` : `make_grid(200e3, ())` lève `ValueError` sur `np.concatenate([])`, et un scénario personnalisé atteignant `range = 0` lève `ValueError: math domain error` sur `true_model.power_at(0.0)` (alors que `sim_msgs.py:87` borne à `max(r, 0.1)`).
  - `FakeRsaDevice` : un émetteur avec `bw <= 0` lève `ZeroDivisionError` ligne 127.
  - `TekRsaDevice` : appelle `DEVICE_GetInfo()` (hors signatures vérifiées du §7.8.1, mais protégé par `try/except`), ignore les bits `2` (référence déverrouillée) et `32` (données perdues) de `acqDataStatus`, et conserve un attribut mort `self.err_type` dans `_wrap`.
  - `pf-detect` / `pf-sim` envoient le canal annexe (port 5006) vers `--host` au lieu de `127.0.0.1`, alors que `pf-fusion` n'écoute le port 5006 que sur `127.0.0.1` (`TELEMETRY_BIND`) : si `--host` est l'IP LAN du PC au lieu de `127.0.0.1`, la télémétrie est perdue silencieusement.
- **Correctif proposé** :
  - Créer `path.parent` et écrire atomiquement (tmp + `os.replace`) dans `Reference.save()`.
  - Garder `bands_hz` non vide dans `make_grid`, borner `max(r, 0.1)` dans `SimSource.frames()`, valider `bw > 0` dans `FakeRsaDevice`.
  - Journaliser/signaler `acqDataStatus & (2 | 32)` dans `TekRsaDevice` et supprimer `err_type` inutilisé dans `_wrap`.
  - Documenter ou fixer l'envoi télémétrie sur `127.0.0.1` (ou ajouter `--telemetry-host`).
