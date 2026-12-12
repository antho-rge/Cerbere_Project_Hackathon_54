You are worker `l8-scripts`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-l8-scripts`, based on `main`. Other workers are changing other parts of this repo in parallel: stay inside this worktree.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md` (règles de la nuit) et `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_interfaces.md` (signatures inter-lots).**

## Overall goal
Implémenter la chaîne radar de `docs/SPEC.md` (radar CW 2 tons HackRF TX + RTL-SDR RX sur Pi, traitement numpy, sortie UDP JSON vers la fusion). Le socle L0 (`config.py`, `types.py`, `iqformat.py`, `cli.py`) est déjà sur `main` : utilise-le, ne le réécris pas.

## Your piece : lot L8 « Scripts Pi » (spec §6.12, §8 L8, §9 étape 1)
Fichiers : `scripts/radar`, `scripts/pi_bundle.sh`, `scripts/pi_setup.sh`, `scripts/deploy_pi.sh` (tous exécutables, `set -u`, bash), `tests/test_scripts.py`.
- Exactement §6.12. `scripts/radar` doit marcher depuis n'importe quel cwd (résoudre son propre chemin, suivre les liens). `deploy_pi.sh` : argument `utilisateur@hôte` (défaut `pi@radar-pi.local`), rsync vers `~/radar/`, n'échoue pas si `bundle/` est absent (le signale).
- `pi_setup.sh` : chaque étape affiche OK / ÉCHEC et continue ; gère Debian 12 et 13 (Raspberry Pi OS Bookworm / Trixie) ; **ne l'exécute pas** (sudo). Valide par `bash -n` et `shellcheck` (installé).
- `pi_bundle.sh` : **exécute-le pour de vrai** (réseau requis, sans sudo) — il remplit `bundle/` (ignoré par git) avec l'archive du pilote rtl-sdr-blog, les roues numpy aarch64 cp311 et cp313, et `bundle/MANIFEST.txt` (fichiers, tailles, SHA-256). Idempotent ; un téléchargement raté est signalé et le script continue (code 0 avec avertissement). Lance-le depuis la racine de ton worktree : `bundle/` y sera créé ; dis dans ton SUMMARY ce qu'il contient (l'orchestrateur le relancera sur main).
- `tests/test_scripts.py` : `bash -n` sur chaque script, `shellcheck` si présent (skip sinon), `scripts/radar --help` rend 0 **sans uv** (`python3` du système avec numpy ; si `python3 -c "import numpy"` échoue sur cette machine, skip avec raison), droits d'exécution.

## Done when
`bash -n scripts/*.sh` et `shellcheck scripts/*.sh scripts/radar` sans erreur ; `bundle/MANIFEST.txt` existe et liste l'archive du pilote et au moins une roue `numpy-*-cp311-*aarch64.whl` et une `cp313` (sinon dis clairement que le réseau a manqué) ; tout le dépôt vert.

## When finished
Commits petits et fréquents pendant le travail. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par les lignes STATUS / SUMMARY / FILES / TESTS.
