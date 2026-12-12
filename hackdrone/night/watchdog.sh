#!/usr/bin/env bash
# Night watchdog: resumes Claude agents (supervisor, orchestrators, workers) after a usage-limit stop.
# Pure shell, so it keeps running while every Claude session is rate-limited.
# Run inside a Herdr pane:  bash /home/nathan/hackdrone/night/watchdog.sh
set -u
DIR=/home/nathan/hackdrone/night
STATE=$DIR/state; mkdir -p "$STATE"
LOG=$DIR/watchdog.log
REPOS=(/home/nathan/hackdrone/passive-fusion /home/nathan/hackdrone/radar)
INTERVAL=${WATCHDOG_INTERVAL:-90}
GRACE=${WATCHDOG_GRACE:-120}          # seconds after the announced reset before resuming
ERR_DELAY=${WATCHDOG_ERR_DELAY:-300}  # idle on an API error for this long -> nudge
MAX_PER_HOUR=4

log() { printf '%s %s\n' "$(date '+%F %T')" "$*" | tee -a "$LOG"; }

targets() {
  echo supervisor
  herdr agent list | jq -r '.result.agents[] | .name // empty' | grep -E '^orch-' || true
  for r in "${REPOS[@]}"; do
    [[ -f $r/.claude/orchestra/workers.tsv ]] && cut -f1 "$r/.claude/orchestra/workers.tsv"
  done
}

# Transcript text above the input box (drops the bottom box so the placeholder is ignored).
transcript() {
  herdr agent read "$1" --source recent-unwrapped --lines 60 2>/dev/null |
    awk '{a[NR]=$0} END{n=NR; c=0; for(i=n;i>0;i--) if (a[i] ~ /^[[:space:]]*─{10,}/) {c++; if (c==2) {n=i-1; break}} for(i=1;i<=n;i++) print a[i]}'
}

# Epoch of "resets 3:10am (Europe/Paris)" / "resets 7am" / "resets Dec 14, 3am".
reset_epoch() {
  local s now e
  s=$(grep -oE 'resets [^(·]+' <<<"$1" | tail -1 | sed -E 's/^resets //; s/,//g; s/[[:space:]]+$//')
  [[ -z $s ]] && return 1
  now=$(date +%s)
  e=$(TZ=Europe/Paris date -d "$s" +%s 2>/dev/null) || return 1
  (( e < now - 7200 )) && e=$((e + 86400))
  echo "$e"
}

recent_count() { # resumes sent to $1 in the last hour
  local f=$STATE/$1.sent now; now=$(date +%s)
  [[ -f $f ]] || { echo 0; return; }
  awk -v n="$now" '$1 > n - 3600' "$f" | wc -l
}

msg_for() {
  case $1 in
    supervisor) echo "[watchdog] La limite d'usage Claude est réinitialisée. Reprends ta mission de superviseur de nuit : relis /home/nathan/hackdrone/night/SUPERVISOR.md, vérifie l'état des orchestrateurs (herdr agent list, boards dans */.claude/orchestra/board.md) et ré-arme tes attentes en arrière-plan." ;;
    orch-*) echo "[watchdog] La limite d'usage Claude est réinitialisée (tu as été coupé). Le watchdog relance aussi tes workers automatiquement : ne leur renvoie PAS de message de reprise. Relis ton board, lance worker.sh list, ré-arme en arrière-plan un worker.sh wait pour chaque worker vivant, traite les rapports en attente, puis continue le plan (relis /home/nathan/hackdrone/night/ORCHESTRATOR.md si besoin)." ;;
    *) echo "[watchdog] La limite d'usage Claude est réinitialisée (tu as été coupé en plein travail). Reprends ton brief exactement où tu t'es arrêté : vérifie git status et git log, finis le travail, et termine par les lignes STATUS / SUMMARY / FILES / TESTS." ;;
  esac
}

log "watchdog started (interval ${INTERVAL}s)"
while true; do
  now=$(date +%s)
  for a in $(targets | sort -u); do
    info=$(herdr agent get "$a" 2>/dev/null) || continue
    st=$(jq -r '.result.agent.agent_status' <<<"$info")
    [[ $st == idle || $st == done ]] || { rm -f "$STATE/$a.err"; continue; }
    tx=$(transcript "$a")
    # Only the part after the last user prompt line ("❯ text") counts.
    tail_tx=$(awk '/^❯ [^[:space:]]/{buf=""} {buf=buf $0 "\n"} END{printf "%s", buf}' <<<"$tx")
    lim=$(tail -15 <<<"$tail_tx" | grep -E "(hit your .*limit.*· resets|Usage limit reached.*resets) [0-9]" | tail -1)
    if [[ -n $lim ]]; then
      e=$(reset_epoch "$lim") || { log "$a: limit message without parsable reset time"; continue; }
      if (( now >= e + GRACE )); then
        if (( $(recent_count "$a") >= MAX_PER_HOUR )); then log "$a: resume cap reached, skipping"; continue; fi
        log "$a: limit reset passed ($(date -d @"$e" +%H:%M)), resuming"
        herdr agent prompt "$a" "$(msg_for "$a")" >/dev/null 2>&1 && echo "$now" >>"$STATE/$a.sent" || log "$a: prompt failed"
      else
        [[ -f $STATE/$a.wait ]] && [[ $(cat "$STATE/$a.wait") == "$e" ]] || { echo "$e" >"$STATE/$a.wait"; log "$a: limited, will resume after $(date -d @"$((e + GRACE))" +%H:%M)"; }
      fi
    elif grep -qE "API Error|Overloaded|overloaded_error|Request timed out|Connection error" <<<"$(tail -8 <<<"$tail_tx")"; then
      if [[ ! -f $STATE/$a.err ]]; then echo "$now" >"$STATE/$a.err"; log "$a: idle on API error, will nudge in ${ERR_DELAY}s"; continue; fi
      if (( now - $(cat "$STATE/$a.err") >= ERR_DELAY )) && (( $(recent_count "$a") < MAX_PER_HOUR )); then
        log "$a: nudging after API error"
        herdr agent prompt "$a" "[watchdog] Ton dernier tour s'est arrêté sur une erreur API. Reprends où tu t'es arrêté." >/dev/null 2>&1 && echo "$now" >>"$STATE/$a.sent"
        rm -f "$STATE/$a.err"
      fi
    else
      rm -f "$STATE/$a.err"
    fi
  done
  sleep "$INTERVAL"
done
