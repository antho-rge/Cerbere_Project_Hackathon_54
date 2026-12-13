# Algorithme de fusion (à porter en TypeScript)

Référence exécutable : `fusion.py`, fonction `locate`. Tests : `test_fusion.py`.
Principe : une grille de vraisemblance. Chaque mesure ajoute un terme de log-vraisemblance à chaque cellule. On normalise, on résume.

## 1. Entrées

Une liste de mesures, une par nœud (ou par arrêt d'un opérateur qui marche), toutes sur la même piste et dans la même fenêtre de temps (1 à 2 s si l'émetteur bouge) :

```json
{"lat": 48.6921, "lon": 6.1844, "rssiDb": -63.2, "sigmaDb": 7,
 "headingDeg": 271.5, "headingSigmaDeg": 12}
```

- `rssiDb` facultatif : puissance moyenne mesurée sur toute la bande de saut (pas sur un seul canal). Unité libre (dBFS) mais même gain fixe partout.
- `sigmaDb` : écart-type total du RSSI. Défaut 7 dB. Mettre 5 si les dongles ont été calibrés entre eux, 8 si l'émetteur est au sol.
- `headingDeg` facultatif : azimut du maximum trouvé en balayant l'antenne directive, nord géographique, sens horaire (déclinaison magnétique corrigée : environ +2° en France en 2026).
- `headingSigmaDeg` : défaut 12°. Mettre `max(headingAccDeg du téléphone, 8)`.
- Il faut au moins 3 RSSI ou 2 relèvements, sinon on ne calcule rien.

## 2. Repère local

Origine = moyenne des lat/lon des mesures. Projection équirectangulaire, suffisante sur quelques km :

```
x = rad(lon - lon0) * R * cos(rad(lat0))      R = 6 371 000 m
y = rad(lat - lat0) * R
```

## 3. Grille

Carré centré sur l'origine. Demi-côté `H = max(400 m, 2 * distance max d'un nœud à l'origine)`. `C = 101` cellules par côté, centres `x_j = -H + j * 2H/(C-1)`. Ligne 0 = sud.

## 4. Terme RSS (puissance d'émission inconnue, marginalisée)

Modèle : `rssi_i = P0 - 10 n log10(d_i) + bruit`, P0 inconnu (puissance, gain d'antenne, calibration commune).
Pour chaque cellule et chaque hauteur d'émetteur `h` dans `{1,5 ; 40 ; 100}` m :

```
d_i  = max(1, sqrt(dx_i² + dy_i² + (h - 1,5)²))
r_i  = rssi_i + 10 n log10(d_i)                  n = 2,3 par défaut (2,0 en vol, 3,0 au sol)
w_i  = 1 / sigma_i²
r̄    = Σ w_i r_i / Σ w_i                         estimation de P0 dans cette cellule
L_h  = -½ Σ w_i (r_i - r̄)²
```

Puis on combine les hauteurs : `L_rss = logMeanExp(L_h)` avec `logMeanExp(a) = max(a) + log(mean(exp(a - max(a))))`.
Remarque : retirer r̄ revient à n'utiliser que les différences de RSSI entre nœuds. C'est ce qui rend la puissance d'émission inutile à connaître.

## 5. Terme relèvement (robuste aux réflexions)

```
θ_pred = deg(atan2(x_cell - x_i, y_cell - y_i))           azimut nœud → cellule
e      = rad(((θ_mes - θ_pred + 180) mod 360) - 180)
s      = rad(headingSigmaDeg)
L_az  += log( (1 - ε) * exp(-½ (e/s)²) / (sqrt(2π) s)  +  ε / (2π) )      ε = 0,1
```

Le terme `ε/(2π)` dit qu'un relèvement sur dix peut être faux (réflexion, opérateur qui vise mal). Sans lui, un seul mauvais relèvement tue l'estimation.

## 6. Terme TDOA (si un jour on a une synchro ≤ 100 ns)

Même forme que le RSS, l'instant d'émission inconnu joue le rôle de P0 :

```
r_i = t_i - d_i / c,     L_tdoa = -½ Σ w_i (r_i - r̄)²,   w_i = 1/σ_t²
```

## 7. Postérieur et résumé

```
L     = L_rss + L_az (+ L_tdoa)
p     = exp(L - max(L));  p /= Σ p
moyenne  (x̄, ȳ) = Σ p * (x, y)                    position affichée
pic      = argmax(p)
CEP50, CEP90 : trier les cellules par distance à (x̄, ȳ), cumuler p,
               rayon où le cumul passe 0,5 et 0,9 (+ demi-cellule)
ellipse 90 % : covariance Σ p (dx, dy)(dx, dy)ᵀ, demi-axes = 2,146 * sqrt(valeurs propres),
               azimut du grand axe = deg(atan2(vx, vy)) mod 180
multimodal = distance(moyenne, pic) > CEP50
```

## 8. Sortie (champ `state.tracks[i]`)

```json
"estimate": {"lat": ..., "lon": ..., "cep50M": 31.0, "cep90M": 74.5,
             "ellipse90": {"majorM": 80, "minorM": 35, "azimuthDeg": 120},
             "peakLat": ..., "peakLon": ..., "multimodal": false,
             "inputs": {"rss": 4, "bearings": 3}},
"heatmap": {"originLat": coin sud-ouest, "originLon": ..., "cellM": ..., "cols": 101, "rows": 101,
            "valuesB64": octets 0..255 = round(255 * p / max(p)), ligne 0 au sud,
            "level50": ..., "level90": ...},
"renderHint": "faisceaux" | "zone" | "ellipse" | "point"
```

`levelX` : trier p par ordre décroissant, cumuler, prendre la valeur de p où le cumul atteint X, la convertir en octet (`round(255 * p / max(p))`). Les cellules au-dessus forment le contour à X %.

`renderHint` :

```
si rss < 3 et relèvements < 2            -> "faisceaux"
sinon si multimodal ou CEP90 > 150 m     -> "zone"
sinon si CEP90 <= 30 m et relèvements >= 3 -> "point"
sinon                                    -> "ellipse"
```

Le client monte d'un cran après 2 mises à jour consécutives, redescend tout de suite (voir feuille 02).

## 9. Pseudo-code TypeScript

```ts
function locate(ms: Measurement[], opt = DEFAULTS): TrackFix {
  const rss = ms.filter(m => m.rssiDb != null), az = ms.filter(m => m.headingDeg != null);
  if (rss.length < 3 && az.length < 2) throw new NotEnough();
  const frame = localFrame(mean(ms.map(m => m.lat)), mean(ms.map(m => m.lon)));
  const grid = squareGrid(frame, ms, opt);
  const logL = new Float64Array(grid.cols * grid.rows);
  if (rss.length >= 3) addRss(logL, grid, rss.map(frame.toXY), opt);
  if (az.length) addBearings(logL, grid, az.map(frame.toXY), opt);
  const p = normalize(logL);
  return toTrack(summarize(grid, p), grid, p, frame);
}
```

Coût : 101 × 101 cellules × 5 nœuds × 3 hauteurs ≈ 150 000 opérations, moins de 5 ms en JS. On peut recalculer à chaque nouvelle mesure.
