Reprise après la limite d'usage (il est ~07:00 ; échéance dure : tout commité avant **07:55**). Ton commit #2 est fusionné sur `main` : commence par `git rebase main` dans ton worktree.

Reste, **dans cet ordre de priorité** (commite après chaque constat ; arrête-toi proprement à 07:55 même si tout n'est pas fait) :
1. **#4 point 2** — `rsa_api` absent / `.so` manquants / exception quelconque de `rsa_api.RSA(...)` → erreur fatale non retentée, message clair (sinon 10 s perdues en tentatives inutiles demain matin).
2. **#5** — cadence trop lente : message explicite sur stderr (cadence mesurée, conseil `--window 2` / `--bands`) si ≥ 3 trames et aucune évaluation depuis > max(2 s, 2 × window_s) ; `baseline_progress` < 100 % tant qu'aucune évaluation d'apprentissage n'a eu lieu.
3. **#7** — `_set_lock` / `_measure` respectent `ignore_hz` ; élargissement du cœur borné.
4. **#10** — `decimate_max` ignore les NaN ; pas de référence sauvegardée avec NaN.
5. **#13** — drone unique qui s'éteint absent de « Autres émetteurs ».
6. **#14 point 1** — recul d'horloge : réancrer `_next_eval` / `next_msg_t`.
7. **#6** — seulement s'il reste du temps (le plus risqué).
Contrainte : 0 fausse alerte (tests existants), précision inchangée ; tes nouveaux tests dans `tests/test_detect_robustness.py`.
Termine par les lignes STATUS / SUMMARY / FILES / TESTS.
