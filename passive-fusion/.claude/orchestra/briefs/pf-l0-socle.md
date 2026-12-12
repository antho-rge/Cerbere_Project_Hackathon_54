Tu es le worker `pf-l0-socle`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l0-socle`, partie de `main`. Reste dans ce worktree.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION décrite dans `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit.

## Ton lot : L0 — Socle (bloquant pour tous les autres lots, 8 workers attendent derrière toi : vise juste et vite)
Spec : §6 (arborescence, `pyproject.toml` exact), §7.1 à §7.5, §5.4 (fixtures à recopier telles quelles), et les critères **L0** au §9.3.

Fichiers (exclusifs) : `pyproject.toml`, `.python-version` (`3.12`), `.gitignore` (ajouter `runs/`), `README.md` (ébauche courte), `NOTES.md` (créer avec un titre et une section « Écarts à la spec »), **tous** les `__init__.py` de l'arborescence §6 (`src/pf/`, `spectrum/`, `detect/`, `fusion/`, `ui/`, `cli/`), `src/pf/{config,contract,model,scenario}.py`, `src/pf/spectrum/base.py`, `tests/conftest.py`, `tests/fixtures/contract_valid.jsonl`, `tests/fixtures/contract_invalid.jsonl`, `tests/test_{contract,model,scenario}.py`.

Points d'attention :
- `pyproject.toml` : recopie exacte du §6 (tous les points d'entrée, même vers des modules pas encore écrits). Personne d'autre n'y touchera. Vérifie que `uv sync` passe (le paquet doit se construire même si `pf.cli.sim` etc. n'existent pas encore).
- `contract.py` : strict en écriture (ordre des clés, toutes présentes, `null` pour inconnu, NaN/Inf → null, arrondis §5.2 : Hz entiers, dB à 0,1, m à 0,1, `t` à la ms, une ligne + `\n`), tolérant en lecture (§5.2). `detected` doit être un vrai `bool` ; les nombres acceptent int/float mais jamais bool ni str ; NaN lu → `ContractError`. Un objet JSON non-dict → `ContractError`. `t` absent → `None` dans le message (la fusion le remplacera par l'heure d'arrivée).
- `decode_datagram` : plusieurs lignes par datagramme, lignes vides ignorées, renvoie `(messages valides, nb invalides)`.
- `UdpReceiver.recv(timeout_s)` renvoie `(datagramme, time.time() à l'arrivée)` ou `None`.
- `model.py` : `range_from_power` borne la distance à [1, 5000] m ; sigma = range·ln(10)/(10·n)·sigma_db.
- `scenario.py` : les 5 scénarios du §7.4 (pour `approach`/`hover`/`far`/`none` : `t_on=0`, `t_off=duration` ; `none` → jamais présent). Interpolation linéaire, vitesse = pente du segment courant (au point exact d'un changement de segment, prends le segment qui commence). Vérifie toutes les valeurs du critère L0.
- `conftest.py` : fixtures `free_udp_port` (port éphémère libre) et `rng` (`numpy.random.default_rng(0)`).
- `spectrum/base.py` : `SpectrumFrame` + `SpectrumSource` (Protocol) exactement comme §7.5.

## Terminé quand
- `uv sync && uv run pytest tests/test_contract.py tests/test_model.py tests/test_scenario.py && uv run ruff check src tests` sort en 0.
- Tous les points de la liste L0 du §9.3 sont couverts par un test.
- Tout est commité.
