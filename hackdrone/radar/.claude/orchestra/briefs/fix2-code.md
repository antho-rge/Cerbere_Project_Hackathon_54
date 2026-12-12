You are worker `fix2-code`, started by an orchestrator Claude session, as one piece of a larger task.
You run in your own git worktree on branch `worktree-fix2-code`, based on `main`. Another worker edits README.md/docs/RUNBOOK.md in parallel: do not touch those two files.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
La chaîne radar est complète sur `main` et sera branchée sur le vrai matériel demain matin. Une revue adversariale finale a donné des constats : `/home/nathan/hackdrone/radar/.claude/orchestra/review-final.md`. **Vérifie chaque constat toi-même** avant de corriger (si l'un est faux, dis-le). Chaque correction : un test (ou pour un script shell, `bash -n` + `shellcheck` + un test qui vérifie le comportement si faisable sans sudo), un commit.

## Your piece : constats **F2 à F11** (code)
Fichiers autorisés : `src/radar/{config,pipeline,sources,diag,channelizer,plot,sim,tracker}.py`, leurs tests, `docs/DECISIONS.md` (lignes en fin). Pas README/RUNBOOK.
- **F2 (haute)** : déplace le 3e ton du profil `wide3` de 869,850 à **869,800 MHz** (vérifie : RX +350 kHz, TX +125 kHz, `txgen` m raisonnable, aucun espacement entre tons multiple de 100 kHz). Ajoute à `RadarConfig.validate()` un **refus** (ValueError claire) de tout couple de tons dont l'espacement est un multiple de `stage1_rate` (100 kHz) à moins de ~25 kHz près, sauf si c'est un multiple de 1 MHz ou plus… — attention : `wide` a Δf = 1 MHz = 10×100 kHz et marche grâce au CIC (−98 dB au 10e repli). Mesure toi-même la réjection CIC-3 en fonction du rang de repli et fixe une règle simple et justifiée (ex. refuser les replis de rang 1 et 2) ; documente. Ajoute un test e2e `wide3` avec écart d'horloge (ppm) et CFO −20 kHz (le simulateur a-t-il un paramètre d'écart d'horloge d'échantillonnage ? sinon ajoute-le de façon additive : décalage relatif des tons de `ppm·o_k`) : détection conservée, 0 fausse détection sur `empty`.
- **F3** : `radar run` refuse avant d'émettre une config invalide (`--notch` couvrant la bande, tampon TX impossible) : validation en amont (code 2, message), et `except (RuntimeError, OSError, ValueError)` autour de `tx.start()`.
- **F4** : `RtlSdrSource.close()` : `proc.wait(timeout=5)` après kill, puis abandon avec avertissement (ne jamais bloquer).
- **F5** : seuil du gain manuel minimal : toute valeur dont `int(g*10) == 0` ⇒ `-g 0.1` (corrige `RTL_MIN_MANUAL_GAIN`), test sur 0.05 et 0.09.
- **F6** : `_stronger_elsewhere` compare des niveaux corrigés de la chute du CIC (ou applique la correction au spectre), test du scénario de la revue (ton à +38 kHz, parasite +4 dB à 0 Hz ⇒ pas de décrochage ; parasite +15 dB ⇒ ré-acquisition).
- **F7** : `radar plot x.cu8` utilise la même config que `radar replay` (`x.cu8.json`) : réutilise la fonction de `pipeline.py`.
- **F8** : `radar sim --config` absent ⇒ message, code 2.
- **F9.1** : `FloorEstimator` et le spectrogramme utilisent les bins de bruit du `DopplerProcessor` (notch exclus). F9.2 est une limite documentée : rien à faire.
- **F10** : `sign_source="none"` pour une trame non confirmée.
- **F11** : tests manquants : `replay_slow(..., confirm=...)` sur de vraies détections avec discontinuité ; `read_timeout_s` (gel en cours de flux) ; `wide3` avec ppm (cf. F2) ; `radar plot legal.cu8` (skip si pas de matplotlib) ; durcir `#25.1` (marge du test t0).

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis STATUS / SUMMARY / FILES / TESTS (liste des constats corrigés / rejetés).
