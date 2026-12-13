#!/usr/bin/env bash
set -euo pipefail

ICI=$(dirname "$(readlink -f "$0")")
. "$ICI/commun.sh"
charger_config
avertir_noyau

if [ -z "${SERVEUR:-}" ] || [ -z "${NODE_ID:-}" ]; then
  echo "SERVEUR et NODE_ID doivent être renseignés dans $CONFIG" >&2
  exit 1
fi

if [ "${DECHARGER_BTUSB:-oui}" = oui ]; then
  modprobe -r btusb 2>/dev/null || true
fi

interface=$("$ICI/mettre-en-moniteur.sh")

if [ -n "${JETON:-}" ]; then
  export NOEUD_JETON="$JETON"
fi

generales=(--serveur "$SERVEUR" --node-id "$NODE_ID" --nom "${NOM:-$NODE_ID}")
if [ -n "${TELEPHONE:-}" ]; then
  generales+=(--apparie "$TELEPHONE")
fi
if [ "${POSITION_FIXE:-non}" = oui ]; then
  generales+=(--position --lat "$LAT" --lon "$LON")
fi
if [ "${ANTENNE:-omni}" = directive ]; then
  generales+=(--antenne-directive --gain-dbi "${GAIN_DBI:-9}" --ouverture-deg "${OUVERTURE_DEG:-60}")
fi
if [ "${ECHO:-non}" = oui ]; then
  generales+=(--echo)
fi

moniteur=(moniteur --interface "$interface")
if [ -n "${CANAL_FIXE:-}" ]; then
  moniteur+=(--canal-fixe "$CANAL_FIXE")
fi
if [ -n "${CANAUX_24:-}" ]; then
  moniteur+=(--canaux-24 "$CANAUX_24")
fi
if [ -n "${CANAUX_5:-}" ]; then
  moniteur+=(--canaux-5 "$CANAUX_5")
fi
if [ -n "${CIBLE:-}" ]; then
  moniteur+=(--cible "$CIBLE")
fi
if [ "${BLE:-oui}" = oui ]; then
  moniteur+=(--avec-ble)
fi
if [ "${ENREGISTRE:-non}" = oui ]; then
  mkdir -p "$DONNEES"
  moniteur+=(--enregistre "$DONNEES/capture-$(date +%Y%m%d-%H%M%S).pcap")
fi

exec "$NOEUD/.venv/bin/noeud-rid" "${generales[@]}" "${moniteur[@]}"
