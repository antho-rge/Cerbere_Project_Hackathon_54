#!/usr/bin/env bash
set -euo pipefail
DEPOT=${1:?chemin du dépôt RUB-SysSec/DroneSecurity}
ICI=$(cd "$(dirname "$0")" && pwd)
RACINE=$(dirname "$ICI")
PYTHON=${PYTHON:-$RACINE/.venv/bin/python}
TRAVAIL=$(mktemp -d)
decoder() {
  MPLBACKEND=Agg PYTHONPATH=$ICI/cales "$PYTHON" "$DEPOT/src/droneid_receiver_offline.py" -i "$1" -s "$2" 2>&1 | grep -E "^Decoder:|^Frame detection" | tr '\n' ' '
}
degrader() {
  local nom=$1 source=$2 debit=$3
  shift 3
  "$PYTHON" -m droneid_outils degrader "$DEPOT/samples/$source" "$TRAVAIL/$nom" --debit-cible "$debit" "$@" > /dev/null
  echo "$nom | $(decoder "$TRAVAIL/$nom" "$debit")"
}
echo "mini2_sm 50 Méch/s d'origine | $(decoder "$DEPOT/samples/mini2_sm" 50e6)"
degrader hackrf_20M_8bits mini2_sm 20e6 --decalage 9619140 --bits 8 --crete-dbfs -6
degrader hackrf_20M_8bits_rafale_a_-30dBFS mini2_sm 20e6 --decalage 9619140 --bits 8 --crete-dbfs -30
degrader hackrf_20M_8bits_rafale_a_-40dBFS mini2_sm 20e6 --decalage 9619140 --bits 8 --crete-dbfs -40
degrader hackrf_20M_8bits_snr20 mini2_sm 20e6 --decalage 9619140 --snr 20 --bits 8 --crete-dbfs -6
degrader hackrf_20M_8bits_snr15 mini2_sm 20e6 --decalage 9619140 --snr 15 --bits 8 --crete-dbfs -6
degrader hackrf_20M_8bits_desaccord_4MHz mini2_sm 20e6 --decalage 5619140 --bits 8 --crete-dbfs -6
degrader hackrf_20M_8bits_desaccord_5MHz mini2_sm 20e6 --decalage 4619140 --bits 8 --crete-dbfs -6
degrader rsa306b_28M_14bits mini2_sm 28e6 --decalage 9619140 --bits 14 --crete-dbfs -6
echo "mavic_air_2 50 Méch/s d'origine | $(decoder "$DEPOT/samples/mavic_air_2" 50e6)"
degrader mavic_hackrf_20M_8bits mavic_air_2 20e6 --decalage -12463379 --bits 8 --crete-dbfs -6
rm -rf "$TRAVAIL"
