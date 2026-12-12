#!/usr/bin/env bash
# Full demo: pf-fusion + simulated passive chain (pf-detect --source sim) + the REAL radar simulator (radar fake).
# Usage: scripts/demo_full.sh [--scenario NAME] [--radar-scenario NAME]
# Ports: PF_PORT (5005), PF_TELEMETRY_PORT (5006), PF_HTTP_PORT (8000). Radar repo: PF_RADAR_DIR (../radar).
# Ctrl-C stops everything.
#
# Story (defaults): the same drone for both chains. Passive scenario "radar_flyby" (src/pf/scenario.py) replays
# the kinematics of `radar fake --scenario flyby` (45 m -> 6 m at 5 m/s, 3 s still at 6 m, 6 m -> 45 m; 18.6 s),
# both looped, on the SAME time origin: pf-detect's --t0 is the `t` of radar fake's first message (scenario time
# 0 there), read from its --stdout. The radar detects below ~26 m while moving (~8 s per loop) -> "confirmé",
# with the fused range on the radar range and P0 recalibrated; the rest of the loop is passive only.
# The detector reference is learned beforehand, without any drone, on scenario "none" (--save-ref then --ref).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${PF_PORT:-5005}"
TELEMETRY_PORT="${PF_TELEMETRY_PORT:-5006}"
HTTP_PORT="${PF_HTTP_PORT:-8000}"
SCENARIO="radar_flyby"
RADAR_SCENARIO="flyby"
BASELINE="${PF_BASELINE:-10}"   # reference learned on scenario "none" (no drone), offline, in well under 1 s
FIRST_MSG_WAIT_S=20             # radar fake start-up (uv + numpy import) is ~1 s

while [[ $# -gt 0 ]]; do
    case "$1" in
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
WORK="$(mktemp -d "${TMPDIR:-/tmp}/pf-demo-full.XXXXXX")"
REF="$WORK/reference.npz"
CAL="$WORK/calibration.json"   # isolated: never runs/calibration.json of the real flight
FIRST="$WORK/radar_first.jsonl"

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
    rm -rf "$WORK"
    exit "$rc"
}
trap 'cleanup 0' INT TERM
trap 'cleanup $?' EXIT

# Detector reference without any drone (scenario "none"), learned offline IN PROCESS: messages go to
# in-memory sinks, so nothing is ever sent on the demo ports (an already running pf-fusion stays untouched).
learn_reference() {
    "$BIN/python" - "$BASELINE" "$REF" "$CAL" <<'PY'
import sys

from pf.cli.detect import build_parser, run

baseline, ref, cal = sys.argv[1:4]
args = build_parser().parse_args(
    ["--source", "sim", "--scenario", "none", "--no-realtime", "--baseline", baseline,
     "--max-seconds", str(float(baseline) + 1), "--save-ref", ref, "--cal", cal]
)
sys.exit(run(args, [], [], log=lambda _: None))
PY
}

# 1. Reference first.
if ! learn_reference >/dev/null 2>&1 || [[ ! -s "$REF" ]]; then
    echo "Échec de l'apprentissage de la référence (scénario none)" >&2
    exit 1
fi

# 2. Fusion and dashboard.
"$BIN/pf-fusion" --cal "$CAL" --port "$PORT" --telemetry-port "$TELEMETRY_PORT" --http-port "$HTTP_PORT" &
FUSION=$!; PIDS+=("$FUSION")
if ! wait_fusion; then
    echo "pf-fusion n'a pas démarré (port déjà pris ?)" >&2
    exit 1
fi

# 3. Real radar simulator, looped. Its stdout copy only serves to read the first message (scenario time 0).
(
    cd "$RADAR_DIR"
    exec env -u VIRTUAL_ENV -u PYTHONPATH -u UV_PROJECT_ENVIRONMENT uv run --no-sync radar fake --scenario "$RADAR_SCENARIO" --loop \
        --host 127.0.0.1 --port "$PORT" --stdout
) > >({ IFS= read -r line && printf '%s\n' "$line" > "$FIRST.part" && mv "$FIRST.part" "$FIRST"; exec cat >/dev/null; }) &
RADAR=$!; PIDS+=("$RADAR")

deadline=$((SECONDS + FIRST_MSG_WAIT_S))
while [[ ! -s "$FIRST" ]]; do
    if ! kill -0 "$RADAR" 2>/dev/null; then
        echo "Échec : radar fake s'est arrêté au démarrage" >&2
        exit 1
    fi
    if ((SECONDS >= deadline)); then
        echo "Échec : aucun message de radar fake en ${FIRST_MSG_WAIT_S} s" >&2
        exit 1
    fi
    sleep 0.05
done
T0="$("$BIN/python" -c 'import json, sys; print(f"{json.loads(open(sys.argv[1]).readline())["t"]:.3f}")' "$FIRST")"

# 4. Passive chain on the radar's time origin, looped like radar fake (t % duration).
"$BIN/pf-detect" --source sim --scenario "$SCENARIO" --loop --t0 "$T0" --ref "$REF" --cal "$CAL" \
    --port "$PORT" --telemetry-port "$TELEMETRY_PORT" &
DETECT=$!; PIDS+=("$DETECT")

echo "============================================================"
echo " Tableau de bord : http://localhost:${HTTP_PORT}"
echo " Passif (simulé) : ${SCENARIO}    Radar (radar fake) : ${RADAR_SCENARIO}    en boucle"
echo " Origine commune des scénarios : t0 = ${T0}"
echo " Ctrl-C pour tout arrêter"
echo "============================================================"

DONE=""
rc=0
wait -n -p DONE "$DETECT" "$RADAR" "$FUSION" || rc=$?
case "$DONE" in
    "$RADAR") echo "Échec : radar fake s'est arrêté (code $rc)" >&2 ;;
    "$DETECT") echo "Échec : pf-detect s'est arrêté (code $rc)" >&2 ;;
    *) echo "pf-fusion s'est arrêté (code $rc)" >&2 ;;
esac
exit $((rc != 0 ? rc : 1))
