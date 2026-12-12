# passive-fusion

Chaîne « détection passive (RSA306B) + fusion radar + tableau de bord web ». Spécification : `docs/SPEC.md`.

```bash
uv sync
uv run pytest
uv run ruff check src tests
```

Points d'entrée (voir `pyproject.toml`) : `pf-sim`, `pf-detect`, `pf-fusion`, `pf-calibrate`, `pf-replay`, `pf-rsa-check`.

Contrat UDP 5005 : `src/pf/contract.py`. Écarts à la spec : `NOTES.md`.
