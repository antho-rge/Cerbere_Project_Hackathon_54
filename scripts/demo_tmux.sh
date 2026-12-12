#!/usr/bin/env bash
# Same as demo_sim.sh ("sim", default) or run_live.sh ("live"), one process per tmux pane.
# Usage: scripts/demo_tmux.sh [sim|live]      Stop: tmux kill-session -t pf-demo
# Ports: PF_PORT (5005), PF_TELEMETRY_PORT (5006), PF_HTTP_PORT (8000). Session name: PF_TMUX_SESSION.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
MODE="${1:-sim}"
SESSION="${PF_TMUX_SESSION:-pf-demo}"
PORT="${PF_PORT:-5005}"
TELEMETRY_PORT="${PF_TELEMETRY_PORT:-5006}"
HTTP_PORT="${PF_HTTP_PORT:-8000}"
PORTS="--port $PORT --telemetry-port $TELEMETRY_PORT"

if [[ "$MODE" == "-h" || "$MODE" == "--help" ]]; then sed -n '2,4p' "$0" | sed 's/^# //'; exit 0; fi
command -v tmux >/dev/null || { echo "tmux introuvable : utiliser scripts/demo_sim.sh" >&2; exit 1; }
if tmux has-session -t "$SESSION" 2>/dev/null; then
    echo "La session $SESSION existe déjà : tmux attach -t $SESSION (ou tmux kill-session -t $SESSION)" >&2
    exit 1
fi
# .venv with the console scripts; with argument 1 (RSA306B source) also the rsa extra (tekrsa-api-wrap).
# A plain `uv sync` (tests, demo_sim.sh) leaves rsa_api out: checked by importing it, not by .venv presence.
# Always synced WITH the rsa extra, so that a later sync never uninstalls rsa_api (uv sync is exact).
ensure_venv() {
    local need_rsa="$1"
    if [[ -x .venv/bin/pf-fusion ]] && { [[ "$need_rsa" != 1 ]] || .venv/bin/python -c 'import rsa_api' 2>/dev/null; }; then
        return 0
    fi
    echo "Installation de l'environnement Python : uv sync --extra rsa…" >&2
    if ! uv sync -q --extra rsa; then
        echo "ÉCHEC de « uv sync --extra rsa » (pas de réseau ? relancer avec une connexion)" >&2
        return 1
    fi
    if [[ "$need_rsa" == 1 ]] && ! .venv/bin/python -c 'import rsa_api' 2>/dev/null; then
        echo "ÉCHEC : module rsa_api toujours absent après « uv sync --extra rsa » (paquet tekrsa-api-wrap)" >&2
        return 1
    fi
}
ensure_venv "$([[ "$MODE" == live && "${PF_SOURCE:-rsa}" == rsa ]] && echo 1 || echo 0)" || exit 1
BIN="$ROOT/.venv/bin"

case "$MODE" in
    sim)
        T0="$("$BIN/python" -c 'import time; print(f"{time.time() + 5:.3f}")')"
        # Isolated calibration: the simulated demo never reads runs/calibration.json of the real flight.
        CAL="$(mktemp -d "${TMPDIR:-/tmp}/pf-demo-tmux.XXXXXX")/calibration.json"
        DETECT="$BIN/pf-detect --source sim --scenario demo --baseline 8 --cal $CAL --t0 $T0 $PORTS"
        OTHER="$BIN/pf-sim --only radar --scenario demo --t0 $T0 $PORTS"
        ;;
    live)
        mkdir -p runs
        CAL="runs/calibration.json"
        REF_FILE="runs/reference-${PF_SOURCE:-rsa}.npz"   # one per source, as run_live.sh
        if [[ -f "$REF_FILE" ]]; then
            REF="--ref $REF_FILE"
        else
            REF="--baseline 30 --save-ref $REF_FILE"
        fi
        DETECT="$BIN/pf-detect --source ${PF_SOURCE:-rsa} $REF --cal $CAL"
        DETECT="$DETECT --record runs/spectra-$(date +%Y%m%d-%H%M%S).npz $PORTS"
        OTHER="echo 'Radar réel attendu sur UDP $PORT. Sans radar : $BIN/pf-sim --only radar --scenario demo $PORTS'"
        ;;
    *) echo "Mode inconnu : $MODE (sim|live)" >&2; exit 2 ;;
esac

HOLD="; read -r -p 'Processus terminé. Entrée pour fermer le volet…'"
tmux new-session -d -s "$SESSION" -n pf -c "$ROOT" \
    "$BIN/pf-fusion --cal $CAL $PORTS --http-port $HTTP_PORT$HOLD"
tmux split-window -v -t "$SESSION:pf" -c "$ROOT" "sleep 1.5; $DETECT$HOLD"
tmux split-window -v -t "$SESSION:pf" -c "$ROOT" "sleep 1.5; $OTHER$HOLD"
tmux select-layout -t "$SESSION:pf" even-vertical
echo "Tableau de bord : http://localhost:${HTTP_PORT}"
echo "Arrêt : tmux kill-session -t $SESSION"
if [[ -z "${TMUX:-}" && -t 1 ]]; then
    exec tmux attach -t "$SESSION"
fi
