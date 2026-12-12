You are worker `fix2-pi`, started by an orchestrator Claude session, as one piece of a larger task.
You run in your own git worktree on branch `worktree-fix2-pi`, based on `main`. Another worker edits README.md/docs/RUNBOOK.md in parallel: do not touch those two files.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
La chaîne radar est complète sur `main` et sera branchée sur le vrai matériel demain matin. Une revue adversariale finale a donné des constats : `/home/nathan/hackdrone/radar/.claude/orchestra/review-final.md`. **Vérifie chaque constat toi-même** avant de corriger (si l'un est faux, dis-le). Chaque correction : un test (ou pour un script shell, `bash -n` + `shellcheck` + un test qui vérifie le comportement si faisable sans sudo), un commit.

## Your piece : constat **F1** (= #17 de la première revue) — `scripts/pi_setup.sh`
Fichiers : `scripts/pi_setup.sh`, `tests/test_scripts.py`, ligne(s) en fin de `docs/DECISIONS.md`.
- Quand le pilote V4 n'est pas présent et qu'on compile `rtl-sdr-blog` depuis `bundle/` : purger d'abord les paquets Debian `rtl-sdr`, `librtlsdr0`, `librtlsdr2`, `librtlsdr-dev` (ceux qui sont installés ; `apt-get purge -y` toléré s'ils n'existent pas), **puis** réinstaller `hackrf` si la purge l'a retiré par dépendance (vérifie : `hackrf` dépend-il de librtlsdr ? non normalement, mais garde un contrôle `command -v hackrf_transfer` après), compiler/installer, `ldconfig`, et vérifier ensuite que **`command -v rtl_sdr`** pointe sur `/usr/local/bin/rtl_sdr` et que la bibliothèque qu'il charge réellement (`ldd "$(command -v rtl_sdr)" | awk '/librtlsdr/{print $3}'`) contient « Blog V4 ». La fonction `has_v4_driver` doit tester la bibliothèque chargée par `rtl_sdr` (via `ldd`), pas la première ligne de `ldconfig -p`.
- Cas Debian 13 (Trixie) : si le paquet système contient déjà le support V4, ne rien compiler. Ajoute un `hash -r` après installation.
- Chaque étape garde son OK / ÉCHEC et le script continue. Ne l'exécute pas (sudo) ; valide par `bash -n`, `shellcheck`, et, si possible, un test qui source les fonctions avec des `apt-get`/`ldd`/`strings` factices dans un PATH temporaire (sans sudo réel : remplace `sudo` par une fonction factice via une variable `SUDO=${SUDO-sudo}` que le test met à vide ou à un faux).
- Mets à jour l'en-tête du script (commentaire) pour dire ce qu'il fait et comment vérifier à la main (`rtl_test -t` doit afficher « RTL-SDR Blog V4 Detected »).

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis STATUS / SUMMARY / FILES / TESTS (liste des constats corrigés / rejetés).
