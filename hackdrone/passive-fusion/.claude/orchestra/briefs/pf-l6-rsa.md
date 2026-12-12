Tu es le worker `pf-l6-rsa`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l6-rsa`, partie de `main` (le socle L0 y est déjà fusionné). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.

## Ton lot : L6 — Backend RSA306B + `pf-rsa-check` (niveau P2)
Spec : §7.8 et §7.8.1 en entier (appels réels du wrapper `rsa_api`, séquence exacte), §7.5, §10.2 (runbook : messages d'erreur à donner), critères **L6** au §9.3.
Fichiers exclusifs : `src/pf/spectrum/rsa.py`, `src/pf/cli/rsa_check.py`, `tests/test_rsa_source.py`.

Contexte : la bibliothèque Tektronix 1.0.0014 **est installée** dans `/home/nathan/hackdrone/vendor/tekrsa/` (`libRSA_API.so`, `libcyusb_shared.so`, `cyusb.conf` ; le superviseur a vérifié que `rsa_api.RSA(so_dir=...)` la charge) mais **aucun RSA306B n'est branché**. Tout se teste sur `FakeRsaDevice`. Ne lance jamais `TekRsaDevice().connect()` pour de vrai. N'installe pas l'extra `rsa` (`tekrsa-api-wrap`) dans le venv par défaut : l'import de `rsa_api` est paresseux, dans `connect()`.

Points d'attention :
- `RsaError(RuntimeError)`. `RsaDevice` Protocol, `FakeRsaDevice` déterministe (émetteurs `(f_center, bw, p_dbm total)` répartis sur la trace en tenant compte de l'espacement des points, bruit, `fail_after`, possibilité de forcer `overrange` sur un segment pour les tests), `TekRsaDevice` (vérifie les deux `.so` d'abord : message qui nomme le fichier manquant, le dossier, et renvoie vers `INSTALL-passive-fusion.md` / `docs/RUNBOOK.md` ; boucle `WaitForTraceReady(50)` avec délai global 2 s ; `lib_dir` défaut `$PF_RSA_LIB_DIR` sinon `/home/nathan/hackdrone/vendor/tekrsa`).
- `RsaSource` : plan de segments contigus de `span_hz` par bande (défaut : 2420, 2460, 5745, 5785, 5825, 5865 MHz), réduction des 801 points à `bin_hz` par **moyenne linéaire** par paquets, concaténation croissante, ne garder que les cases dans les bandes, `calibrated=True`, `rbw_hz` = RBW réelle, `overrange` = OU. Retry une fois par segment, puis `RsaError`. La puissance intégrée d'un émetteur doit se conserver (critère : ±1 dB pour −60 dBm sur 10 MHz) : attention au facteur `bin_hz / rbw_hz` et au pas de 50 kHz des points de trace (le détecteur calcule `10·log10(Σ lin × bin_hz/rbw_hz)` ; fais en sorte que ce calcul donne la bonne puissance sur tes trames et teste-le directement dans ton test, sans dépendre du lot détecteur).
- `pf-rsa-check` : `main(argv=None) -> int`, options `--fake`, `--lib-dir`, `--sweeps 20`, `--ref-level -30`. Affiche infos appareil, balayages/s, plancher de bruit médian par bande, saturation, 5 cases les plus fortes. Code 0 si OK, 2 sinon avec la cause probable (lib manquante, pas d'appareil, erreur wrapper) et le renvoi au runbook. Pas de trace Python brute pour les erreurs prévues.
- Test « la bibliothèque se charge » : `skipif` si `/home/nathan/hackdrone/vendor/tekrsa/libRSA_API.so` absent **ou** si `rsa_api` n'est pas importable (extra `rsa` non synchronisé) — seul skip autorisé. La bibliothèque étant présente cette nuit, ce test **doit passer** chez toi : fais `uv sync --extra rsa` dans ton worktree pour l'exécuter (chargement seul via `rsa_api.RSA(so_dir=...)`, jamais `DEVICE_SearchAndConnect`). Indique dans ton TESTS s'il a tourné ou été sauté.

## Terminé quand
- `uv run pytest tests/test_rsa_source.py` passe, couvrant toute la liste **L6** du §9.3, dont `pf.cli.rsa_check.main(["--fake"]) == 0`.
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité.
