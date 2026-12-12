# MORNING — chaîne passive + fusion (mis à jour au fil de la nuit)

> Dernière mise à jour : 02:20 — nuit en cours, rien n'est encore fusionné sur `main`.

## État
| Lot | Contenu | État |
|---|---|---|
| L0 | Socle : contrat, modèle, scénarios | en cours |
| L1–L8 | Calibration, simulateur, fusion, détecteur, spectres, RSA, HackRF, serveur | en attente de L0 |
| L9–L12 | CLI, bout en bout, scripts, doc | en attente |

## Ce qui marche
Rien encore.

## Comment lancer
À venir.

## Ce qui reste à valider avec le matériel
Voir `docs/SPEC.md` §8.3 et §10 (le runbook final sera dans `docs/RUNBOOK.md`).
- Bibliothèques Tektronix 1.0.0014 installées dans `/home/nathan/hackdrone/vendor/tekrsa/` (chargement vérifié cette nuit). Reste à valider avec l’appareil : connexion, appels du wrapper, cadence de balayage (`uv run pf-rsa-check`).

## Problèmes connus
Aucun pour l'instant.

## Décisions de la nuit
Voir `docs/DECISIONS.md`.
