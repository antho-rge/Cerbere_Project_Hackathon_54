# MORNING — chaîne passive + fusion (mis à jour au fil de la nuit)

> Dernière mise à jour : 02:31 — vague 1 fusionnée (L0–L8), vague 2 en cours (L9 `pf-detect`, L10 `pf-fusion`, L11 bout en bout). `main` vert : 234 tests.

## État
| Lot | Contenu | État |
|---|---|---|
| L0 | Socle : contrat UDP, modèle puissance↔distance, scénarios | ✅ fusionné |
| L1 | Calibration (`runs/calibration.json`, ajustement P0/n) | ✅ fusionné |
| L2 | Simulateur de messages + `pf-sim` | ✅ fusionné |
| L3 | Fusion : Kalman 2 états, recalage P0, moteur | ✅ fusionné |
| L4 | Détecteur (référence, seuils, regroupement, hystérésis) | ✅ fusionné (écart noté : plancher anti-Wi-Fi) |
| L5 | Spectres synthétiques, enregistrement/rejeu `.npz` | ✅ fusionné |
| L6 | Backend RSA306B + `pf-rsa-check` | ✅ fusionné (mock ; chargement de la lib Tektronix vérifié) |
| L7 | Repli `hackrf_sweep` | ✅ fusionné |
| L8 | Serveur web + tableau de bord | ✅ fusionné |
| L9–L11 | `pf-detect`, `pf-fusion` + calibration, bout en bout | en cours |
| L12 | Rejeu, scripts de démo, runbook | en attente |

## Ce qui marche déjà
```bash
cd /home/nathan/hackdrone/passive-fusion
uv sync && uv run pytest                 # suite complète, < 10 s
uv run pf-rsa-check --fake               # diagnostic RSA sur appareil simulé
uv run pf-sim --scenario demo --port 5005 # messages simulés rsa + radar (il faut pf-fusion en face, lot L10)
```

## Comment lancer
À compléter quand L10/L12 seront fusionnés (`scripts/demo_sim.sh`).

## Ce qui reste à valider avec le matériel
Voir `docs/SPEC.md` §8.3 et §10 (le runbook final sera dans `docs/RUNBOOK.md`).
- Bibliothèques Tektronix 1.0.0014 installées dans `/home/nathan/hackdrone/vendor/tekrsa/` (chargement vérifié cette nuit). Reste à valider avec l'appareil : connexion, appels du wrapper, cadence de balayage (`uv sync --extra rsa && uv run pf-rsa-check`). Tout correctif du wrapper se fait **uniquement** dans `TekRsaDevice` (`src/pf/spectrum/rsa.py`). Point fragile probable : `TekRsaDevice.acquire` refuse une trace si `n_valid != trace_points`.

## Problèmes connus
- Détecteur : sans le plancher ajouté (voir `NOTES.md`), le Wi-Fi en rafales déclenche des fausses alertes ; avec, 0 fausse alerte en simulation. À revérifier sur le vrai Wi-Fi du hackathon (5 min sans drone, §10.4).

## Décisions de la nuit
Voir `docs/DECISIONS.md` et `NOTES.md` (écarts à la spec, lot par lot).
