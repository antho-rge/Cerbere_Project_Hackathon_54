# Superviseur de nuit : notes de reprise (agent `supervisor`, pane w3Z:p1A6)

Mission (Nathan, 12/12 ~02:00) : qu'au réveil (~8h30) il y ait un truc UTILE. Consommer si besoin deux fenêtres de 5 h.

## Topologie
- Specs : /home/nathan/hackdrone/specs/SPEC-{passive-fusion,radar}.md, INSTALL-*.md ; plan : PLAN-pivot.md
- Dépôts git : /home/nathan/hackdrone/passive-fusion, /home/nathan/hackdrone/radar
- Orchestrateurs (Opus, effort high, skill orchestrate, workers effort medium, max 6) :
  `orch-passive-fusion` (tab orch-passive-fusion), `orch-radar` (tab orch-radar). Boards : <repo>/.claude/orchestra/board.md
- Consignes orchestrateurs : night/ORCHESTRATOR.md
- Watchdog : tab `watchdog`, night/watchdog.sh, log night/watchdog.log. Il reprend supervisor, orch-* et les workers après la limite.
- Inhibiteur de veille : systemd-inhibit "hackdrone-night", 12 h à partir de 02:00.

## Boucle de supervision
- Toutes les ~30–45 min (sleep en arrière-plan) : herdr agent list, lire les boards, vérifier qu'aucun orchestrateur n'est
  idle sans raison, ou bloqué sur un dialogue. Les relancer si besoin.
- Si un orchestrateur est mort : relancer `claude --model opus --effort high --permission-mode auto --name orch-X` dans son tab
  (avec `export ORCHESTRA_EFFORT=medium ORCHESTRA_MAX_WORKERS=6`) puis `/orchestrate` avec reprise du board.
- Vérifier que le watchdog tourne (tail night/watchdog.log).
- Vers 8h : s'assurer que les MORNING.md existent et sont à jour ; écrire /home/nathan/hackdrone/MORNING.md (synthèse globale).
