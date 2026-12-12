Tu es le worker `pf-h1-radar-compat`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-h1-radar-compat`, partie de `main` (toute la spec, les bonus et les correctifs de revue y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot H1 — compatibilité avec la vraie chaîne radar (durcissement)
L'autre chaîne (radar HackRF + RTL-SDR) vit dans `/home/nathan/hackdrone/radar` : **lecture seule absolue** (n'y écris rien, n'y lance pas `uv sync` ; utilise uniquement `uv run --no-sync ...` depuis ce dossier). Sa commande `radar fake` émet des messages radar simulés conformes au contrat ; `--stdout --no-realtime` les écrit sur la sortie standard sans attendre (vérifie avec `--help` ; si `--stdout` envoie aussi en UDP, donne `--port` sur un port libre que personne n'écoute, par ex. 5169). Ne lance **jamais** `radar tx`, `radar txgen`, `radar run --tx` ni rien qui émet de la RF.

Fichiers exclusifs : `tests/fixtures/radar_fake_*.jsonl` (nouveaux), `tests/test_radar_compat.py` (nouveau), une ligne en fin de `NOTES.md`.

À faire :
1. Capture, pour les scénarios `approach`, `recede`, `flyby`, `hover`, `empty` de `radar fake` (graine fixe), un échantillon de lignes (quelques centaines max par scénario, fichiers < 100 ko chacun) dans `tests/fixtures/radar_fake_<scenario>.jsonl`, avec en tête de fichier… non : le JSONL doit rester pur ; note la commande exacte de capture et la version (commit `git -C /home/nathan/hackdrone/radar log -1 --format=%h`) dans la docstring du test.
2. `tests/test_radar_compat.py` : toutes les lignes se décodent avec `pf.contract.decode` (0 erreur) ; ré-encodage strict valide ; alimenter `FusionEngine` avec ces messages (temps = `t` des messages ou cadence reconstruite) et vérifier : `empty` → jamais détecté ; `approach`/`flyby` → verdict `radar_only` atteint, distance cohérente avec les `range_m` reçus, signe de vitesse cohérent (négatif en approche, positif en éloignement) avec `radar_v_sign = 1` ; `hover` → comportement documenté (le radar Doppler ne voit pas une cible immobile). Combiner aussi `flyby` radar + messages `rsa` de `pf.sim_msgs.generate` (`only="rsa"`, scénario proche) pour montrer `confirmed`.
3. Si tu trouves une incompatibilité réelle (champ, unité, signe, cadence), **ne modifie pas `src/`** : décris-la précisément dans `NOTES.md` et dans ton résumé (l'orchestrateur tranchera).

## Terminé quand
- `uv run pytest tests/test_radar_compat.py` (< 3 s), `uv run pytest` et `uv run ruff check src tests` verts. Tout est commité.
