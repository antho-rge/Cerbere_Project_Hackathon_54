# Décisions

Une ligne par décision non tranchée par `docs/SPEC.md` (format : `- [Lx] décision — raison`).

- [L0] `cli.py` ne capture que `ModuleNotFoundError` du module visé (ou de ses parents) et `AttributeError` sur la fonction ; toute autre erreur d'import remonte — ne pas masquer les vrais bugs.
- [L0] Ajout de `effective_max_range_m` (= `max_range_m` ou `R_u/2`), `to_dict()` / `from_dict()` à `RadarConfig` — utiles à l'enregistreur et aux métadonnées.
- [L0] Tolérance « multiple de 1 kHz » : `|o/1000 − round(o/1000)| < 1e-6` — les différences de fréquences en flottant ne sont pas exactes.
- [L0] `--tones` accepte une liste séparée par des virgules en Hz (`868.95e6,869.95e6`) ; le champ `profile` garde le nom du profil de base — le plus simple.
- [L0] `radar_calib.json` invalide (JSON illisible) : avertissement sur stderr et ignoré — ne pas empêcher le radar de démarrer.
- [L0] Clés inconnues dans `--config` : `ValueError` — détecter les fautes de frappe.
- [L3] Phase des tons calculée en entiers (`(n·o_k) mod fs`) et `build_command(..., allow_amp=False)` en argument mot-clé ; `radar tx --duration` (défaut : jusqu'à Ctrl-C) et `--file` ajoutés pour les tests et les essais courts ; faux binaire : `FAKE_HACKRF_FAIL=noboard` simule « No HackRF boards found » — le plus simple à tester sans matériel.
- [L1] `detection_to_message` : si `range_m` ou `range_sigma_m` manque ou n'est pas fini, les deux passent à `null` ; autre valeur non finie → `0.0` ; `+ 0.0` après arrondi (jamais `-0.0`) — le contrat interdit NaN et le couple null est indissociable.
- [L1] `validate` exige aussi `range_sigma_m ≥ 0` et, si `detected` est faux, `doppler_hz == v_radial_mps == 0` ; il ne vérifie pas le nombre de décimales — strict sur la forme, tolérant sur la précision.
- [L1] `UdpSender` : une erreur réseau est comptée (`errors`) et journalisée sur stderr au plus une fois par minute ; `send` après `close` est ignoré — le radar ne doit jamais s'arrêter pour une erreur réseau.
- [L1] `radar fake` : une cible avec |v| < v_min (vol stationnaire) ou absente donne un SNR de bruit (4 dB ± 1) et non le SNR du modèle ; distance seulement si détecté et les deux SNR par ton (SNR ± 1,5 dB) ≥ 10 dB ; profil `cw` ⇒ jamais de distance — le pic Doppler d'une cible immobile n'existe pas.
- [L1] `radar fake` : durée par défaut = durée du scénario (flyby 18,6 s, approach/recede 7,8 s, hover/empty 10 s) ; au-delà, la cinématique reste figée sur l'état final ; `--loop` sans `--duration` tourne jusqu'à Ctrl-C ; hover à 20 m — le plus simple.
- [L1] `radar listen` : délai `--timeout` écoulé ⇒ code 0 s'il n'y a aucun message radar invalide (même si `--count` n'est pas atteint) ; avec `--validate`, un datagramme non JSON compte comme invalide, un message non radar (`rsa`) est affiché sans contrôle ; option `--bind` (défaut 0.0.0.0) — le timeout sert de garde, pas de critère d'échec.
- [L8] `pi_bundle.sh` utilise `uv run --no-project --with pip` (ne touche pas au venv du projet), garde les fichiers déjà valides (`FORCE=1` pour retélécharger) et accepte `RADAR_BUNDLE_DIR` — idempotence et test hors réseau.
- [L8] `pi_setup.sh` : `grep -a` si `strings` (binutils) manque sur Pi OS Lite ; numpy via `pip install --user` puis, sans pip, décompression de la roue dans le site-packages utilisateur ; `scripts/radar` accepte `RADAR_PYTHON` — secours hors ligne sans sudo inutile.
- [L2] Plancher par défaut de `radar budget` et des tests de portée : −70 dBc — la formule donne 9,5/20,0/35,6 m (≈ tableau §3.2) ; à −73 dBc on obtiendrait 23,8 m pour −40 dB, hors des ±15 %.
- [L2] `Target` : R(t) = r0 + v·τ + a·τ²/2 avec τ = t − t_start (et non t) ; `truth(t)` ne rend que les cibles actives — `flyby` s'écrit ainsi en trois segments successifs (45 m → 6 m, stationnaire 3 s, retour), chacun partant de son r0.
- [L2] Simulateur par blocs internes fixes de 10 échantillons lents (24 000 éch.), graine RNG `[seed, indice_bloc]`, facteur lent (écho) calculé sur la grille 1 kHz et interpolé linéairement ; trajet direct exact — sortie indépendante du découpage des `read`, ~4× temps réel.
- [L2] Niveau et phase de l'écho calculés à la fréquence de chaque ton f_k ; sans quantification, sortie écrêtée à ±1 par voie ; durées des scénarios : approach 7 s, recede 6,4 s, flyby 18,6 s, hover/empty 10 s, walker/weak 5 s.
- [L5] Générateur de test = modèle du simulateur (§6.7 : direct `−2π f_k L/c`, écho `−2π f_k·2R/c`, donc écho/direct = `−2π f_k(2R−L)/c`) — la combinaison du brief (`ψ_k = −2π f_k(2R−L)/c` ET `arg A_k = −2π f_k L/c`) compterait L deux fois et décalerait la distance de L.
- [L5] Priorité des motifs : `unlocked` > `clipping` > `slow_clutter` > `below_threshold` ; `snr_db` = pic dans la bande de recherche dans tous les cas — le plus simple, et `snr_db` reste fourni comme exigé.
- [L5] `prev` ne mémorise que les signes réellement mesurés (`mt` ou `iq`), et n'est utilisé que si cette mesure a moins de 1 s (et `t` non antérieur) — évite qu'un signe `default`/`prev` se perpétue indéfiniment.
- [L5] Tests de distance : σ_R par trame à 25 dB ≈ 1,35 m (`wide`) et ≈ 5,6 m (`legal`, cf. §3.3), donc ±2 m / ±6 m ne valent qu'à ~1–1,5 σ sur une trame ; les tests vérifient une trame à graine fixe plus la médiane de 9–15 trames indépendantes.
- [L5] Trame de forme ≠ `(K, frame_len)` ⇒ `ValueError` ; NaN/inf dans `z` remplacés par 0 — la `Detection` rendue reste finie.
