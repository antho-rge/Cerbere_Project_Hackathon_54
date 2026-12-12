#!/usr/bin/env bash
# Simulated demo (SPEC §1): pf-fusion + pf-detect --source sim + pf-sim --only radar, same time origin.
# Usage: scripts/demo_sim.sh [--loop] [--scenario NAME]
# Ports: PF_PORT (5005), PF_TELEMETRY_PORT (5006), PF_HTTP_PORT (8000). Ctrl-C stops everything.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${PF_PORT:-5005}"
TELEMETRY_PORT="${PF_TELEMETRY_PORT:-5006}"
HTTP_PORT="${PF_HTTP_PORT:-8000}"
SCENARIO="demo"
LOOP=0
BASELINE="${PF_BASELINE:-8}"   # the demo drone switches on at t = 10 s: learn the reference before that
LEAD_S=3                        # shared origin t0 = now + LEAD_S

while [[ $# -gt 0 ]]; do
    case "$1" in
        --loop) LOOP=1 ;;
        --scenario) SCENARIO="$2"; shift ;;
        -h|--help) sed -n '2,4p' "$0" | sed 's/^# //'; exit 0 ;;
        *) echo "Option inconnue : $1" >&2; exit 2 ;;
    esac
    shift
done

if [[ ! -x .venv/bin/pf-fusion ]]; then
    uv sync -q
fi
BIN="$ROOT/.venv/bin"
# Isolated calibration: the simulated demo never reads (or writes) runs/calibration.json of the real flight.
CAL_DIR="$(mktemp -d "${TMPDIR:-/tmp}/pf-demo-sim.XXXXXX")"
CAL="$CAL_DIR/calibration.json"

PIDS=()
# SIGTERM to every child, wait at most STOP_WAIT_S, then SIGKILL the survivors.
STOP_WAIT_S=5
stop_children() {
    local pid alive deadline
    for pid in "${PIDS[@]}"; do kill -TERM "$pid" 2>/dev/null || true; done
    deadline=$((SECONDS + STOP_WAIT_S))
    while ((SECONDS < deadline)); do
        alive=0
        for pid in "${PIDS[@]}"; do kill -0 "$pid" 2>/dev/null && alive=1; done
        ((alive)) || break
        sleep 0.1
    done
    for pid in "${PIDS[@]}"; do
        if kill -0 "$pid" 2>/dev/null; then
            echo "PID $pid ne répond pas : kill -9" >&2
            kill -KILL "$pid" 2>/dev/null || true
        fi
    done
    for pid in "${PIDS[@]}"; do wait "$pid" 2>/dev/null || true; done
}
# Up to 15 s for the dashboard to answer GET /api/state; fails as soon as pf-fusion dies.
wait_fusion() {
    local i
    for ((i = 0; i < 150; i++)); do
        kill -0 "$FUSION" 2>/dev/null || return 1
        if "$BIN/python" -c 'import sys, urllib.request as u
u.urlopen(f"http://127.0.0.1:{sys.argv[1]}/api/state", timeout=0.5).read()' "$HTTP_PORT" 2>/dev/null; then
            return 0
        fi
        sleep 0.1
    done
    return 1
}
# Exit code kept: 0 when stopped by Ctrl-C/SIGTERM, the failing command's code otherwise.
cleanup() {
    local rc="$1"
    trap - INT TERM EXIT
    echo
    echo "Arrêt de la démo…"
    stop_children
    rm -rf "$CAL_DIR"
    exit "$rc"
}
trap 'cleanup 0' INT TERM
trap 'cleanup $?' EXIT

"$BIN/pf-fusion" --cal "$CAL" --port "$PORT" --telemetry-port "$TELEMETRY_PORT" --http-port "$HTTP_PORT" &
FUSION=$!; PIDS+=("$FUSION")
if ! wait_fusion; then
    echo "pf-fusion n'a pas démarré (port déjà pris ?)" >&2
    exit 1
fi

echo "============================================================"
echo " Tableau de bord : http://localhost:${HTTP_PORT}"
echo " Scénario : ${SCENARIO}    Ctrl-C pour tout arrêter"
echo "============================================================"

while true; do
    T0="$("$BIN/python" -c "import time; print(f'{time.time() + $LEAD_S:.3f}')")"
    "$BIN/pf-detect" --source sim --scenario "$SCENARIO" --t0 "$T0" --baseline "$BASELINE" --cal "$CAL" \
        --port "$PORT" --telemetry-port "$TELEMETRY_PORT" &
    DETECT=$!; PIDS+=("$DETECT")
    "$BIN/pf-sim" --only radar --scenario "$SCENARIO" --t0 "$T0" \
        --port "$PORT" --telemetry-port "$TELEMETRY_PORT" &
    SIM=$!; PIDS+=("$SIM")
    rc_detect=0; rc_sim=0
    wait "$DETECT" || rc_detect=$?
    wait "$SIM" || rc_sim=$?
    PIDS=("$FUSION")
    if [[ "$rc_detect" -ne 0 || "$rc_sim" -ne 0 ]]; then
        echo "Échec : pf-detect code $rc_detect, pf-sim code $rc_sim" >&2
        exit $((rc_detect != 0 ? rc_detect : rc_sim))
    fi
    [[ "$LOOP" -eq 1 ]] || break
    echo "--- scénario terminé, on recommence ---"
done

echo "Scénario terminé. Le tableau de bord reste ouvert ; Ctrl-C pour arrêter."
wait "$FUSION"
