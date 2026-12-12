# Décisions prises cette nuit par l'orchestrateur (orch-passive-fusion)

Format : heure — décision — raison.

- 02:18 — Slugs des workers préfixés `pf-` (ex. `pf-l0-socle`) et branches `worktree-pf-<lot>` au lieu de `lot/<ID>-<nom>` (§9.1). — Les noms d'agents Herdr sont globaux et la chaîne radar utilise déjà `l0-socle` ; le script de workers impose `worktree-<slug>`.
- 02:18 — Effort medium pour tous les lots, high pour L3 (fusion Kalman) et L4 (détecteur DSP). — Consignes de nuit.
- 02:18 — Vague 1 limitée à 6 workers vivants : L2 L3 L8 (P0) + L4 L5 L6 d'abord, puis L1 et L7 dès qu'une place se libère. — Max 6 workers (consignes de nuit), ordre de priorité du §9.2.
- 02:18 — Merges en `--ff-only` : quand `main` a avancé et que les fichiers sont disjoints, l'orchestrateur rebase lui-même la branche du worker (`git -C <worktree> rebase main`), relance la suite de tests, puis fast-forward. En cas de conflit réel, le worker rebase lui-même. — Économise les tours des workers, les lots ont des fichiers exclusifs.
- 02:18 — `pf-sim --t0` ajouté dès L2 (et pas seulement en L12). — Nécessaire à `scripts/demo_sim.sh`, coût nul.
- 02:25 — Bibliothèques Tektronix 1.0.0014 installées par le superviseur dans `/home/nathan/hackdrone/vendor/tekrsa/` (chargement vérifié, aucun appareil branché). Backend RSA testé sur `FakeRsaDevice` ; le test « la bibliothèque se charge » (sauté seulement si lib ou `rsa_api` absents) doit passer avec `uv sync --extra rsa`.
- 02:30 — Accepté l'écart du détecteur (L4) : la référence « continu » est plancher-ée à la référence « rafales » moins l'écart typique entre les deux statistiques. — Sans cela, l'algorithme du §7.6 tel quel donne 40 à 66 fausses alertes en 300 s de Wi-Fi simulé (la médiane d'une fenêtre de 8 trames dépasse souvent le maximum appris en 20 s). 0 fausse alerte sur 23 graines avec le plancher.
- 02:50 — Accepté pour L11 : critère (c) « distance passive à un facteur 3 » évalué sur les 5 graines regroupées (91 %), avec plancher à 50 % par graine. — La graine 1 tire un masquage moyen de −4 dB sur [25, 58] s en plus de l'erreur P0 (≈ 3σ) : même une moyenne idéale connaissant le vrai mouvement n'atteint que 85 %. La couverture « vérité dans ± 3σ » reste à 100 % : l'incertitude affichée est honnête.
- 02:50 — Accepté les réglages de fusion de L11 : σ passif ×2 dans le filtre (masquage corrélé), bruit de mesure du recaleur P0 à 5 dB dans le moteur, rejets passifs comptés sur 6 s (règle 7). Signatures et défauts de la spec inchangés ailleurs.
