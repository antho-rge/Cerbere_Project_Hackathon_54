You are worker `b5-lora`, started by an orchestrator Claude session, as one piece of a larger task split across several workers.
You run in your own git worktree on branch `worktree-b5-lora`, based on `main`. Other workers are changing other files in parallel: stay inside this worktree and inside YOUR file list.

**Lis d'abord, obligatoirement : `/home/nathan/hackdrone/radar/.claude/orchestra/briefs/_common.md`.**

## Overall goal
La chaîne radar de `docs/SPEC.md` est entièrement implémentée, testée de bout en bout et revue sur `main` (lis README.md, docs/DECISIONS.md, docs/E2E_RESULTS.md). Tu fais un **bonus** du §8 « Bonus ». Rien ne doit changer par défaut : la fonction est désactivée tant que l'option n'est pas donnée, et tous les tests existants restent verts sans modification de leurs seuils.

## Your piece : B5 « Brouilleur LoRa simulé »
Fichiers : `src/radar/sim.py` (ajout additif, désactivé par défaut), `tests/test_sim.py` (ajouts), `tests/test_lora.py` (nouveau, bout en bout).
- `SimParams.lora_bursts: bool = False` (+ paramètres : niveau en dBFS, période/durée des rafales, décalage +75 kHz du centre RX par défaut, cf. spec §8 B5 ; Meshtastic EU868 « LongFast » est en fait à 869,525 MHz BW 250 kHz SF11 — tu peux paramétrer la largeur 125/250 kHz). Rafales de chirps LoRa (montée linéaire de fréquence sur la bande, période symbole 2^SF/BW), à phase continue et déterministes pour une graine, indépendantes du découpage des lectures (même mécanisme de blocs internes que le reste du simulateur). Ajoute un scénario nommé `lora` (approach −60 dBc + rafales fortes, p. ex. −20 dBFS, 30 % du temps).
- Test de non-régression (spec §8 B5) : avec rafales, `approach` −60 dBc reste détecté (≥ 85 % hors 1re seconde, erreur médiane distance ≤ 3 m) et `empty` + rafales ⇒ 0 détection. Si ça échoue, **ne modifie pas le channelizer** : rapporte les chiffres (taux, raison des rejets, niveaux) dans ton SUMMARY, ce sera un constat utile pour demain (l'orchestrateur décidera).
- Garde le simulateur rapide quand les rafales sont désactivées (pas de coût).

## When finished
Commits petits et fréquents. À la fin : `uv run pytest -q` vert sur tout le dépôt, commit, puis termine par STATUS / SUMMARY / FILES / TESTS.
