#!/usr/bin/env bash
# Live chain (RUNBOOK §4): pf-fusion + pf-detect --source rsa (RSA306B). Ctrl-C stops both.
# Usage: scripts/run_live.sh [--new-ref] [extra pf-detect options, e.g. --margin 8 --ignore 2400:2480]
#   without runs/reference-<source>.npz (or with --new-ref, anywhere): learns a 30 s reference, NO drone on.
# Ports: PF_PORT (5005), PF_TELEMETRY_PORT (5006), PF_HTTP_PORT (8000). PF_SOURCE=hackrf for the fallback.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${PF_PORT:-5005}"
TELEMETRY_PORT="${PF_TELEMETRY_PORT:-5006}"
HTTP_PORT="${PF_HTTP_PORT:-8000}"
SOURCE="${PF_SOURCE:-rsa}"
REF="runs/reference-${SOURCE}.npz"   # one per source: RSA dBm and HackRF dBFS do not compare
CAL="runs/calibration.json"

# --new-ref (at any position) sets NEW_REF=1; every other argument goes to pf-detect through ARGS.
parse_args() {
    local arg
    NEW_REF=0
    ARGS=()
    for arg in "$@"; do
        case "$arg" in
            -h|--help) sed -n '2,5p' "$0" | sed 's/^# //'; exit 0 ;;
            --new-ref) NEW_REF=1 ;;
            *) ARGS+=("$arg") ;;
        esac
    done
}
parse_args "$@"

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
ensure_venv "$([[ "$SOURCE" == rsa ]] && echo 1 || echo 0)" || exit 1
BIN="$ROOT/.venv/bin"
mkdir -p runs

PIDS=()
# SIGTERM to every child, wait at most STOP_WAIT_S, then SIGKILL the survivors
# (the Tektronix library may block and ignore SIGTERM, RUNBOOK §10.2).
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
    echo "Arrêt…"
    stop_children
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

RECORD="runs/spectra-$(date +%Y%m%d-%H%M%S).npz"
if [[ "$NEW_REF" -eq 1 || ! -f "$REF" ]]; then
    echo ">>> Référence 30 s : AUCUN drone ni radiocommande allumé <<<"
    REF_ARGS=(--baseline 30 --save-ref "$REF")
    if [[ "$NEW_REF" -eq 0 && -f runs/reference.npz ]]; then
        echo "Ancienne runs/reference.npz ignorée (source inconnue). Si elle vient de « $SOURCE » : mv runs/reference.npz $REF"
    fi
else
    echo "Référence existante : $REF (--new-ref pour la refaire)"
    REF_ARGS=(--ref "$REF")
fi
"$BIN/pf-detect" --source "$SOURCE" "${REF_ARGS[@]}" --cal "$CAL" --record "$RECORD" \
    --port "$PORT" --telemetry-port "$TELEMETRY_PORT" "${ARGS[@]}" &
DETECT=$!; PIDS+=("$DETECT")
echo "Tableau de bord : http://localhost:${HTTP_PORT}    Enregistrement : ${RECORD}    Ctrl-C pour arrêter"
code=0
wait "$DETECT" || code=$?
echo "pf-detect s'est arrêté (code $code). pf-fusion tourne encore ; Ctrl-C pour arrêter."
wait "$FUSION"
