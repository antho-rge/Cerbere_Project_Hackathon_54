Reprise après la limite d'usage (il est ~07:00 ; échéance dure : tout commité avant **07:55**). Tes commits #3 et #14.2 sont fusionnés sur `main` : commence par `git rebase main` dans ton worktree.

Reste **#1 (F1)**, priorité haute pour la démo de ce matin, exactement comme tu l'as décrit :
- n'activer la contrainte que si le radar a accroché cette piste il y a ≤ 10 s ;
- la relâcher dès que `r + 2σr > radar_max_range_m` ou que la distance passive la contredit nettement, en rendant à la piste une incertitude réaliste ;
- remettre `_blind` / `_last_blind_t` à zéro dans `_new_track()` ;
- ajouter `--radar-max-range M` (0 = F1 désactivé) et `--radar-min-speed V` à `pf-fusion` (test dans `tests/test_fusion_options.py`) ;
- tests : radar qui perd la cible à 15 m en éloignement à 5 m/s (simulateur avec `radar_max_range_m` réglable) et radar muet qui n'a jamais détecté.
Contrainte : `tests/test_e2e_engine.py` et `tests/test_radar_compat.py` verts sans seuil relâché ; donne les métriques a–f de `demo` avant/après. Si tu manques de temps, commite ce qui est sûr (au minimum l'option `--radar-max-range 0` qui désactive F1 et la remise à zéro dans `_new_track()`) plutôt que rien.
Termine par les lignes STATUS / SUMMARY / FILES / TESTS.
