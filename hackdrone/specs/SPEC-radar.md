# SPEC — chaîne « radar » (HackRF TX + RTL-SDR RX sur Raspberry Pi)

Version du 12/12/2026, nuit avant le hackathon. Destinataire : l'orchestrateur et ses workers, qui implémentent cette chaîne **sans humain et sans matériel**.
Référence commune avec l'autre chaîne : `/home/nathan/hackdrone/PLAN-pivot.md` (ne pas le modifier).
Dépôt de travail : `/home/nathan/hackdrone/radar/` (git, branche `main`, déjà initialisé avec un `.gitignore`).

Règle générale pour les workers : **ne posez pas de question**. Tout ce qui n'est pas tranché ici se tranche avec le défaut le plus simple, noté dans `docs/DECISIONS.md` (une ligne par décision).

---

## 1. Objectif

Un petit radar à onde continue répond à deux questions sur un drone qui vole vers lui : **est-il là** et **à quelle distance**. Il envoie ses mesures en UDP au PC, qui les fusionne avec la chaîne passive (hors périmètre : la fusion et l'affichage appartiennent à la chaîne « passive-fusion »).

- Émetteur : HackRF One. Récepteur : RTL-SDR Blog V4. Les deux sur une Raspberry Pi 4 (8 Go), antennes proches (≈ 1 m), sur trépied, immobiles.
- Fréquence : autour de 869 MHz (longueur d'onde 34,5 cm).
- Le radar ne voit que les cibles **qui se rapprochent ou s'éloignent** (effet Doppler). Un drone en vol stationnaire ou qui passe de travers est invisible. C'est une limite connue, pas un bug.

### 1.1 Scénario de démo de demain

1. Radar posé sur trépied, zone dégagée devant lui, personne ne marche dans l'axe.
2. Un télépilote fait approcher un drone dans l'axe du radar, de ~50 m à ~10 m, à 3–8 m/s, puis repart.
3. La Pi envoie ~8 messages par seconde au PC. Quand le drone entre dans la portée (10–35 m selon l'isolation des antennes), les messages passent à `detected:true` avec distance, vitesse radiale et rapport signal/bruit.
4. Le PC affiche la distance fusionnée (autre chaîne).

### 1.2 Priorités (dans cet ordre ; chaque palier doit laisser quelque chose d'utilisable)

| Palier | Contenu | Utilité si on s'arrête là |
|---|---|---|
| **P1 (MVP-1)** | Contrat UDP + émetteur de messages simulés `radar fake` + `radar listen` | La chaîne fusion peut se développer et se tester cette nuit |
| **P2 (MVP-2)** | Simulateur IQ + traitement complet (canaux, Doppler, signe, distance) validé par tests | Le traitement existe et est prouvé sur signal synthétique |
| **P3 (MVP-3)** | Chaîne temps réel `radar run` (source simulée, fichier, ou `rtl_sdr`), émission `radar tx`, enregistrement et rejeu | Demain matin on branche et on lance |
| **P4** | Outils de mise en route : `radar gain-scan`, `radar check`, `radar calibrate`, scripts Pi, runbook | La mise en route sur le terrain prend 30 min au lieu de 3 h |
| **P5 (bonus)** | Confirmation M-sur-N, figures (spectrogramme), 3 tons, réjection 50 Hz, brouilleur LoRa simulé | Robustesse et démo |

---

## 2. Décisions déjà prises (ne pas les rediscuter)

1. Radar = HackRF (émission) + RTL-SDR V4 (réception), sur la Pi. Le RSA306B n'est pas dans cette chaîne.
2. Bande : ~869 MHz. Profil par défaut `wide` : deux tons espacés de **Δf = 1 MHz**. Un profil `legal` (869,7–870 MHz, Δf = 240 kHz) et un profil `cw` (un seul ton) existent, plus un réglage libre des fréquences.
3. Oscillateurs indépendants : **pas d'horloge partagée**. Le trajet direct émetteur → récepteur sert de référence.
4. Détection sur l'**enveloppe** (module) de chaque ton, pas sur la phase. Raison en §5.3. C'est obligatoire.
5. Distance par différence de phase entre deux tons : `R = c·Δφ / (4π·Δf)`.
6. Accès matériel par les **outils en ligne de commande** `hackrf_transfer` et `rtl_sdr`, lancés en sous-processus. Pas de pyrtlsdr, pas de SoapySDR, pas de GNU Radio.
7. Émission par fichier rejoué en boucle (`hackrf_transfer -R`), pas par flux Python.
8. Python ≥ 3.11. **Seule dépendance d'exécution : numpy** (compatible 1.24 et 2.x). Pas de scipy à l'exécution. La Pi doit pouvoir lancer le code avec `python3` et le `python3-numpy` du système, sans uv.
9. Outils de dev : `uv`, `pyproject.toml` (backend hatchling), `pytest`. `matplotlib` en extra optionnel `plot`.
10. Contrat UDP **gelé** (§4). Aucune clé en plus, aucune en moins, sur le port 5005.
11. Convention de signe : Doppler positif = la cible **approche** = `v_radial_mps` **négatif** (`v_radial = dR/dt`). C'est cohérent avec l'exemple du plan.
12. Langue : code, noms et commentaires en anglais ; documents et messages affichés à l'utilisateur en français.

---

## 3. Bilan de faisabilité (pour comprendre les choix ; chiffres calculés, jamais mesurés)

### 3.1 Écho attendu

- Surface équivalente radar d'un petit drone à 869 MHz : ~0,01 m² (−20 dBsm). Un DJI Mini 3 est sans doute 2 à 3 fois en dessous. Incertitude : ±7 dB.
- Doppler : `f_D = −2·v_r/λ`, soit **5,8 Hz par m/s**. Un drone à 5 m/s donne 29 Hz. Un piéton donne 0 à ~20 Hz : c'est pourquoi on rejette tout ce qui est sous 2 m/s.
- Rapport écho / trajet direct (dipôles 2,15 dBi, couplage direct `C` en dB entre la sortie de l'émetteur et l'entrée du récepteur) :
  `écho/direct [dB] = −57,9 − 40·log10(R) + 10·log10(σ/0,01) − C`

### 3.2 Ce que le récepteur 8 bits peut voir

Vérifié sur prototype : avec une trame de 0,26 s, un écho à **−70 dBc** (70 dB sous le trajet direct) sort à ~16 dB de rapport signal/bruit ; la limite de détection est vers −72 dBc. Avec la trame de 0,51 s retenue ici, on gagne ~3 dB.

| Isolation des antennes (couplage C) | Portée de détection (0,01 m²) |
|---|---|
| Aucune précaution, dipôles parallèles à 1 m (−27 dB) | ~10 m |
| Correcte (−40 dB) | ~20 m |
| Soignée : dipôles alignés bout à bout + plaque métal (−50 dB) | ~35 m |

Un brin conducteur de 16,5 cm (demi-onde) fixé sous le drone ajoute ~10 dB, soit ×1,8 en portée. Un réflecteur en coin est inutile à cette longueur d'onde (trop grand).
Augmenter la puissance d'émission **n'améliore pas** la portée tant que la fuite directe domine : elle monte autant que l'écho.

### 3.3 Précision en distance

`σ_R = c/(4π·Δf) · σ_Δφ`, avec `σ_Δφ ≈ sqrt(1/(2·SNR₁) + 1/(2·SNR₂))` (SNR linéaires par ton).

| Δf | Portée non ambiguë `c/(2Δf)` | σ_R à 13 dB | σ_R à 20 dB | σ_R à 30 dB |
|---|---|---|---|---|
| 1 MHz (`wide`) | 150 m | ~5 m | ~2,4 m | ~0,8 m |
| 240 kHz (`legal`) | 625 m | ~22 m | ~10 m | ~3 m |

---

## 4. Contrat d'interface UDP (gelé, copie de PLAN-pivot.md)

JSON, **une ligne par message, un message par datagramme**, UTF-8, terminé par `\n`, vers le PC, port **5005** (`--host` configurable ; `127.0.0.1` en test).

```json
{"src":"radar","t":1765500000.15,"detected":true,"range_m":18.2,"range_sigma_m":2.5,"doppler_hz":12.4,"v_radial_mps":-2.1,"snr_db":14.0}
```

Clés, dans cet ordre exact, toujours toutes présentes :

| Clé | Type | Règle |
|---|---|---|
| `src` | chaîne | toujours `"radar"` |
| `t` | nombre | horodatage Unix en secondes du **centre de la trame** analysée, arrondi à 3 décimales |
| `detected` | booléen | cible mobile détectée dans cette trame |
| `range_m` | nombre ou `null` | distance en mètres (2 décimales) ; `null` si pas d'estimation |
| `range_sigma_m` | nombre ou `null` | écart-type estimé (2 décimales) ; `null` si et seulement si `range_m` est `null` |
| `doppler_hz` | nombre | Doppler signé (2 décimales) ; `0.0` si `detected` est faux |
| `v_radial_mps` | nombre | `−doppler_hz·λ/2` (2 décimales) ; `0.0` si `detected` est faux |
| `snr_db` | nombre | rapport signal/bruit du pic (1 décimale), fourni même si `detected` est faux |

Règles d'encodage : `json.dumps(msg, separators=(",", ":"), allow_nan=False) + "\n"`. Jamais de `NaN` ni d'`Infinity`. Un message par trame (≈ 7,8 par seconde), y compris quand rien n'est détecté (sert de battement de cœur).

Fixtures à créer dans `fixtures/radar_messages.jsonl` (exactement ces lignes) :

```json
{"src":"radar","t":1765500000.15,"detected":true,"range_m":18.2,"range_sigma_m":2.5,"doppler_hz":12.4,"v_radial_mps":-2.1,"snr_db":14.0}
{"src":"radar","t":1765500000.278,"detected":true,"range_m":17.61,"range_sigma_m":1.9,"doppler_hz":29.3,"v_radial_mps":-5.05,"snr_db":21.4}
{"src":"radar","t":1765500000.406,"detected":true,"range_m":null,"range_sigma_m":null,"doppler_hz":-34.8,"v_radial_mps":6.0,"snr_db":13.6}
{"src":"radar","t":1765500000.534,"detected":false,"range_m":null,"range_sigma_m":null,"doppler_hz":0.0,"v_radial_mps":0.0,"snr_db":4.2}
```

Et `fixtures/rsa_message_example.jsonl` (message de l'autre chaîne, pour tester `radar listen`) :

```json
{"src":"rsa","t":1765500000.12,"detected":true,"f_center_hz":2.44e9,"bw_hz":1.0e7,"p_dbm":-62.5,"range_m":85.0,"range_sigma_m":40.0}
```

Informations de debug (signe incertain, niveau du trajet direct, SNR par ton…) : **jamais sur le port 5005**. Elles vont dans `detections.jsonl` (§6.9) et sur la sortie standard.

---

## 5. Physique et traitement du signal (à implémenter tel quel)

### 5.1 Plan de fréquences

| Profil | Tons émis (MHz) | Δf | Centre HackRF | Centre RTL-SDR | Usage |
|---|---|---|---|---|---|
| `wide` (défaut) | 868,950 et 869,950 | 1 MHz | 869,675 | 869,450 | démo, avec accord des organisateurs |
| `legal` | 869,730 et 869,970 | 240 kHz | 869,850 | 869,850 | repli dans la bande 869,7–870 MHz |
| `cw` | 869,850 | — | 869,800 | 869,750 | premier test, Doppler seul, pas de distance |

- Le centre du HackRF est décalé pour que sa fuite d'oscillateur ne tombe ni sur un ton ni dans le canal Meshtastic (869,525 MHz ± 125 kHz), très utilisé au hackathon.
- Aucun ton ne doit tomber à moins de 50 kHz du centre du RTL-SDR (résidu de continu).
- Contraintes à valider dans `config.py` : décalages (ton − centre) **multiples de 1 kHz** côté émission et réception ; |décalage émission| ≤ 875 kHz ; 50 kHz ≤ |décalage réception| ≤ 1 MHz.
- Option libre : `--tones 868.95e6,869.95e6 --tx-center 869.675e6 --rx-center 869.45e6`.

### 5.2 Émission

- HackRF à 2 MS/s, filtre 1,75 MHz, format `cs8` (I et Q signés 8 bits entrelacés).
- Signal : somme de K exponentielles complexes aux décalages `o_k = ton_k − centre_tx`. Amplitude par ton : `floor(120 / K)` pas de quantification (60 pour deux tons), pour ne jamais écrêter.
- Le fichier est rejoué en boucle par `hackrf_transfer -R`. Pour que le raccord soit invisible **quelle que soit la version de l'outil**, sa longueur `N` (en échantillons) doit vérifier les deux conditions :
  1. `N` multiple de 131 072 (le fichier fait un nombre entier de tampons USB de 262 144 octets) ;
  2. `N·o_k / fs` entier pour chaque ton (nombre entier de périodes).
  Prendre le plus petit `N = 131072·m`, `m ≥ 1`, qui convient. Pour des décalages multiples de 25 kHz à 2 MS/s, `m = 5` (655 360 échantillons, 1,3 Mo). Refuser (`ValueError`) si `m > 125`.
- Commande générée :
  `hackrf_transfer -t <fichier> -R -f <centre_tx> -s 2000000 -b 1750000 -a 0 -x 30`
- Réglages par défaut : amplificateur **coupé** (`-a 0`), gain `-x 30`. `-a 1` n'est accepté qu'avec `--allow-amp`. Avant d'émettre, afficher les fréquences, le gain et le rappel « émission RF : accord des organisateurs requis ».

### 5.3 Modèle du signal reçu, et pourquoi l'enveloppe

Pour le ton `k` de fréquence `f_k`, après filtrage étroit autour de ce ton :

`z_k(t) = e^{jφ(t)} · [ A_k + B_k · e^{jψ_k(t)} ] + bruit`

- `φ(t)` : phase commune (écart de fréquence entre les deux oscillateurs, jusqu'à ±20 kHz, qui dérive, plus leur bruit de phase).
- `A_k` : trajet direct plus tout ce qui est fixe (complexe, constant). C'est la référence.
- `B_k·e^{jψ_k(t)}` : écho de la cible, avec `ψ_k(t) = −2π·f_k·(2R(t) − L)/c + cste`, `L` = distance entre antennes.

Comme `B ≪ A` : `|z_k(t)| ≈ |A_k| + B_k·cos(ψ_k(t) − arg A_k)`.

**L'enveloppe ne dépend pas de `φ(t)`** : le bruit de phase des deux oscillateurs disparaît exactement. Constaté sur prototype : avec un bruit de phase réaliste, la voie « partie réelle après correction de phase » produit de fausses raies vers 14 Hz et rate un écho à −70 dBc, alors que la voie enveloppe le détecte à 25 dB. Donc : **détection, Doppler et distance se calculent sur `|z_k|`**.

Conséquences :
- L'enveloppe est un signal réel : son spectre ne donne que `|f_D|`. Le signe se retrouve autrement (§5.6).
- La phase de la raie Doppler dans l'enveloppe du ton `k` vaut `s·(ψ_k − arg A_k)`, avec `s = +1` si la cible approche, `−1` si elle s'éloigne.

### 5.4 Découpage en canaux (`channelizer.py`)

Entrée : IQ complexe à 2,4 MS/s (`cu8` du RTL-SDR converti par `(u − 127,5)/127,5`). Sortie : pour chaque ton, un signal complexe « temps lent » à **1 kHz**.

Pour chaque ton, de décalage nominal `o_k = ton_k − centre_rx` :

1. **Étage 1** (fréquence fixe) : multiplier par `exp(−j2π·o_k·n/fs)`. Comme `o_k` est multiple de 1 kHz, cette suite est périodique sur 2 400 échantillons : la précalculer une fois. Puis moyenner par blocs de 24 → flux à **100 kHz**.
2. **Acquisition** (sur le premier bloc de 0,1 s, puis à chaque perte d'accrochage) : FFT fenêtrée (Hann) du flux à 100 kHz, complétée de zéros à 32 768 points ; pic le plus fort dans ±40 kHz ; interpolation parabolique → `δ̂_k`.
3. **Étage 2** (fréquence suivie) : multiplier par un oscillateur numérique à `δ̂_k`, **à phase continue d'un bloc au suivant**, puis moyenner par blocs de 100 → **1 kHz**.
4. **Suivi** : à chaque bloc, `f_res = angle(Σ z[n+1]·conj(z[n])) · 1000/(2π)` ; `δ̂_k += 0,5·f_res`. Il suffit de tenir le ton à ±100 Hz du centre : l'enveloppe est insensible au reste.
5. **Perte d'accrochage** : si le niveau du ton chute de plus de 20 dB par rapport à l'acquisition, ou si `|f_res| > 300 Hz`, refaire l'acquisition au bloc suivant et marquer le bloc `locked=False` (les trames qui le contiennent donnent `detected:false`).

Chaque ton est suivi **indépendamment** : l'écart entre tons reçus n'est pas exactement Δf (les horloges d'échantillonnage diffèrent de ~20 ppm, soit ~20 Hz sur 1 MHz).

Taille de bloc de lecture : 240 000 échantillons (0,1 s), soit 100 échantillons lents par bloc. Toute taille de bloc multiple de 2 400 doit fonctionner, et le résultat doit être identique que l'on traite 1 s en un bloc ou en dix (à 1e-4 près en relatif, hors transitoire d'acquisition).

### 5.5 Détection et Doppler (`doppler.py`)

Trame : `frame_len = 512` échantillons lents (0,512 s), pas `hop = 128` (0,128 s), `nfft = 1024`. Résolution ≈ 1,95 Hz.

Pour chaque trame, avec `z` de forme `(K, 512)` :

1. Pour chaque ton : `env = |z_k|` ; `a_k = env/mean(env) − 1` ; retirer la tendance linéaire (ajustement de degré 1) ; fenêtre de Hann ; `X_k = rfft(a_k·w, nfft)` ; `P_k = |X_k|²`.
2. Bande de recherche : `f_min = 2·v_min/λ`, `f_max = 2·v_max/λ`, avec `v_min = 2 m/s`, `v_max = 30 m/s`, `λ = c / moyenne(tons)` (11,6 à 174 Hz).
3. Bruit par ton : `noise_k = median(P_k[bande]) / ln 2`. Spectre combiné : `S = (1/K)·Σ_k P_k / noise_k` (c'est déjà un SNR linéaire moyen).
4. **Règle anti-fouillis lent** : chercher le maximum de `S` sur la bande élargie `[max(f_min/2, 4 Hz), f_max]`. Si ce maximum tombe sous `f_min`, la trame est déclarée **non détectée** (motif `slow_clutter`), même si un pic dépasse le seuil dans la bande : c'est le débordement d'un objet lent (piéton).
5. Sinon, pic `b = argmax S[bande]` ; `snr_db = 10·log10(S[b])` ; fréquence affinée par interpolation parabolique sur `log S` ; `detected = snr_db ≥ detect_snr_db` (défaut 13 dB).
6. Si un bloc de la trame est `locked=False` ou si l'écrêtage dépasse 1 % : `detected = False`.

### 5.6 Distance et signe (K ≥ 2)

Avec les deux tons extrêmes (`lo`, `hi`), `Δf = f_hi − f_lo`, `R_u = c/(2Δf)` :

```
Δθ  = angle( X_hi[b] · conj(X_lo[b]) )
ρ   = ((−Δθ) mod 2π) · c / (4π·Δf)            # dans [0, R_u)
si ρ < R_u/2 :  s = +1 (approche),   R = ρ
sinon        :  s = −1 (éloignement), R = R_u − ρ
range_m = R + baseline_m/2 + range_offset_m
```

Cela suppose la cible à moins de `R_u/2` (75 m en `wide`), toujours vrai vu la portée. Vérifié sur prototype dans les deux sens de vol : erreur médiane < 1 m à −50 dBc, ~2 m à −70 dBc.

- `range_sigma_m = max(0,5 ; c/(4πΔf)·sqrt(1/(2·snr_lo) + 1/(2·snr_hi)))`, avec `snr_k = P_k[b]/noise_k`.
- La distance n'est publiée que si `detected`, si chaque ton a `snr_k ≥ range_min_snr_db` (10 dB) et si `0 < R ≤ max_range_m` (défaut `R_u/2`). Sinon `range_m = range_sigma_m = null`.
- `range_offset_m` (défaut 0) vient de la calibration (§6.11) : le fouillis fixe déplace la phase de référence, ce qui crée un biais constant tant que l'installation ne bouge pas.

**Signe du Doppler**, par ordre de priorité (`sign_source`) :

1. `"mt"` : le signe `s` ci-dessus, si la distance est publiée et si `ρ` est à plus de `2·range_sigma_m` de 0 et de `R_u`.
2. `"iq"` : repli par asymétrie du spectre complexe. Pour chaque ton : ajuster une phase linéaire sur `unwrap(angle(z_k))`, `d_k = mean(|z_k|)·exp(j·phase_ajustée)`, `c_k = z_k/d_k − 1` (moyenne retirée), `XC_k = fft(c_k·w, nfft)`. `asym_db = 10·log10(Σ_k|XC_k[b]|² / Σ_k|XC_k[nfft−b]|²)`. Si `asym_db ≥ +6` → `s = +1` ; si `≤ −6` → `s = −1`. (Cette voie subit le bruit de phase : elle ne marche qu'à fort écho.)
3. `"prev"` : signe de la dernière détection si elle a moins de 1 s.
4. `"default"` : `s = +1` (approche, cas prudent).

Puis `doppler_hz = s·f̂` et `v_radial_mps = −doppler_hz·λ/2`.

En profil `cw` (un ton) : pas de distance, signe par 2, 3 ou 4.

### 5.7 Point de vigilance : quantification 8 bits sans bruit

Constaté sur prototype : si le bruit à l'entrée du convertisseur est inférieur à ~0,5 pas de quantification, la quantification devient une distorsion déterministe et **biaise la distance** (+9 m en profil `legal`). Avec ≥ 0,5 pas efficace de bruit, le biais disparaît.

- Le simulateur ajoute par défaut un bruit de 0,7 pas efficace par voie (I et Q).
- Sur le terrain : ne pas descendre le gain du RTL-SDR plus bas que nécessaire (voir `radar gain-scan`, §6.10).

---

## 6. Architecture logicielle

### 6.1 Arborescence

```
radar/
├── pyproject.toml            # L0
├── .python-version           # L0 : "3.12"
├── README.md                 # L0 (squelette), L11 (final)
├── src/radar/
│   ├── __init__.py           # L0
│   ├── __main__.py           # L0 : appelle cli.main()
│   ├── cli.py                # L0 : aiguilleur de sous-commandes (complet dès L0)
│   ├── config.py             # L0
│   ├── types.py              # L0 : Detection, IQSource
│   ├── iqformat.py           # L0 : conversions cu8 / cs8
│   ├── messages.py           # L1
│   ├── fake_udp.py           # L1
│   ├── listen.py             # L1
│   ├── link.py               # L2
│   ├── sim.py                # L2
│   ├── txgen.py              # L3
│   ├── hackrf_tx.py          # L3
│   ├── channelizer.py        # L4
│   ├── doppler.py            # L5
│   ├── sources.py            # L6
│   ├── pipeline.py           # L7
│   ├── recorder.py           # L7
│   ├── diag.py               # L9
│   └── calibrate.py          # L9
├── tools/
│   ├── fake_hackrf_transfer.py   # L3
│   └── fake_rtl_sdr.py           # L6
├── scripts/
│   ├── radar                 # L8 : lanceur shell sans uv (PYTHONPATH=src python3 -m radar "$@")
│   ├── pi_bundle.sh          # L8
│   ├── pi_setup.sh           # L8
│   └── deploy_pi.sh          # L8
├── fixtures/                 # L1
├── tests/                    # un fichier par lot, voir §8
└── docs/
    ├── RUNBOOK.md            # L11 (reprend et complète le §9)
    └── DECISIONS.md          # L0 crée, chaque lot ajoute ses lignes à la fin
```

`.gitignore` : ajouter `runs/`, `bundle/`, `dist/`, `*.npz`, `uv.lock` **non** ignoré (le committer).

### 6.2 `pyproject.toml` (L0, complet dès le départ)

- `name = "radar"`, `requires-python = ">=3.11"`, `dependencies = ["numpy>=1.24"]`.
- `[project.optional-dependencies] plot = ["matplotlib>=3.7"]`.
- `[dependency-groups] dev = ["pytest>=8"]`.
- `[project.scripts] radar = "radar.cli:main"`.
- Backend `hatchling`, paquet dans `src/radar`.
- `[tool.pytest.ini_options] testpaths = ["tests"]`, marqueur `slow` déclaré.

Commandes de référence : `uv sync` puis `uv run pytest -q` et `uv run radar --help`.

### 6.3 `cli.py` (L0) : aiguilleur figé

Pour éviter que plusieurs lots modifient le même fichier, `cli.py` contient dès L0 la table complète ; chaque module fournit `main(argv: list[str]) -> int` et gère ses propres arguments avec `argparse`. L'import est paresseux ; si le module n'existe pas encore, afficher « sous-commande pas encore implémentée » et rendre le code 2.

| Sous-commande | Module:fonction | Lot |
|---|---|---|
| `fake` | `radar.fake_udp:main` | L1 |
| `listen` | `radar.listen:main` | L1 |
| `budget` | `radar.link:main` | L2 |
| `sim` | `radar.sim:main` | L2 |
| `txgen` | `radar.txgen:main` | L3 |
| `tx` | `radar.hackrf_tx:main` | L3 |
| `run` | `radar.pipeline:main` | L7 |
| `replay` | `radar.pipeline:main_replay` | L7 |
| `gain-scan` | `radar.diag:main_gain_scan` | L9 |
| `check` | `radar.diag:main_check` | L9 |
| `calibrate` | `radar.calibrate:main` | L9 |
| `plot` | `radar.plot:main` | bonus B2 |

`radar --help` liste les sous-commandes avec une ligne de description (table statique dans `cli.py`).

### 6.4 `config.py` (L0)

```python
C = 299_792_458.0

@dataclass(frozen=True)
class RadarConfig:
    profile: str = "wide"
    tones_hz: tuple[float, ...] = (868.950e6, 869.950e6)
    # émission (HackRF)
    tx_center_hz: float = 869.675e6
    tx_sample_rate: int = 2_000_000
    tx_bb_filter_hz: int = 1_750_000
    tx_vga_gain_db: int = 30            # option -x, 0..47
    tx_amp_enable: bool = False         # option -a
    # réception (RTL-SDR)
    rx_center_hz: float = 869.450e6
    rx_sample_rate: int = 2_400_000
    rx_gain_db: float = 20.7            # option -g
    rx_ppm: int = 0
    # traitement
    stage1_rate: int = 100_000
    slow_rate: int = 1_000
    frame_len: int = 512
    hop: int = 128
    nfft: int = 1024
    v_min_mps: float = 2.0
    v_max_mps: float = 30.0
    detect_snr_db: float = 13.0
    range_min_snr_db: float = 10.0
    max_range_m: float | None = None    # None -> unambiguous_range_m / 2
    baseline_m: float = 1.0             # distance entre antennes
    range_offset_m: float = 0.0         # calibration
    # sortie
    udp_host: str = "127.0.0.1"
    udp_port: int = 5005
```

Propriétés : `n_tones`, `wavelength_m` (c / moyenne des tons), `delta_f_hz` (max − min, 0 si un ton), `unambiguous_range_m`, `rx_offsets_hz`, `tx_offsets_hz`, `doppler_band_hz` → `(f_min, f_max)`, `chunk_samples` (= `rx_sample_rate // 10`).

Fonctions :
- `RadarConfig.from_profile(name: str, **overrides) -> RadarConfig` avec les trois profils du §5.1.
- `cfg.validate() -> None` : lève `ValueError` avec un message clair (contraintes du §5.1, rapports de décimation entiers, `hop ≤ frame_len ≤ nfft`).
- `add_common_args(parser)` et `config_from_args(args) -> RadarConfig` : options communes `--profile`, `--tones`, `--tx-center`, `--rx-center`, `--rx-gain`, `--tx-gain`, `--allow-amp`, `--v-min`, `--v-max`, `--snr`, `--baseline`, `--range-offset`, `--host`, `--port`, `--config FICHIER.json`.
- Ordre de priorité : profil < fichier `--config` < fichier de calibration `radar_calib.json` du répertoire courant s'il existe (seulement `range_offset_m`, `baseline_m`, `rx_gain_db`) < options de ligne de commande.

### 6.5 `types.py` et `iqformat.py` (L0)

```python
@dataclass
class Detection:
    t: float
    detected: bool
    doppler_hz: float                 # 0.0 si non détecté
    v_radial_mps: float               # 0.0 si non détecté
    snr_db: float
    range_m: float | None
    range_sigma_m: float | None
    # debug, jamais envoyé sur le port 5005
    sign_source: str = "none"         # "mt" | "iq" | "prev" | "default" | "none"
    reason: str = ""                  # "", "below_threshold", "slow_clutter", "unlocked", "clipping"
    tone_snr_db: tuple[float, ...] = ()
    direct_dbfs: tuple[float, ...] = ()
    freq_offset_hz: tuple[float, ...] = ()

class IQSource(Protocol):
    sample_rate: int
    def read(self, n: int) -> np.ndarray | None: ...   # complex64, longueur n ; None en fin de flux
    def close(self) -> None: ...
```

`iqformat.py` :
- `cu8_to_complex(buf) -> np.ndarray[complex64]` : `(u − 127.5)/127.5`, I puis Q.
- `complex_to_cu8(x) -> np.ndarray[uint8]` : `clip(round(x·127.5 + 127.5), 0, 255)`.
- `complex_to_cs8(x, scale) -> np.ndarray[int8]`.
- `clip_fraction(buf_u8) -> float` : part des octets égaux à 0 ou 255.

### 6.6 `messages.py`, `fake_udp.py`, `listen.py` (L1)

```python
KEYS = ("src", "t", "detected", "range_m", "range_sigma_m", "doppler_hz", "v_radial_mps", "snr_db")
def detection_to_message(det: Detection) -> dict        # arrondis et règles du §4, ordre des clés garanti
def encode(msg: dict) -> bytes                           # JSON compact + "\n"
def parse(line: bytes | str) -> dict
def validate(msg: dict) -> None                          # ValueError si non conforme au §4
class UdpSender:
    def __init__(self, host: str, port: int, mirrors: list[tuple[str, int]] = ())
    def send(self, msg: dict) -> None                    # ne lève jamais sur erreur réseau : compte et journalise
    def close(self) -> None
```

`radar fake` : émet des messages conformes **sans traitement du signal**, à partir de la cinématique d'un scénario.
- Options : `--scenario {approach,recede,flyby,hover,empty}` (défaut `flyby`), `--duration S`, `--loop`, `--rate 7.8`, `--host`, `--port`, `--seed`, `--stdout` (écrit aussi les lignes sur la sortie standard), `--no-realtime`.
- Modèle : SNR tiré de `link.py` (ou d'une formule locale tant que L2 n'est pas fusionné : `snr_db = 16 + 40·log10(22/R)`), détection si SNR ≥ 13 dB **et** |v| ≥ 2 m/s, distance bruitée avec le `σ_R` du §3.3, `range_m = null` si SNR < 10 dB.
- Scénario `flyby` : 45 m → 6 m à −5 m/s, 3 s de vol stationnaire (non détecté), retour à +5 m/s.

`radar listen` : `--port 5005`, `--count N`, `--timeout S`, `--validate` (vérifie les messages `src:"radar"` et sort en code 1 si l'un est invalide). Affiche chaque ligne reçue. Lier la socket avec `SO_REUSEADDR`.

### 6.7 `link.py` et `sim.py` (L2)

`link.py` :
```python
def echo_to_direct_db(range_m, rcs_m2=0.01, coupling_db=-40.0, freq_hz=869.45e6, gt_dbi=2.15, gr_dbi=2.15) -> float
def detection_range_m(floor_dbc=-70.0, rcs_m2=0.01, coupling_db=-40.0, ...) -> float
def range_sigma_m(snr_lo_db, snr_hi_db, delta_f_hz) -> float
```
Formule : `10·log10(Gt·Gr·λ²·σ / ((4π)³·R⁴)) − coupling_db`. Contrôle : `echo_to_direct_db(10, coupling_db=-40)` ≈ −57,9 (±0,3 dB).
`radar budget` affiche le tableau portée / couplage du §3.2 pour le profil choisi.

`sim.py` :
```python
@dataclass
class Target:
    r0_m: float; v_mps: float; rcs_m2: float = 0.01
    accel_mps2: float = 0.0; t_start: float = 0.0; t_end: float = float("inf")

@dataclass
class SimParams:
    direct_dbfs: float = -12.0        # niveau du trajet direct, par ton
    coupling_db: float = -40.0
    noise_rms_lsb: float = 0.7        # bruit par voie, en pas de quantification
    cfo_hz: float = 7300.0            # écart de fréquence commun
    cfo_drift_hz_s: float = 2.0
    phase_noise_rw: float = 2e-4      # écart-type du pas de marche aléatoire, rad par échantillon
    quantize: bool = True
    echo_dbc_override: float | None = None   # force le niveau d'écho (tests)
    seed: int = 0

class IQSimulator:                     # respecte IQSource
    def __init__(self, cfg: RadarConfig, params: SimParams, targets: list[Target]): ...
    def read(self, n: int) -> np.ndarray       # complex64, continu d'un appel au suivant, déterministe pour une graine donnée
    def truth(self, t: float) -> list[tuple[float, float]]   # (R, v) de chaque cible à l'instant t

def scenario(name: str) -> tuple[SimParams, list[Target], float]   # paramètres, cibles, durée
```

Modèle (identique au §5.3) : pour chaque ton, direct `A·e^{j(2π·o_k·t + φ(t) − 2π·f_k·L/c)}` et, par cible, écho `B(t)·e^{j(2π·o_k·t + φ(t) − 2π·f_k·2R(t)/c)}`, avec `B(t) = A·10^(echo_to_direct_db(R(t))/20)`, `R(t)` borné à 1 m au minimum. `φ(t)` commun à tous les tons et trajets. Puis bruit gaussien, puis quantification `cu8` (aller-retour `complex_to_cu8` / `cu8_to_complex`).

Performance : calculer le facteur lent `B(t)·e^{−j2π f_k 2R(t)/c}` à 1 kHz et l'étendre par répétition ; cible ≥ 2× le temps réel sur le PC.

Scénarios nommés : `approach` (40 m → 5 m, −5 m/s), `recede` (8 m → 40 m, +5 m/s), `flyby`, `hover` (20 m, 0 m/s), `empty`, `walker` (σ = 0,5 m², 10 m, −1,4 m/s), `weak` (écho forcé à −70 dBc, 30 m, −5 m/s).

`radar sim --scenario approach --seconds 10 --out fichier.cu8` écrit un fichier IQ et un `fichier.cu8.json` (métadonnées : fréquences, débit, scénario, graine).

### 6.8 `txgen.py`, `hackrf_tx.py`, `tools/fake_hackrf_transfer.py` (L3)

```python
def tx_buffer_length(offsets_hz: Sequence[float], fs: int) -> int          # règle du §5.2
def make_tone_buffer(offsets_hz, fs, amplitude: int | None = None) -> np.ndarray   # int8, I/Q entrelacés
def write_tone_file(cfg: RadarConfig, path: Path | None = None) -> Path     # défaut : ~/.cache/radar/tones_<empreinte>.cs8
def build_command(cfg: RadarConfig, path: Path) -> list[str]                # §5.2 ; binaire = $RADAR_HACKRF_BIN ou "hackrf_transfer"
class HackrfTx:
    def __init__(self, cfg: RadarConfig, allow_amp: bool = False): ...
    def start(self) -> None          # écrit le fichier, lance le sous-processus, vérifie qu'il vit encore après 1 s
    def is_alive(self) -> bool
    def stop(self) -> None           # SIGINT, puis SIGKILL après 2 s
    def stderr_tail(self, n: int = 20) -> list[str]
```
`radar txgen --out f.cs8` écrit le fichier et affiche sa durée et la commande. `radar tx` émet jusqu'à Ctrl-C et affiche la fin de la sortie d'erreur si le processus meurt (message clair si « No HackRF boards found »).
`tools/fake_hackrf_transfer.py` : accepte les mêmes options, vérifie que le fichier existe, écrit ses arguments dans `$FAKE_HACKRF_LOG` s'il est défini, puis attend SIGINT.

### 6.9 `sources.py`, `pipeline.py`, `recorder.py`, `tools/fake_rtl_sdr.py` (L6, L7)

`sources.py` (L6) :
```python
class SimSource(IQSource):        # enveloppe IQSimulator ; realtime=True cadence la lecture à la vitesse réelle
class FileSource(IQSource):       # fichier .cu8 ; lit le .json voisin s'il existe ; realtime optionnel
class RtlSdrSource(IQSource):     # sous-processus rtl_sdr
    def __init__(self, cfg: RadarConfig, settle_s: float = 0.5): ...
    def build_command(self) -> list[str]
```
Commande : `rtl_sdr -f <centre_rx> -s 2400000 -g <gain> -p <ppm> -` (binaire = `$RADAR_RTL_SDR_BIN` ou `rtl_sdr`). Lire exactement `2n` octets par appel (boucler sur les lectures partielles). Jeter les `settle_s` premières secondes. Si le processus meurt : lever `RuntimeError` avec la fin de sa sortie d'erreur.
`tools/fake_rtl_sdr.py` : mêmes options ; écrit sur la sortie standard le `cu8` d'un `IQSimulator` (scénario pris dans `$FAKE_RTL_SCENARIO`, défaut `approach`), cadencé en temps réel sauf si `$FAKE_RTL_FAST=1`.

`pipeline.py` (L7) :
```python
def run_pipeline(cfg, source: IQSource, sinks: list[Callable[[Detection], None]],
                 recorder: "Recorder | None" = None, max_seconds: float | None = None,
                 t0: float | None = None) -> dict      # rend des statistiques (trames, détections, pertes)
```
- Boucle : `source.read(cfg.chunk_samples)` → `Channelizer.process` → tampon glissant → une trame tous les `hop` échantillons lents → `DopplerProcessor.process_frame` → chaque puits.
- Horodatage : `t = t0 + (indice du centre de trame) / slow_rate`. `t0` = `time.time()` à la réception du premier bloc, moins la durée de ce bloc. Pour un rejeu, `t0` vient des métadonnées ou de l'heure courante.
- Puits fournis : `UdpSink(cfg)` (via `messages.py`) et `ConsoleSink` (une ligne lisible par trame : heure, `DET`/`---`, SNR, Doppler, vitesse, distance ± sigma, source du signe, niveau direct, écart de fréquence).
- Arrêt propre sur Ctrl-C (fermer source, émetteur, enregistreur).

`radar run` : `--source {rtl,sim,file}` (défaut `rtl`), `--scenario`, `--file`, `--tx` (lance aussi `HackrfTx`), `--record` (temps lent + détections), `--record-iq SECONDES` (IQ brut, défaut 0, plafonné à 120 s), `--mirror HOST:PORT` (copie UDP supplémentaire), `--quiet`, `--max-seconds`, plus les options communes.
`radar replay CHEMIN` : rejoue un `.cu8` ou un `slow_*.npz` dans le même traitement ; `--no-realtime` par défaut.

`recorder.py` (L7) : dossier `runs/<AAAAMMJJ-HHMMSS>/` contenant `config.json`, `detections.jsonl` (une `Detection` complète par ligne, champs debug compris), `slow_000.npz`, `slow_001.npz`… (un fichier par minute : `z` de forme `(K, N)` complex64, `t0`, `slow_rate`, `locked`), et `iq.cu8` + `iq.cu8.json` si demandé.

### 6.10 `diag.py` (L9) : outils de mise en route

- `radar gain-scan [--source rtl|sim]` : pour chaque gain de la liste du RTL-SDR V4 (`0.0 0.9 1.4 2.7 3.7 7.7 8.7 12.5 14.4 15.7 16.6 19.7 20.7 22.9 25.4 28.0 29.7 32.8 33.8 36.4 37.2 38.6 40.2 42.1 43.4 43.9 44.5 48.0 49.6`), lit 0,3 s et affiche : valeur efficace en pas de quantification, niveau de crête en dBFS, part d'échantillons écrêtés. Recommande **le gain le plus élevé sans écrêtage** (part écrêtée < 1e-4 et crête < −1 dBFS) et propose de l'écrire dans `radar_calib.json` (`--save`).
  À lancer deux fois : émetteur éteint (bruit seul : doit dépasser 0,5 pas efficace, cf. §5.7) puis émetteur allumé.
- `radar check [--seconds 10]` : émetteur allumé, affiche chaque seconde, par ton : niveau du trajet direct (dBFS), écart de fréquence (Hz), état d'accrochage ; puis écrêtage (%), **plancher de détection en dBc** (seuil de 13 dB au-dessus du bruit médian de l'enveloppe) et la portée correspondante pour 0,01 m² aux couplages −30 / −40 / −50 dB (via `link.py`). Sert d'« isolomètre » : on déplace les antennes pour **faire baisser le niveau direct**, puis on remonte le gain.
- Code de sortie 0 si les deux tons sont accrochés et l'écrêtage < 1 %, sinon 1 avec un diagnostic en français.

### 6.11 `calibrate.py` (L9)

`radar calibrate --true-range 10 [--seconds 20] [--v-min 0.5]` : une personne se tient à la distance indiquée et agite d'avant en arrière une plaque métallique. Le programme prend la **médiane** des distances publiées (au moins 20 trames avec distance, sinon échec expliqué), calcule `range_offset_m = true_range − médiane` (ajouté à l'éventuel décalage existant) et l'écrit dans `radar_calib.json`. Affiche aussi l'écart-type. Fonctionne avec `--source sim` pour les tests.

### 6.12 Scripts Pi (L8)

- `scripts/radar` : `PYTHONPATH="$(dirname "$0")/../src" exec python3 -m radar "$@"`.
- `scripts/pi_bundle.sh` (à lancer **cette nuit** sur le PC, sans sudo, réseau requis) : remplit `bundle/` avec
  - l'archive source du pilote : `https://github.com/rtlsdrblog/rtl-sdr-blog/archive/refs/heads/master.tar.gz` ;
  - les roues numpy pour la Pi : `uv run --with pip python -m pip download numpy --only-binary=:all: --platform manylinux2014_aarch64 --platform manylinux_2_28_aarch64 --python-version 3.11 -d bundle/wheels` puis idem avec `3.13` ;
  - un `bundle/MANIFEST.txt` (fichiers, tailles, sommes SHA-256).
  Le script doit être idempotent et ne pas échouer si un téléchargement rate : il le signale et continue.
- `scripts/pi_setup.sh` (à lancer **sur la Pi**, utilise `sudo`) :
  1. `sudo apt-get update && sudo apt-get install -y hackrf rtl-sdr python3-numpy chrony` ;
  2. vérifie le pilote V4 : `strings "$(ldconfig -p | awk '/librtlsdr.so/{print $NF; exit}')" | grep -q "Blog V4"` ; sinon compile le pilote depuis `bundle/` (`apt-get install -y cmake build-essential libusb-1.0-0-dev pkg-config`, `cmake -DINSTALL_UDEV_RULES=ON -DDETACH_KERNEL_DRIVER=ON`, `make`, `sudo make install`, `sudo ldconfig`) ;
  3. écrit `/etc/modprobe.d/blacklist-rtlsdr.conf` (`blacklist dvb_usb_rtl28xxu`) et décharge le module ;
  4. si `python3 -c "import numpy"` échoue : installe la roue de `bundle/wheels` (`pip install --no-index --find-links ... --break-system-packages numpy`) ;
  5. affiche un bilan : versions, `hackrf_info`, `rtl_test -t` (2 s), `python3 -m radar --help`.
  Chaque étape affiche OK ou ÉCHEC et le script continue.
- `scripts/deploy_pi.sh utilisateur@hôte` : `rsync -az --delete` de `src/ tools/ scripts/ fixtures/ bundle/ pyproject.toml` vers `~/radar/` sur la Pi.

Ces scripts ne peuvent pas être exécutés cette nuit : les valider par `bash -n` et, si `shellcheck` est présent, `shellcheck`.

---

## 7. Ce qui est testable cette nuit, et ce qui ne l'est pas

**Testable cette nuit, sans matériel ni sudo** : tout le traitement sur signal simulé, le contrat UDP en boucle locale, la génération du fichier d'émission, les sous-processus grâce aux faux binaires (`RADAR_RTL_SDR_BIN`, `RADAR_HACKRF_BIN`), l'enregistrement et le rejeu.

**À valider demain avec le matériel** (le runbook donne l'ordre) :
1. Puissance réelle du HackRF pour `-x 30` (mesure au RSA306B par câble).
2. Écart de fréquence réel entre HackRF et RTL-SDR (attendu < 20 kHz) et sa dérive à chaud.
3. Couplage direct réel et isolation atteignable avec les antennes disponibles : c'est ce qui fixe la portée.
4. Bruit de phase et bruit d'amplitude réels (plancher de détection en dBc).
5. Raccord du fichier rejoué par `hackrf_transfer -R` (pas de raie parasite à la cadence de répétition, ~3 Hz).
6. Version de `rtl-sdr` sur la Pi et prise en charge du V4.
7. Charge processeur de la Pi (attendu : < 50 % d'un cœur) et pertes d'échantillons USB.
8. Surface équivalente radar réelle des drones, et polarisation la plus favorable.
9. Biais de distance dû au fouillis fixe (calibration).
10. Parasites à 50 / 100 Hz sur alimentation secteur (8,6 et 17 m/s à 869 MHz).

---

## 8. Lots de travail

Vagues : L0 seul ; puis vague 1 en parallèle ; puis vague 2 ; puis vague 3 ; bonus ensuite. **Chaque lot ne touche que ses fichiers** (plus une ligne ajoutée en fin de `docs/DECISIONS.md`). Chaque lot se termine par `uv run pytest -q` vert sur l'ensemble du dépôt et un commit.

Les tests des lots de la vague 1 fabriquent leurs signaux **eux-mêmes en numpy** (pas d'import de `sim.py`), pour rester indépendants.

| Lot | Vague | Durée | Dépend de | Fichiers |
|---|---|---|---|---|
| L0 Socle | 0 | 20 min | — | `pyproject.toml`, `.python-version`, `.gitignore`, `README.md`, `src/radar/{__init__,__main__,cli,config,types,iqformat}.py`, `tests/test_config.py`, `tests/test_iqformat.py`, `tests/test_cli.py`, `docs/DECISIONS.md` |
| L1 Contrat UDP | 1 | 30 min | L0 | `messages.py`, `fake_udp.py`, `listen.py`, `fixtures/*`, `tests/test_messages.py`, `tests/test_fake_udp.py` |
| L2 Bilan + simulateur | 1 | 45 min | L0 | `link.py`, `sim.py`, `tests/test_link.py`, `tests/test_sim.py` |
| L3 Émission | 1 | 30 min | L0 | `txgen.py`, `hackrf_tx.py`, `tools/fake_hackrf_transfer.py`, `tests/test_txgen.py`, `tests/test_hackrf_tx.py` |
| L4 Canaux | 1 | 45 min | L0 | `channelizer.py`, `tests/test_channelizer.py` |
| L5 Doppler + distance | 1 | 60 min | L0 | `doppler.py`, `tests/test_doppler.py` |
| L8 Scripts Pi | 1 | 30 min | L0 | `scripts/*`, `tests/test_scripts.py` |
| L6 Sources | 2 | 30 min | L2 | `sources.py`, `tools/fake_rtl_sdr.py`, `tests/test_sources.py` |
| L7 Chaîne temps réel | 2 | 60 min | L1, L4, L5 | `pipeline.py`, `recorder.py`, `tests/test_pipeline.py` |
| L10 Intégration | 3 | 45 min | tous | `tests/test_e2e.py` ; corrections dans les modules concernés (seul lot autorisé à retoucher les fichiers des autres) |
| L9 Mise en route | 3 (après L10) | 45 min | L10 | `diag.py`, `calibrate.py`, `tests/test_diag.py`, `tests/test_calibrate.py` |
| L11 Documentation | 3 (après L10) | 20 min | L10 | `README.md`, `docs/RUNBOOK.md` |

L7 teste avec une source factice définie dans son fichier de test (elle génère deux tons et un écho en numpy) ; il ne dépend pas de L6.

### Critères d'acceptation

**L0** — `uv sync && uv run pytest -q` vert ; `uv run radar --help` liste les 12 sous-commandes ; `uv run radar run` rend le code 2 avec « pas encore implémentée ».
Tests : les trois profils valident ; `wide` donne `delta_f_hz == 1e6`, `unambiguous_range_m ≈ 149,9`, bande Doppler ≈ (11,6 ; 174) Hz ; un ton à 300 Hz d'un multiple de 1 kHz est refusé ; aller-retour `cu8` exact à ±1 pas.

**L1** — `uv run pytest -q tests/test_messages.py tests/test_fake_udp.py` vert. Tests : la première fixture est reproduite **octet pour octet** par `encode(detection_to_message(...))` ; toutes les fixtures radar passent `validate` ; `validate` refuse une clé manquante, une clé en trop, un `NaN`, `range_m` nul avec sigma non nul ; non détecté ⇒ `doppler_hz == 0.0`.
Démonstration : `uv run radar listen --port 5599 --count 5 --timeout 10 --validate & uv run radar fake --scenario flyby --duration 3 --port 5599 --no-realtime ; wait` sort en code 0.

**L2** — `tests/test_link.py`, `tests/test_sim.py` verts. Tests : `echo_to_direct_db(10, coupling_db=-40) ≈ −57,9 ± 0,3` ; portées du §3.2 à ±15 % ; simulateur déterministe pour une graine ; lectures 1×240 000 et 10×24 000 identiques ; sortie bornée à |I|,|Q| ≤ 1 ; spectre : deux raies aux décalages attendus + `cfo_hz` à ±20 Hz, au niveau `direct_dbfs` ±1 dB ; scénario `weak` : raie latérale à `f_D` de niveau −70 dBc ±2 dB (mesurée sur un essai sans bruit ni quantification) ; vitesse ≥ 2× temps réel (test `slow`).

**L3** — `tests/test_txgen.py`, `tests/test_hackrf_tx.py` verts. Tests : longueur du tampon multiple de 131 072 et nombre entier de périodes pour `wide`, `legal`, `cw` ; `max|échantillon| ≤ 127` ; **raccord** : le tampon répété trois fois a un spectre dont tout ce qui est hors des tons est sous −40 dBc ; décalage non multiple de 1 kHz ⇒ `ValueError` ; `build_command` produit exactement la commande du §5.2 ; `HackrfTx` démarre et s'arrête avec `RADAR_HACKRF_BIN=tools/fake_hackrf_transfer.py` ; `-a 1` refusé sans `allow_amp`.

**L4** — `tests/test_channelizer.py` vert. Tests (signal fait de deux tons + écart de 7,3 kHz + dérive 2 Hz/s + bruit) : sortie de forme `(2, n/2400)` ; `δ̂` à ±10 Hz de la vérité après acquisition ; `|z_k|` constant à ±1 % ; niveau rapporté à ±0,5 dB ; modulation d'amplitude de 1 % à 30 Hz retrouvée dans `|z_k|` à ±10 % ; découpage en blocs indifférent (cf. §5.4) ; chute de 30 dB du ton ⇒ `locked=False` puis réaccrochage ; débit ≥ 5× temps réel sur le PC (test `slow`).

**L5** — `tests/test_doppler.py` vert. Les tests construisent directement `z_k[n] = e^{jφ[n]}·(A_k + B·e^{jψ_k[n]}) + bruit` à 1 kHz, avec `φ` = marche aléatoire forte (`0,01 rad` par échantillon lent). Cas, tous avec `A = 0,25` et bruit donnant ~25 dB de SNR sauf mention :
- approche à −5 m/s, R = 25 m : `detected`, `doppler_hz = +29,0 ± 2`, `v = −5,0 ± 0,4`, `range = 25 ± 2 m`, `sign_source == "mt"` ;
- éloignement à +6 m/s, R = 20 m : `doppler_hz = −34,8 ± 2`, `range = 20 ± 2 m` ;
- profil `legal`, R = 25 m : `range = 25 ± 6 m` ;
- SNR ≈ 8 dB : `detected == False`, `range_m is None`, `doppler_hz == 0.0` ;
- SNR ≈ 14 dB mais un ton sous 10 dB : `detected`, `range_m is None` ;
- bruit seul, 2 000 trames : aucune détection ;
- cible à 1,4 m/s très forte (B/A = −30 dB) : `detected == False`, `reason == "slow_clutter"` ;
- profil `cw`, sans bruit de phase : signe correct par `"iq"` ; avec fort bruit de phase : `sign_source in {"iq","prev","default"}` et pas d'exception ;
- `range_offset_m = 3` décale la distance de 3 m.

**L6** — `tests/test_sources.py` vert. Tests : `FileSource` relit un fichier écrit par `radar sim` et rend `None` en fin de fichier ; `RtlSdrSource` avec `RADAR_RTL_SDR_BIN=tools/fake_rtl_sdr.py` et `FAKE_RTL_FAST=1` rend des blocs de la bonne taille et la bonne commande ; binaire absent ⇒ `RuntimeError` au message clair ; `SimSource(realtime=True)` met 1 s ± 0,2 à fournir 1 s de signal.

**L7** — `tests/test_pipeline.py` vert. Tests : source factice de 6 s ⇒ ~43 trames, `t` croissant au pas de 0,128 s ; les datagrammes reçus sur une socket locale passent tous `validate` ; `--record` crée `config.json`, `detections.jsonl`, `slow_000.npz` ; `radar replay` de ce `slow_000.npz` redonne les mêmes détections (mêmes `detected`, Doppler à ±0,1 Hz) ; Ctrl-C (SIGINT sur le sous-processus) termine en moins de 3 s avec code 0.

**L10** — `tests/test_e2e.py` vert, toute la chaîne `IQSimulator → Channelizer → DopplerProcessor → messages`, à 2,4 MS/s :
- `approach` avec `echo_dbc_override=-60` : ≥ 90 % des trames détectées (hors première seconde) ; erreur médiane de Doppler ≤ 2 Hz ; erreur médiane de distance ≤ 2 m ; signe correct sur ≥ 95 % des détections ;
- `weak` (−70 dBc) : ≥ 80 % détectées, erreur médiane de distance ≤ 4 m ;
- `recede` à −60 dBc : `doppler_hz < 0` sur ≥ 95 % des détections ;
- profil `legal` à −60 dBc : erreur médiane de distance ≤ 6 m ;
- `empty` 30 s : 0 détection ; `hover` : 0 détection ; `walker` : ≤ 2 % de trames détectées ;
- commande complète : `FAKE_RTL_FAST=1 RADAR_RTL_SDR_BIN=tools/fake_rtl_sdr.py RADAR_HACKRF_BIN=tools/fake_hackrf_transfer.py uv run radar run --tx --max-seconds 5 --port 5599` rend 0 et émet des messages valides ;
- `scripts/radar --help` fonctionne (sans uv) ;
- si `uv python find 3.11` réussit : `uv run --python 3.11 pytest -q` vert.
Si un critère échoue à cause d'un seuil trop serré et non d'un bug, L10 l'ajuste et le justifie dans `docs/DECISIONS.md`.

**L8** — `bash -n scripts/*.sh` sans erreur ; `scripts/pi_bundle.sh` exécuté : `bundle/MANIFEST.txt` existe et liste l'archive du pilote et au moins une roue `numpy-*-cp311-*aarch64.whl` et une `cp313` (si le réseau a manqué, le dire en clair dans le rapport du lot).

**L9** — `uv run radar gain-scan --source sim` recommande un gain et rend 0 ; `uv run radar check --source sim --seconds 3` affiche deux tons accrochés, un plancher entre −60 et −85 dBc, et rend 0 ; `uv run radar calibrate --source sim --scenario approach --true-range …` : test où un biais simulé de 4 m est retrouvé à ±1,5 m et écrit dans `radar_calib.json`.

**L11** — `docs/RUNBOOK.md` reprend le §9 avec les commandes réellement implémentées (vérifiées par exécution avec les faux binaires) ; `README.md` : installation, les 12 sous-commandes, le contrat, un exemple de sortie console.

### Bonus (seulement après L11, un lot chacun, par ordre d'intérêt)

- **B1 Confirmation M-sur-N** (`tracker.py` + option `--confirm 3/5` dans `pipeline.py`) : une détection n'est publiée que si 3 des 5 dernières trames ont un pic à ±15 Hz du même Doppler. Désactivé par défaut.
- **B2 Figures** (`plot.py`, extra `plot`) : `radar plot runs/…` produit un spectrogramme Doppler et la courbe distance/temps en PNG. Utile pour la présentation.
- **B3 Réjection 50/100 Hz** : option `--notch 50,100` qui ignore ±3 Hz autour de ces raies dans la recherche du pic.
- **B4 Trois tons** : moyenne des distances des paires, et test.
- **B5 Brouilleur LoRa simulé** dans `sim.py` (rafales de chirps de 125 kHz à +75 kHz du centre) et test de non-régression des détections.

---

## 9. Runbook de demain matin

Réseau : le PC est sur le Wi-Fi `Hackathon_54`. La Pi rejoint le même Wi-Fi, ou se branche en Ethernet direct sur le PC (profil NetworkManager `pi-link`, PC = `10.42.0.1`, voir INSTALL-radar.md). Dans la suite, `PC_IP` est l'adresse du PC vue de la Pi.

### Étape 0 — Autorisation (5 min)
Demander aux organisateurs l'accord pour émettre deux porteuses de quelques mW à 868,95 et 869,95 MHz. Refus ⇒ ajouter `--profile legal` à **toutes** les commandes (869,73 et 869,97 MHz, ≤ 5 mW rayonnés).

### Étape 1 — La Pi (15 min)
```bash
# sur le PC
cd ~/hackdrone/radar && scripts/deploy_pi.sh pi@radar-pi.local
ssh pi@radar-pi.local
# sur la Pi
cd ~/radar && bash scripts/pi_setup.sh          # doit finir par un bilan tout « OK »
hackrf_info                                     # doit afficher « Found HackRF »
rtl_test -t                                     # doit afficher « RTL-SDR Blog V4 Detected »
```
Heure : `timedatectl` doit indiquer « synchronized: yes ». Sans Internet sur la Pi, depuis le PC : `ssh pi@radar-pi.local "sudo date -s @$(date +%s.%N)"` (précision ~50 ms, suffisante ; à refaire toutes les heures).
**Si la Pi ne marche pas** : tout tourne à l'identique sur le PC (HackRF et RTL-SDR branchés dessus, `uv run radar …`, `--host 127.0.0.1`).

### Étape 2 — Puissance du HackRF (10 min, avec la chaîne passive)
Câble SMA direct HackRF → RSA306B (pas d'antenne ; niveau de référence du RSA à +20 dBm).
```bash
scripts/radar tx            # sur la Pi
```
Lire la puissance de chaque ton au RSA. Cible : **0 dBm par ton** (profil `legal` : total ≤ 5 mW rayonnés, soit ≤ +4 dBm par ton avec un dipôle). Ajuster `--tx-gain` (1 dB par pas) et noter la valeur. Vérifier qu'il n'y a pas de raies parasites tous les ~3 Hz autour des tons (raccord du fichier). S'il y en a : le signaler, continuer (l'enveloppe y est peu sensible).

### Étape 3 — Antennes
- Deux dipôles des kits RTL-SDR, brins réglés à **8,2 cm** chacun (quart d'onde à 869 MHz).
- Les monter **bout à bout sur le même axe vertical**, à ≥ 1 m l'un de l'autre (chaque dipôle est dans le creux de rayonnement de l'autre), ou côte à côte séparés par une plaque métallique.
- Polarisation verticale par défaut. Si l'écho du drone est faible, essayer les deux dipôles horizontaux, perpendiculaires à l'axe de visée.
- Brancher HackRF et RTL-SDR sur les ports USB 2 (noirs) de la Pi. Alimentation 5 V / 3 A.

### Étape 4 — Gain et isolation (15 min)
```bash
scripts/radar gain-scan                 # émetteur éteint : noter le bruit
scripts/radar tx &                      # émetteur allumé
scripts/radar gain-scan --save          # retient le plus fort gain sans écrêtage
scripts/radar check --seconds 30        # « isolomètre »
```
Pendant `check`, déplacer les antennes pour **faire baisser le niveau direct**, relancer `gain-scan --save`, recommencer. Objectif : plancher de détection ≤ −70 dBc.

### Étape 5 — Première cible (10 min)
```bash
scripts/radar run --tx --record --host PC_IP
```
Une personne marche vite vers le radar avec une plaque métallique, depuis 15 m (ajouter `--v-min 1` pour ce test). On doit voir des lignes `DET` avec un Doppler positif et une distance qui diminue. Sur le PC : `uv run radar listen` (fusion arrêtée) pour vérifier l'arrivée des messages.

### Étape 6 — Calibration de la distance (10 min)
```bash
scripts/radar calibrate --true-range 10     # une personne à 10 m agite la plaque d'avant en arrière
scripts/radar calibrate --true-range 20     # contrôle : le décalage trouvé doit être voisin (± 2 m)
```
Ne plus déplacer les antennes ensuite (sinon recalibrer).

### Étape 7 — Vol (créneau à réserver 15 min à l'avance)
```bash
scripts/radar run --tx --record --record-iq 60 --host PC_IP
```
Demander au télépilote des passes **dans l'axe** : approche de 50 m à 10 m à ~5 m/s, puis éloignement. Demander s'il accepte un brin de fil ou d'aluminium de 16,5 cm fixé sous le drone, dans la polarisation des antennes.

### Si ça rate

| Symptôme | Cause probable | Action |
|---|---|---|
| `No HackRF boards found` / `No supported devices found` | USB, alimentation, pilote DVB chargé | changer de port, `lsusb`, `sudo rmmod dvb_usb_rtl28xxu`, relancer `pi_setup.sh` |
| `check` : tons non accrochés | HackRF n'émet pas, mauvaises fréquences, gain trop faible | vérifier `radar tx`, monter `--rx-gain`, regarder le spectre au RSA |
| Écrêtage > 1 % | fuite directe trop forte | éloigner / réorienter les antennes, baisser `--rx-gain` ou `--tx-gain` |
| Plancher > −60 dBc | bruit d'amplitude, vibrations, alimentation | fixer câbles et antennes, passer sur batterie, éloigner les gens |
| Détections permanentes sans drone | piétons, végétation, 50 Hz | `--v-min 3`, dégager la zone, orienter vers le ciel, `--notch 50,100` si disponible |
| Rien de détecté en vol | écho trop faible | brin de 16,5 cm sous le drone, changer de polarisation, drone plus gros (Tundra), améliorer l'isolation |
| Distance fausse d'une valeur constante | fouillis fixe | refaire `calibrate` |
| Distance incohérente, Doppler correct | SNR insuffisant sur un ton | c'est normal sous 10 dB : la distance reste `null` ; rapprocher la cible |
| Signe du Doppler faux | `sign_source` = `default` | ne se fie qu'à `mt` ; prévenir la fusion que la vitesse est peu fiable sans distance |
| Pertes d'échantillons, Pi surchargée | USB ou processeur | fermer le reste, `--quiet`, en dernier recours tout passer sur le PC |
| Rien n'arrive sur le PC | adresse ou réseau | `ping PC_IP`, vérifier `--host`, `radar listen` sur le PC |

---

## 10. Points ouverts et défaut à appliquer

| Point | Défaut appliqué |
|---|---|
| Accord des organisateurs pour Δf = 1 MHz | profil `wide` par défaut ; `--profile legal` en repli |
| Nom d'hôte et utilisateur de la Pi | `pi@radar-pi.local` dans les documents ; tout est paramétrable |
| Système de la carte SD préflashée (inconnu) | `pi_setup.sh` gère Debian 12 et 13 ; image Raspberry Pi OS Lite 64 bits téléchargée en secours |
| Signe du Doppler inconnu (un ton, ou distance indisponible) | approche supposée (`sign_source="default"`) ; à signaler à la chaîne fusion |
| Drone à l'arrêt ou de travers | `detected:false` : c'est la chaîne passive qui couvre ce cas |
| Polarisation | verticale ; horizontale à essayer en vol |
| Antenne pour le HackRF | un second dipôle de kit RTL-SDR |
| Puissance d'émission | amplificateur coupé, `-x 30`, à mesurer au RSA |
| 433 MHz | non retenu (écho ~10 dB plus faible, Doppler moitié) ; possible via `--tones` |

## 11. Risques

1. **Isolation insuffisante** ⇒ portée de ~10 m seulement. Parade : antennes bout à bout, plaque métal, brin résonant sur le drone. C'est le risque principal.
2. **Piétons et objets mobiles** : un piéton renvoie ~50 fois plus qu'un drone. Parade : seuil à 2 m/s, règle anti-fouillis lent, zone dégagée.
3. **Bande occupée** (LoRa, Meshtastic à 869,525 MHz) : peut saturer le récepteur ou créer du bruit. Parade : filtrage étroit, `gain-scan`.
4. **Émission non autorisée** : parade : profil `legal`, puissance mesurée, accord demandé avant d'émettre.
5. **Écho du drone plus faible que prévu** (Mini 3) : parade : brin résonant, drone plus gros.
6. **Dérive thermique** du RTL-SDR V4 et du HackRF : parade : suivi de fréquence par ton, 5 min de chauffe.
7. **Aucune mesure réelle avant demain** : tous les chiffres de portée sont des calculs.
