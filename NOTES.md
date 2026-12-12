# NOTES — passive-fusion

## Écarts à la spec

- L0 `contract.encode` : arrondis non précisés au §5.2 pour le radar : `doppler_hz` et `snr_db` à 0,1, `v_radial_mps` à 0,01. `f_center_hz`/`bw_hz` sont écrits en entiers JSON (`2440000000`) ; `decode` rend toujours des `float`.
- L0 `contract.decode` : un nombre non fini (`NaN`, `Infinity`, `1e999`) ou un UTF-8 invalide lève `ContractError`. `t` absent ou `null` → `msg.t is None` (la fusion le remplace par l'heure d'arrivée).
- L0 `Scenario` : champ ajouté `emitting: bool = True` (en dernier, avec défaut, compatible) pour que `none` ne soit jamais présent tout en gardant `t_on=0`, `t_off=duration`.
- L0 `Scenario.present(t)` : intervalle fermé `t_on_s <= t <= t_off_s`. Hors des points de passage, distance constante (premier/dernier point) et `velocity_at` = 0. À un point de passage exact, `velocity_at` prend la pente du segment qui commence.
- L5 `SimSource` : grille = centres `lo + bin/2 + k·bin` par bande (1 200 cases à 200 kHz) ; cases du drone = `|f − fc| < bw/2` (50 cases pour 10 MHz) ; trames émises pour `k/rate ≤ durée` (bornes incluses) ; le masquage AR(1) avance à chaque trame même drone absent ; `freqs_hz` est le même tableau partagé entre trames (ne pas le modifier).
- L5 `FrameRecorder` : mot-clé ajouté `flush_period_s=60.0` ; à chaque vidage, réécriture complète et atomique du fichier (tmp + `os.replace`) ; clé optionnelle `overrange (T,) bool` dans le `.npz` ; `close()` sans trame n'écrit rien ; grille différente → `ValueError`. Les `meta` de l'utilisateur sont fusionnées, `bin_hz`/`rbw_hz`/`calibrated` viennent des trames, `backend` vaut `"unknown"` s'il n'est pas fourni.
- L5 `ReplaySource(loop=True)` : les `t` sont décalés à chaque passe (durée + écart médian) pour rester croissants ; attribut `meta` exposé.
