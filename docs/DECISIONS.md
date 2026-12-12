# Décisions

Une ligne par décision non tranchée par `docs/SPEC.md` (format : `- [Lx] décision — raison`).

- [L0] `cli.py` ne capture que `ModuleNotFoundError` du module visé (ou de ses parents) et `AttributeError` sur la fonction ; toute autre erreur d'import remonte — ne pas masquer les vrais bugs.
- [L0] Ajout de `effective_max_range_m` (= `max_range_m` ou `R_u/2`), `to_dict()` / `from_dict()` à `RadarConfig` — utiles à l'enregistreur et aux métadonnées.
- [L0] Tolérance « multiple de 1 kHz » : `|o/1000 − round(o/1000)| < 1e-6` — les différences de fréquences en flottant ne sont pas exactes.
- [L0] `--tones` accepte une liste séparée par des virgules en Hz (`868.95e6,869.95e6`) ; le champ `profile` garde le nom du profil de base — le plus simple.
- [L0] `radar_calib.json` invalide (JSON illisible) : avertissement sur stderr et ignoré — ne pas empêcher le radar de démarrer.
- [L0] Clés inconnues dans `--config` : `ValueError` — détecter les fautes de frappe.
- [L3] Phase des tons calculée en entiers (`(n·o_k) mod fs`) et `build_command(..., allow_amp=False)` en argument mot-clé ; `radar tx --duration` (défaut : jusqu'à Ctrl-C) et `--file` ajoutés pour les tests et les essais courts ; faux binaire : `FAKE_HACKRF_FAIL=noboard` simule « No HackRF boards found » — le plus simple à tester sans matériel.
