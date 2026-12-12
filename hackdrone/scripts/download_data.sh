#!/usr/bin/env bash
# Download ~15 GB of curated drone-detection data (optical + RF) from Hugging Face mirrors.
# Re-runnable: hf download skips files already present.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RAW="$ROOT/data/raw"
mkdir -p "$RAW"
exec 9>"$RAW/.download.lock"
flock -n 9 || { echo "download_data.sh is already running - not starting a second copy"; exit 1; }
log(){ echo "[$(date +%H:%M:%S)] $*"; }
dl(){ # repo  dest  [include patterns...]
  local repo=$1 dest=$2; shift 2
  local inc=(); for p in "$@"; do inc+=(--include "$p"); done
  log "START $repo -> $dest"
  for try in 1 2 3; do
    if hf download "$repo" --repo-type dataset --local-dir "$RAW/$dest" "${inc[@]}" >/dev/null; then log "DONE  $repo"; return 0; fi
    log "RETRY $repo ($try)"; sleep 10
  done
  log "FAIL  $repo"
}

# ---------- RF (small first) ----------
# RFUAV: subset of pre-rendered spectrogram images (37 drones, ~30 train + 10 valid per class, ~2 GB
# of the full ~20 GB; list in scripts/rfuav_files.txt) + baseline weights trained on them
mapfile -t RFUAV_FILES < "$ROOT/scripts/rfuav_files.txt"
log "START kitofrank/RFUAV -> rfuav (${#RFUAV_FILES[@]} files)"
for try in 1 2 3; do
  if hf download kitofrank/RFUAV "${RFUAV_FILES[@]}" --repo-type dataset --local-dir "$RAW/rfuav" >/dev/null; then log "DONE  kitofrank/RFUAV"; break; fi
  log "RETRY kitofrank/RFUAV ($try)"; sleep 10
done

# DroneRF: segments 0-2 of background / AR / Bebop / Phantom, low+high band (~2.3 GB of 43 GB)
dl Goorm-AI-04/DroneRF dronerf \
   "Background RF activites/RF Data_00000_H1/00000H_[0-2].csv" "Background RF activites/RF Data_00000_L1/00000L_[0-2].csv" \
   "AR drone/RF Data_10100_H/10100H_[0-2].csv"   "AR drone/RF Data_10100_L/10100L_[0-2].csv" \
   "Bepop drone/RF Data_10000_H/10000H_[0-2].csv" "Bepop drone/RF Data_10000_L/10000L_[0-2].csv" \
   "Phantom drone/RF Data_11000_H/11000H_[0-2].csv" "Phantom drone/RF Data_11000_L/11000L_[0-2].csv"

# ---------- Optical ----------
# Drone vs bird/airplane/helicopter (synthetic, ~0.4 GB) - hard negatives
dl athkot/drone-vs-bird-synthetic-10k drone_vs_bird
# DUT Anti-UAV: skipped - already in ~/code/drone-detect/data/raw/dut_det (+ dut_track, halmstad)
# Seraphim: 83k images merged from 23 drone datasets, YOLO format, 640x640 (~9.1 GB)
dl lgrzybowski/seraphim-drone-detection-dataset seraphim

log "ALL DOWNLOADS FINISHED"; du -sh "$RAW"/* 
