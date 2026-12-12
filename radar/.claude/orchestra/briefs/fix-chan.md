You are worker `fix-chan`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-fix-chan`, based on `main`. Other workers are fixing other files in parallel: stay inside this worktree and inside YOUR file list.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
La chaîne radar de `docs/SPEC.md` est entièrement implémentée sur `main` (lis README.md et docs/DECISIONS.md). Une revue adversariale a trouvé des défauts : `/home/nathan/hackdrone/radar/.claude/orchestra/review-mvp.md` (lis les constats cités ci-dessous ; l'orchestrateur a vérifié #1 dans le source de rtl_sdr.c). **Vérifie chaque constat toi-même** avant de corriger (la revue peut se tromper ; si un constat est faux, dis-le dans ton rapport). Pour chaque correction : un test qui échouait avant et passe après, et un commit.

## Your piece : robustesse du channelizer (cœur DSP) et du simulateur
Fichiers : `src/radar/channelizer.py`, `src/radar/sim.py`, `tests/test_channelizer.py`, `tests/test_sim.py`.
Constats : **#4** (résidu continu du RTL-SDR qui se replie dans la bande en profil `legal` quand l'écart de fréquence ≈ ±20 kHz : retire la composante continue avant l'étage 1 — p. ex. moyenne glissante/IIR très lente par voie, ou soustraction de la moyenne par bloc ; vérifie que les tons, eux, ne sont pas affectés), **#5** (dérive de fréquence forte, 50–200 Hz/s, chauffe à froid : erreur de suivi en dents de scie à 10 Hz ⇒ modulation d'amplitude parasite à 10/20/30 Hz dans |z_k| ⇒ fausses détections ou aveuglement par `slow_clutter`. Correction attendue : boucle du 2e ordre (suivi de la pente de dérive) **et** NCO dont la fréquence varie continûment (rampe linéaire dans le bloc) plutôt que par paliers ; vise un résidu de modulation < −80 dBc à 200 Hz/s ; garde l'invariance au découpage), **#12** (accrochage sur un parasite faible avant l'allumage de l'émetteur : contrôle périodique, p. ex. une acquisition FFT par seconde ; si un pic ≥ 10 dB plus fort que le ton suivi apparaît ailleurs dans ±40 kHz, ré-acquérir), **#18**, **#20**, **#8** (test de vitesse du simulateur instable sous charge : garde le marqueur `slow`, mesure le temps CPU du processus (`time.process_time`) plutôt que l'horloge murale, et accélère le simulateur si c'est simple — complex64, moins d'allers-retours float64).
Ajoute au simulateur (additif, défauts inchangés) : `SimParams.dc_offset_lsb` (résidu continu complexe) et éventuellement un parasite CW optionnel, pour tester #4 et #12 de bout en bout. Teste aussi la chaîne channelizer→doppler (via `radar.doppler`) sur `empty` avec dérive 200 Hz/s : 0 détection ; et `weak` avec dérive 200 Hz/s : détection conservée.
Effort : c'est le lot le plus délicat ; prends le temps de mesurer avant/après et mets les chiffres dans `docs/DECISIONS.md`.

## Constraints
- Ne modifie QUE les fichiers listés (et leurs tests, + lignes en fin de `docs/DECISIONS.md`). Si une correction exige un autre fichier, décris-la dans ton SUMMARY au lieu de la faire.
- Les tests de performance sont sensibles à la charge (la machine est très chargée cette nuit) : ne crée pas de nouveau test de débit strict.

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par STATUS / SUMMARY / FILES / TESTS (avec la liste des constats corrigés / rejetés).
