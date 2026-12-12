Tu es le worker `pf-b3-band-lock`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-b3-band-lock`, partie de `main` (toute la spec, les bonus B1 B2 B4 B5 et tous les correctifs de revue R1–R4 y sont fusionnés). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.


## Ton lot B3 — verrouillage de bande (bonus)
Spec : §9.4 (B3) : « une fois la cible confirmée, intégrer `p_dbm` sur une bande figée, et ne balayer que les segments RSA qui la contiennent (un balayage complet sur cinq) pour mesurer plus vite ». Lis aussi §7.6 (détecteur), §7.8 (RSA), §8.3 (« Cadence de balayage réelle du RSA (6 segments) » : c'est le risque que B3 réduit) et la fin de `NOTES.md` (écarts R1/R2 récents dans le détecteur et `rsa.py`).
Fichiers exclusifs : `src/pf/detect/detector.py`, `src/pf/spectrum/rsa.py`, `src/pf/cli/detect.py`, `tests/test_detector.py`, `tests/test_rsa_source.py`, `tests/test_cli_detect.py`, nouveau `tests/test_band_lock.py` si utile.

Conception attendue (adapte si besoin, note les choix dans `NOTES.md`) :
- « Confirmée » côté détecteur = `detected=True` après hystérésis depuis au moins N évaluations (par ex. 4). Le détecteur expose la bande verrouillée (`locked_band_hz: tuple[float,float] | None`, élargie d'une marge, par ex. ±2 MHz) ; pendant le verrouillage, `p_dbm` est intégré sur cette bande figée (plus stable que le regroupement), et le verrou saute dès que la détection est relâchée, ou si l'excès dans la bande figée disparaît.
- `RsaSource` : méthode `set_focus(band_hz | None)` ; avec un focus, `frames()` ne balaie que les segments qui recouvrent la bande, et fait un balayage complet une fois sur cinq. Une trame partielle doit rester exploitable par le détecteur **sans** déclencher l'avertissement d'interpolation ni fausser les statistiques des cases non mesurées (par ex. trames partielles marquées, cases absentes = NaN : le détecteur sait maintenant ignorer les NaN depuis R1 ; vérifie que la fenêtre glissante et les médianes restent correctes avec des cases absentes dans une partie des trames). `SpectrumFrame` ne change pas de signature (§7.5) : si tu as besoin d'un indicateur, NaN dans `power_dbm` suffit.
- `pf-detect` : branche le verrou (`detector.locked_band_hz` → `source.set_focus(...)` si la source a cette méthode) ; option `--no-band-lock` pour le désactiver. Le spectre envoyé au tableau de bord doit rester complet (garder la dernière valeur connue des cases non rebalayées pour l'affichage).
- Tests : avec `FakeRsaDevice`, une fois verrouillé, le nombre de segments acquis par seconde baisse (≈ 1–2 segments au lieu de 6, sauf 1 balayage sur 5) ; la détection et `p_dbm` restent justes (±1,5 dB) ; le verrou se relâche quand l'émetteur s'éteint ; aucune fausse alerte ajoutée sur 3 graines de bruit + Wi-Fi ; `pf-detect --source sim` n'est pas affecté (la source sim n'a pas `set_focus`).

## Terminé quand
- `uv run pytest` et `uv run ruff check src tests` verts, suite complète < 60 s (elle est à ~40 s : garde tes tests rapides, < 5 s au total). Tout est commité.
