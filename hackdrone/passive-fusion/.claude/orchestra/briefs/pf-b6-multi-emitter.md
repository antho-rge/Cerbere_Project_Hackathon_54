Tu es le worker `pf-b6-multi-emitter`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-b6-multi-emitter`, partie de `main` (toute la spec, les bonus B1–B5 et les correctifs de revue y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot B6 — suivi de plusieurs émetteurs dans le détecteur (bonus)
Spec : §9.4 (B6) : « liste dans le canal annexe, la plus forte dans le contrat ». Contexte : au stand de vol, plusieurs drones volent en même temps (§11.1). Lis §7.6, §5.3, et la fin de `NOTES.md` (écarts R1 et B3 récents : NaN, plancher anti-Wi-Fi, verrouillage de bande `locked_band_hz`).
Fichiers exclusifs : `src/pf/detect/detector.py`, `src/pf/cli/detect.py`, `tests/test_detector.py`, `tests/test_cli_detect.py`, nouveau `tests/test_multi_emitter.py`, et l'affichage de la liste dans `src/pf/ui/static/app.js` (+ `style.css`) — seulement l'ajout d'une petite liste « Autres émetteurs » sous le spectre, sans toucher au reste de la page.

Conception :
- `Detection` garde sa signature (§7.6) ; ajoute un attribut séparé au détecteur, par ex. `last_emitters: tuple[Emitter, ...]` (dataclass figée : `f_center_hz`, `bw_hz`, `p_dbm`, `kind`, `excess_db`, `age_s` ou nb d'évaluations vu), avec une hystérésis par émetteur (association d'une évaluation à l'autre par recouvrement de bande / proximité du centre).
- Le contrat (`RsaMsg`) continue de porter **un seul** émetteur : le plus fort, comme aujourd'hui (pas de changement de comportement mono-émetteur ; le verrouillage B3 reste sur l'émetteur principal).
- Canal annexe `rsa_spectrum` : ajouter une clé `emitters` (liste d'objets, au plus 8, valeurs arrondies, `null` pour non-fini) — compatible : la fusion ignore les clés inconnues, la page l'affiche si présente.
- Tests : deux émetteurs (5,745 et 5,820 GHz, puissances différentes) → deux émetteurs listés, le plus fort dans le contrat ; l'un s'éteint → il disparaît de la liste après `release` ; aucune régression des tests de détection existants ni des fausses alertes (3 graines).

## Terminé quand
- `uv run pytest` et `uv run ruff check src tests` verts, suite < 60 s (tes tests < 3 s). Vérification manuelle optionnelle sur 5178/5179/8178 uniquement. Tout est commité.
