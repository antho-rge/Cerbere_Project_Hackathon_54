# Règles communes à tous les workers de la chaîne RADAR (nuit du 12/12)

- La spec complète est `docs/SPEC.md` (dans ton worktree). Lis au minimum §2, §4, §6.1–6.5 et la section de ton lot (§6.x et §8 « Critères d'acceptation »).
- **Personne ne répondra aux questions cette nuit.** Ne pose pas de question : tranche avec le défaut le plus simple et ajoute UNE ligne par décision à la fin de `docs/DECISIONS.md` (format : `- [Lx] décision — raison`).
- **Aucun matériel n'est branché.** N'exécute JAMAIS une commande qui émet de la RF (`hackrf_transfer -t`, etc.), même si un appareil apparaît. Pas de `sudo`. Utilise les faux binaires (`RADAR_HACKRF_BIN`, `RADAR_RTL_SDR_BIN`) et les simulateurs.
- **Ports** : d'autres workers (de ce dépôt et d'un autre dépôt) tournent en parallèle. Les tests n'utilisent jamais le port 5005 en dur : port éphémère (bind sur 0) ou paramètre. N'utilise que le port de démo indiqué dans ton brief, s'il y en a un.
- Python via `uv` : fais `uv sync` dans ton worktree, puis `uv run pytest -q`. Seule dépendance d'exécution : numpy (compatible 1.24 et 2.x). Pas de scipy à l'exécution (scipy interdit aussi dans les tests sauf si déjà en dépendance dev — par défaut non).
- Code, noms, commentaires en anglais ; messages affichés à l'utilisateur et docs en français.
- **Ne touche que les fichiers de ton lot** (plus une ligne en fin de `docs/DECISIONS.md`). Si tu dois absolument changer un fichier d'un autre lot (ex. `config.py`), fais-le de façon minimale et additive, et signale-le clairement dans ton SUMMARY.
- **Commits petits et fréquents** (la limite d'usage peut te couper à tout moment) : commit dès qu'une partie tient debout.
- Ne push pas, ne merge pas, ne touche pas au checkout principal `/home/nathan/hackdrone/radar` ni aux autres worktrees.
- Ne termine pas ton tour tant qu'un travail lancé en arrière-plan tourne encore.
- Avant de finir : `uv run pytest -q` vert sur **tout** le dépôt (pas seulement tes tests), puis commit.

## Fin de tour obligatoire
Termine ton dernier message par :
```
STATUS: done | needs-input | failed
SUMMARY: <une ou deux lignes>
FILES: <fichiers créés ou modifiés>
TESTS: <ce que tu as lancé et le résultat>
```
