#!/usr/bin/env bash
set -euo pipefail

ICI=$(dirname "$(readlink -f "$0")")
. "$ICI/commun.sh"
charger_config

if ! interface=$(choisir_interface); then
  echo "carte $PILOTE introuvable : branchez l'Alfa sur un port USB 3 (bleu), puis lancez diagnostic.sh" >&2
  exit 1
fi

if command -v nmcli >/dev/null 2>&1; then
  nmcli device set "$interface" managed no >/dev/null 2>&1 || true
fi
iw reg set "${REGULATION:-FR}" || true

if ! iw dev "$interface" info | grep -q "type monitor"; then
  ip link set "$interface" down
  iw dev "$interface" set type monitor
fi
ip link set "$interface" up
iw dev "$interface" set channel "${CANAL_DEPART:-6}"

if ! iw dev "$interface" info | grep -q "type monitor"; then
  echo "échec du mode moniteur sur $interface" >&2
  exit 1
fi
echo "$interface"
