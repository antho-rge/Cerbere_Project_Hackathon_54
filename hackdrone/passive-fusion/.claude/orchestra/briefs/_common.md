# Règles communes à tous les workers de passive-fusion (cette nuit)

- Spec complète et autoportante : `docs/SPEC.md` dans ton worktree. Lis au minimum les §3, §5, §7 (section de ton lot), §8.1 et la ligne de ton lot au §9.3. Les signatures du §7 sont l'interface entre lots : ne les change pas (si tu dois, note-le dans `NOTES.md`).
- **Aucun humain ne répond cette nuit.** Si un point est ambigu, prends le défaut le plus raisonnable compatible avec la spec, note-le en une ligne à la fin de `NOTES.md`, et continue. N'utilise `STATUS: needs-input` que si tu es réellement bloqué.
- Python 3.12 via `uv` : `uv sync` dans ton worktree, puis `uv run pytest`, `uv run ruff check src tests`.
- Jamais de `sudo`, jamais de `hackrf_sweep`/`hackrf_transfer`/API RSA réelle, rien qui émet de la RF. Aucun matériel n'est branché.
- Tests : **jamais les ports fixes 5005, 5006, 8000** (d'autres agents tournent en parallèle) : port éphémère (`bind(("127.0.0.1", 0))`). Tests déterministes, suite complète < 60 s.
- Ne touche **que les fichiers de ton lot** (colonne « Fichiers » du §9.3). `NOTES.md` : ajout de lignes en fin de fichier seulement. `pyproject.toml` est figé après L0.
- **Commits petits et fréquents** sur ta branche (la limite d'usage peut te couper à tout moment) : committe dès qu'un morceau marche.
- Ne push pas, ne merge pas, ne touche pas au checkout principal ni aux autres worktrees.
- Ne termine pas ton tour tant qu'une tâche de fond que tu as lancée tourne encore.
- Code, noms, commentaires en anglais ; textes d'interface en français.

## Fin de tour
Committe tout (aucun fichier non commité). Puis termine ton dernier message par :
```
STATUS: done | needs-input | failed
SUMMARY: <une ou deux lignes>
FILES: <fichiers créés ou modifiés>
TESTS: <commandes lancées et résultat>
```
