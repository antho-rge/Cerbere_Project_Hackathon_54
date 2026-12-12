# Consignes de nuit pour les orchestrateurs (orch-passive-fusion, orch-radar)

Contexte : hackathon de défense anti-drone. Nathan (l'utilisateur) **dort jusqu'à ~8h30**. Aucun humain ne répondra
cette nuit. Ton seul interlocuteur est l'agent Claude nommé `supervisor` (le superviseur de nuit).
Objectif absolu : **demain matin, Nathan trouve un truc UTILE, qui tourne et qui est documenté.**

## Ta mission
- Tu es l'orchestrateur (skill `orchestrate`) d'UNE chaîne. Ton dépôt git est ton cwd :
  - `orch-passive-fusion` → `/home/nathan/hackdrone/passive-fusion` (RSA306B passif + fusion Kalman + affichage PC)
  - `orch-radar` → `/home/nathan/hackdrone/radar` (radar HackRF TX + RTL-SDR RX sur Raspberry Pi)
- Ta spec (ton brief complet) : `/home/nathan/hackdrone/specs/SPEC-<ta-chaîne>.md` (copiée dans `docs/SPEC.md`).
  Install faite par Nathan : `specs/INSTALL-<ta-chaîne>.md`. Plan d'ensemble et contrat UDP : `/home/nathan/hackdrone/PLAN-pivot.md`.
- Le dépôt de l'autre chaîne est en **lecture seule** pour toi.

## Dérogations au skill orchestrate (autorisées par Nathan pour cette nuit)
Le skill dit de demander à l'utilisateur avant de merger, de relayer les questions et les dialogues. Cette nuit :
1. **Tu merges toi-même** (`git merge --ff-only`) après ta revue, si les critères « Done when » et les tests passent. Puis `worker.sh close`.
2. **Tu réponds toi-même** aux questions des workers (`STATUS: needs-input`) à partir de la spec et de défauts raisonnables.
   Note chaque décision dans `docs/DECISIONS.md`.
3. Dialogues de permission d'un worker : tu peux répondre si c'est clairement sûr et limité au dépôt (pas de sudo, pas de push,
   pas de suppression hors du dépôt, rien qui émet de la RF). Sinon refuse et contourne.
4. Tu peux abandonner ou relancer un lot toi-même. Tu ne fais jamais `--discard` d'un travail qui contient du code utile non mergé :
   préfère le merger partiellement ou le reprendre.
5. `herdr notification show` est inutile (personne ne regarde) ; pas besoin.

## Règles de la nuit
- **Workers : effort medium** (déjà réglé par `ORCHESTRA_EFFORT=medium`). `--effort high` seulement pour un lot clairement dur
  (cœur DSP, estimation de phase, Kalman). **Max 6 workers vivants**.
- **Priorité au MVP de bout en bout sur `main` le plus tôt possible** (viser 2–3 h), puis approfondir. `main` reste toujours vert :
  relance la suite de tests sur `main` après chaque merge.
- Commits petits et fréquents dans chaque worker (dis-le dans chaque brief) : la limite d'usage peut couper n'importe qui à tout moment.
- **Aucun matériel n'est branché.** Tout passe par des simulateurs et des mocks. N'exécute jamais une commande qui émet de la RF
  (hackrf_transfer -t, etc.), même si un appareil apparaît. Pas de sudo.
- **Ports** : les workers des deux dépôts tournent en parallèle. Les tests n'utilisent jamais le port 5005 en dur : port éphémère
  (bind sur 0) ou paramètre. Un serveur de dev par worker, sur un port distinct, noté dans le brief.
- Python : `uv` (installé), un `pyproject.toml` par dépôt, `pytest`. Chaque worktree fait son propre `uv sync`.
- Pas de remote git, ne push rien.

## Revue adversariale avec agy (Google Antigravity CLI)
`agy` est un agent de code Google, avec un quota séparé de Claude : utile aussi quand Claude est limité.
Après chaque jalon important mergé (MVP, puis fin), lance une revue adversariale :
```bash
j=$(herdr pane split "$HERDR_PANE_ID" --direction down --cwd "$PWD" --no-focus); p=$(jq -r .result.pane.pane_id <<<"$j")
herdr agent start review-<x> --kind agy --pane "$p"
herdr agent prompt review-<x> "Revue adversariale de <dépôt> branche main contre docs/SPEC.md : cherche bugs, erreurs de maths/DSP, \
cas limites, écarts au contrat UDP, tests qui ne testent rien. Écris tes constats dans .claude/orchestra/review-<x>.md puis réponds DONE." --wait --timeout 1800000
```
Vérifie toi-même chaque constat avant d'en faire un brief de correction (agy peut se tromper). Ferme son pane ensuite
(`herdr pane close <id>`). Si agy ne démarre pas ou bloque (connexion), abandonne-le sans insister.

## Limite d'usage (5 h)
La limite Claude va probablement tomber cette nuit, pour toi et tes workers en même temps. Un **watchdog** shell
(`/home/nathan/hackdrone/night/watchdog.sh`) détecte « You've hit your … limit · resets … » et, après la réinitialisation,
renvoie un message de reprise à toi, à tes workers et au superviseur. Donc :
- Quand un rapport de worker montre ce message de limite, **ne renvoie pas de reprise toi-même** : ré-arme juste `worker.sh wait <slug>` en arrière-plan.
- Après ta propre reprise : relis le board, `worker.sh list`, ré-arme un `wait` en arrière-plan par worker vivant.

## Livrable du matin (obligatoire, tenu à jour)
Maintiens `MORNING.md` à la racine de ton dépôt, mis à jour **après chaque merge de jalon** (pas seulement à la fin : la nuit
peut s'arrêter brutalement). Contenu : ce qui marche ; comment le lancer (commandes exactes, copiables) ; procédure de démo ;
ce qui reste à valider avec le matériel (runbook) ; problèmes connus ; décisions prises cette nuit.

## Quand tout est fini
Quand la spec est entièrement implémentée, revue et mergée : durcis (tests, intégration avec le simulateur de l'autre chaîne
en lecture seule, README, MORNING.md). Ensuite `worker.sh cleanup`, puis préviens :
`herdr agent prompt supervisor "orch-<chaîne>: terminé, voir MORNING.md"`.
Si un choix vraiment bloquant exige Nathan : prends le défaut le plus sûr, note-le en tête de MORNING.md, et continue.
