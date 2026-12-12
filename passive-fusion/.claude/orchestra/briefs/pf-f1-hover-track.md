Tu es le worker `pf-f1-hover-track`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-f1-hover-track`, partie de `main` (toute la spec, les bonus, les correctifs de revue et le test de compatibilité radar H1 y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot F1 — la piste s'écrase quand le drone s'immobilise près du radar
Constat (lot H1, `tests/test_radar_compat.py::test_flyby_hover_track_stays_near_target`, marqué `xfail(strict=True)`) : dans le scénario `flyby` de la vraie chaîne radar, le drone reste 3 s immobile à 6 m. Le radar Doppler ne voit pas une cible immobile (`detected:false`, |v| < v_min ≈ 2 m/s). Pendant ce trou, la piste extrapole la dernière vitesse radar (−5 m/s) et descend jusqu'à 0,5 m en `tracking` ; les mesures `rsa` ne la corrigent pas. Le tableau de bord affiche alors « 0,5 m ». C'est un cas probable en démo (drone qui s'arrête devant le stand).

Fichiers exclusifs : `src/pf/fusion/*.py`, `tests/test_tracker.py`, `tests/test_kalman.py`, `tests/test_e2e_engine.py`, `tests/test_radar_compat.py` (retirer le `xfail` une fois corrigé), une ligne en fin de `NOTES.md`.

À faire :
1. Comprends d'abord pourquoi les mesures passives ne corrigent pas la piste (porte qui les rejette ? σ passif ×2 trop large ? vitesse trop sûre d'elle ?). Donne la cause dans ton résumé.
2. Corrige de façon principielle, sans violer la règle 3 du §7.12 (un message `detected:false` ne porte **pas** une vitesse nulle). Pistes : (a) information négative : si le radar est vivant (messages reçus < 1 s), que la piste est dans sa portée (r < ~25 m, `radar_max_range` à mettre dans `FusionConfig`) et que le radar ne détecte plus depuis > ~0,5 s, alors la cible va probablement moins vite que v_min → pseudo-mesure de vitesse 0 avec σ ≈ v_min (`radar_min_speed_mps = 2.0` dans `FusionConfig`) ; (b) amortir la vitesse (modèle Singer / vitesse qui revient vers 0) quand aucune mesure de vitesse n'arrive depuis > 1 s, avec incertitude qui grossit. Choisis, justifie, garde la règle 3 vraie au sens littéral (aucune vitesse lue dans le message).
3. La distance ne doit jamais rester collée à 0,5 m sans mesure qui le justifie.

## Terminé quand
- `test_flyby_hover_track_stays_near_target` passe sans `xfail` ; `tests/test_e2e_engine.py` vert sur les 5 graines sans relâcher de seuil (donne les métriques a–f de `demo`, pire graine, avant/après) ; `uv run pytest` et `uv run ruff check src tests` verts. Tout est commité.
