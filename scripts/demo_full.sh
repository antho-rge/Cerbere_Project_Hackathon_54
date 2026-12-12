#!/usr/bin/env bash
# Full demo: pf-fusion + simulated passive chain (pf-detect --source sim) + the REAL radar simulator (radar fake).
# Usage: scripts/demo_full.sh [--once] [--scenario NAME] [--radar-scenario NAME]
# Ports: PF_PORT (5005), PF_TELEMETRY_PORT (5006), PF_HTTP_PORT (8000). Radar repo: PF_RADAR_DIR (../radar).
# Ctrl-C stops everything.
#
# Story (defaults): passive scenario "demo" (drone switches on at t = 10 s, 200 m -> 10 m -> 150 m over 130 s,
# looped) and radar "flyby" looped (45 m -> 6 m at 5 m/s, 3 s hover, 6 m -> 45 m: 18.6 s per loop; detected
# below ~26 m while moving, ~8 s out of every 18.6 s). Both chains see the target at the same time during those
# radar windows -> verdict "confirmé", in between "passif seul". The trajectories are NOT the same drone: the
# radar simulator is a near-field (<= 45 m) back-and-forth, the passive one a slow 200 m pass. Only presence
# (the verdict) is coherent; the fused range jumps between the two (gating/re-initialisation). See docs/RUNBOOK.md.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${PF_PORT:-5005}"
TELEMETRY_PORT="${PF_TELEMETRY_PORT:-5006}"
HTTP_PORT="${PF_HTTP_PORT:-8000}"
SCENARIO="demo"
RADAR_SCENARIO="flyby"
LOOP=1
BASELINE="${PF_BASELINE:-8}"   # the demo drone switches on at t = 10 s: learn the reference before that
LEAD_S=3

while [[ $# -gt 0 ]]; do
    case "$1" in
        --once) LOOP=0 ;;
        --scenario) SCENARIO="$2"; shift ;;
        --radar-scenario) RADAR_SCENARIO="$2"; shift ;;
        -h|--help) sed -n '2,5p' "$0" | sed 's/^# //'; exit 0 ;;
        *) echo "Option inconnue : $1" >&2; exit 2 ;;
    esac
    shift
done

# The radar repository is read only: never `uv sync` there, only `uv run --no-sync`.
RADAR_DIR="${PF_RADAR_DIR:-$ROOT/../radar}"
if [[ -z "${PF_RADAR_DIR:-}" && ! -d "$RADAR_DIR" && "$ROOT" == */.claude/worktrees/* ]]; then
    RADAR_DIR="${ROOT%%/.claude/worktrees/*}/../radar"   # git worktree: next to the main checkout
fi
if [[ ! -f "$RADAR_DIR/pyproject.toml" ]]; then
    echo "Dépôt radar introuvable : $RADAR_DIR (définir PF_RADAR_DIR)" >&2
    exit 2
fi
if [[ ! -d "$RADAR_DIR/.venv" ]]; then
    echo "Environnement du dépôt radar absent : $RADAR_DIR/.venv (lancer « uv sync » dans le dépôt radar)" >&2
    exit 2
fi
if ! command -v uv >/dev/null 2>&1; then
    echo "uv introuvable dans le PATH" >&2
    exit 2
fi
RADAR_DIR="$(cd "$RADAR_DIR" && pwd)"

if [[ ! -x .venv/bin/pf-fusion ]]; then
    uv sync -q
fi
BIN="$ROOT/.venv/bin"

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
    exit "$rc"
}
trap 'cleanup 0' INT TERM
trap 'cleanup $?' EXIT

"$BIN/pf-fusion" --port "$PORT" --telemetry-port "$TELEMETRY_PORT" --http-port "$HTTP_PORT" &
FUSION=$!; PIDS+=("$FUSION")
if ! wait_fusion; then
    echo "pf-fusion n'a pas démarré (port déjà pris ?)" >&2
    exit 1
fi

# Real radar simulator, looped for the whole demo; its own clock (t = time.time()) like pf-detect's.
(
    cd "$RADAR_DIR"
    exec env -u VIRTUAL_ENV -u PYTHONPATH uv run --no-sync radar fake --scenario "$RADAR_SCENARIO" --loop \
        --host 127.0.0.1 --port "$PORT"
) &
RADAR=$!; PIDS+=("$RADAR")

echo "============================================================"
echo " Tableau de bord : http://localhost:${HTTP_PORT}"
echo " Passif (simulé) : ${SCENARIO}    Radar (radar fake) : ${RADAR_SCENARIO}, en boucle"
echo " Ctrl-C pour tout arrêter"
echo "============================================================"

while true; do
    T0="$("$BIN/python" -c "import time; print(f'{time.time() + $LEAD_S:.3f}')")"
    "$BIN/pf-detect" --source sim --scenario "$SCENARIO" --t0 "$T0" --baseline "$BASELINE" \
        --port "$PORT" --telemetry-port "$TELEMETRY_PORT" &
    DETECT=$!; PIDS+=("$DETECT")
    DONE=""
    rc=0
    wait -n -p DONE "$DETECT" "$RADAR" || rc=$?
    if [[ "$DONE" == "$RADAR" ]]; then
        echo "Échec : radar fake s'est arrêté (code $rc)" >&2
        exit $((rc != 0 ? rc : 1))
    fi
    PIDS=("$FUSION" "$RADAR")
    if [[ "$rc" -ne 0 ]]; then
        echo "Échec : pf-detect code $rc" >&2
        exit "$rc"
    fi
    [[ "$LOOP" -eq 1 ]] || break
    echo "--- scénario passif terminé, on recommence ---"
done

echo "Scénario passif terminé. Radar et tableau de bord continuent ; Ctrl-C pour arrêter."
wait "$FUSION"
