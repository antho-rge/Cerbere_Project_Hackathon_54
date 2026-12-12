Tu es le worker `pf-l8-server`, lancé par un orchestrateur Claude, pour un morceau d'une tâche plus large répartie entre plusieurs workers.
Tu tournes dans ton propre worktree git sur la branche `worktree-pf-l8-server`, partie de `main` (le socle L0 y est déjà fusionné). D'autres workers modifient d'autres fichiers du dépôt en parallèle : reste dans ce worktree et dans tes fichiers.

**Lis d'abord `/home/nathan/hackdrone/passive-fusion/.claude/orchestra/briefs/_common.md` (règles communes, obligatoires).**

## Objectif d'ensemble
Implémenter la chaîne PASSIVE + FUSION de `docs/SPEC.md` (détection RSA306B, fusion Kalman, tableau de bord web), entièrement testée sur mocks cette nuit. Le socle (contrat, modèle, scénarios, types) est déjà sur `main` : lis `src/pf/` avant de commencer et réutilise-le.

## Ton lot : L8 — Serveur + tableau de bord web (niveau P0, prioritaire)
Spec : §7.13 (tout sauf l'API de calibration, qui est L10), §4 (ports), §5.3 (canal annexe), §3 (affichage : aucune ressource externe, français), critères **L8** au §9.3. Lis aussi `FusionState` au §7.12 : c'est ce que la page affiche (le vrai moteur arrive en parallèle avec L3 ; teste avec un moteur bouchon, et un `state_to_dict` injecté).
Fichiers exclusifs : `src/pf/ui/server.py`, `src/pf/ui/static/index.html`, `src/pf/ui/static/app.js`, `src/pf/ui/static/style.css`, `tests/test_server.py`.

Points d'attention :
- `create_app(engine, cfg, *, state_to_dict=dataclasses.asdict, extra_routers=())` et `serve(engine, cfg)`. Les écouteurs UDP (`asyncio.create_datagram_endpoint`, ports 0 en test) démarrent dans le cycle de vie (lifespan) de l'app pour que `fastapi.testclient.TestClient(app)` les lance ; ports effectifs dans `app.state.udp_port` / `app.state.telemetry_port`. Expose aussi `app.state.engine`, `app.state.cfg`, `app.state.recent_rsa` (deque `(t_arrivée, RsaMsg)` des 60 dernières s).
- Datagramme contrat : `decode_datagram` → `engine.on_message(msg, t)` (t = arrivée, ou `msg.t` si `use_msg_time` et présent) ; lignes invalides → `engine.on_error(src devinée ou None)`. Le moteur ne doit jamais faire tomber la boucle (attrape et compte toute exception). Journal JSONL (`log_dir`, `None` = pas de journal), une ligne par datagramme `{"t_rx","port","raw"}`.
- Canal annexe : dernier `rsa_spectrum` et dernier `truth` gardés et renvoyés dans `/api/state` (`{"state":…,"spectrum":…,"truth":…}`). Historique allégé (§7.13) avec `truth_range_m` tiré du dernier `truth`.
- Boucle de diffusion à `push_hz` ; `WS /ws` : historique 120 s à la connexion, puis états. Routes : `/`, `/api/state`, `/api/history?seconds=`, `/ws`, `POST /api/track/reset`, static.
- Page : thème sombre, lisible à 3 m, français, les 5 zones du §7.13 (bandeau d'état avec les 4 verdicts et couleurs, pastilles Passif/Radar, distance « 85 m ± 40 m » + approche/ETA + mention coasting, courbe distance/temps log 1–1000 m sur 120 s avec bande ±1σ, points passifs/radar, vérité en pointillé, spectre + référence + bande surlignée + barre « Référence en cours… », pied de page technique). JS natif + canvas, reconnexion automatique du WebSocket, **aucune URL http(s):// dans static/** (un test le vérifie). La page doit tolérer des champs `null` partout.
- Petit serveur de dev manuel si tu veux vérifier la page : port **8108** (HTTP) et UDP **5108/5109** uniquement, arrête-le avant de rendre la main.

## Terminé quand
- `uv run pytest tests/test_server.py` passe, couvrant toute la liste **L8** du §9.3.
- `uv run pytest` complet et `uv run ruff check src tests` verts. Tout est commité.
