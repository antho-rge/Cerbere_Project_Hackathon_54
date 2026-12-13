#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

readonly ICI="$PWD"
readonly REGLAGES="relais.env"
readonly DOSSIER_JOURNAUX="$ICI/journaux"
readonly ATTENTE_ARRET_S=8
readonly PAQUET_UDP_REQUIS=65535
readonly SOURCES_CONNUES="rsa hackrf sim"

SERVEUR=""
NOM="SDR hackdrone"
POSITION=""
SOURCE_SDR="rsa"
CAPTURE_IQ=""
CADENCE_FFT_HZ=""
DOSSIER_HACKDRONE=""
PORT_TABLEAU="8000"
OPTIONS_HACKDRONE=""
if [[ -f "$REGLAGES" ]]; then
  . "./$REGLAGES"
fi

NOUVELLE_REFERENCE=0
PID_HACKDRONE=""
PID_RELAIS=""

aide() {
  cat <<'FIN'
Tout en un : lance hackdrone (détection SDR) et le relais vers la plateforme. Ctrl-C arrête les deux.

  ./demarrer.sh [--source rsa|hackrf|sim] [--iq] [--nouvelle-reference]

  --source              récepteur de hackdrone : rsa (RSA306B), hackrf, ou sim (démonstration sans récepteur)
  --iq                  capture aussi des échantillons I/Q de l'émetteur et les analyse (famille de signal)
  --nouvelle-reference  refait la référence de 30 s de hackdrone (aucun drone ni radiocommande allumé)

Tout le reste est dans relais.env : SERVEUR, NOM, POSITION (déjà remplie), AZIMUT, ALTITUDE,
SOURCE_SDR, CAPTURE_IQ, CADENCE_FFT_HZ, DOSSIER_HACKDRONE, PORT_TABLEAU, OPTIONS_HACKDRONE, OPTIONS_RELAIS.
Si hackdrone tourne déjà sur PORT_TABLEAU, seul le relais est lancé.
FIN
}

echouer() {
  echo "$1" >&2
  exit 1
}

lire_arguments() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      -h|--help) aide; exit 0 ;;
      --source) [[ $# -ge 2 ]] || echouer "--source attend rsa, hackrf ou sim."; SOURCE_SDR="$2"; shift ;;
      --iq) CAPTURE_IQ=1 ;;
      --nouvelle-reference) NOUVELLE_REFERENCE=1 ;;
      *) echouer "Option inconnue : $1 (voir ./demarrer.sh --help)" ;;
    esac
    shift
  done
}

verifier_reglages() {
  [[ -n "$SERVEUR" ]] || echouer "SERVEUR est vide dans $REGLAGES."
  [[ -n "$POSITION" ]] || echouer "POSITION est vide dans $REGLAGES (latitude,longitude de l'antenne)."
  [[ " $SOURCES_CONNUES " == *" $SOURCE_SDR "* ]] || echouer "Source inconnue : $SOURCE_SDR (attendu : $SOURCES_CONNUES)."
  command -v uv >/dev/null 2>&1 || echouer "uv est introuvable. Installation : curl -LsSf https://astral.sh/uv/install.sh | sh"
}

trouver_hackdrone() {
  local candidat
  for candidat in "$DOSSIER_HACKDRONE" "$ICI/../passive-fusion" "$ICI/../hackdrone/passive-fusion" \
    "$HOME/hackdrone/passive-fusion" "$ICI/hackdrone/passive-fusion"; do
    if [[ -n "$candidat" && -f "$candidat/scripts/run_live.sh" ]]; then
      (cd "$candidat" && pwd)
      return 0
    fi
  done
  return 1
}

tableau_repond() {
  (exec 3<>"/dev/tcp/127.0.0.1/$PORT_TABLEAU") 2>/dev/null
}

avertir_paquets_udp() {
  local taille
  [[ "$(uname)" == "Darwin" ]] || return 0
  taille="$(sysctl -n net.inet.udp.maxdgram 2>/dev/null || echo 0)"
  if [[ "$taille" -lt "$PAQUET_UDP_REQUIS" ]]; then
    echo "ATTENTION macOS : pf-detect s'arrêtera après sa référence (paquet UDP limité à $taille octets)."
    echo "  Remède, avant de relancer : sudo sysctl -w net.inet.udp.maxdgram=$PAQUET_UDP_REQUIS"
  fi
}

prefixer() {
  local etiquette="$1" ligne
  while IFS= read -r ligne || [[ -n "$ligne" ]]; do
    printf '%s %s\n' "$etiquette" "$ligne"
  done
}

lancer_hackdrone() {
  local dossier="$1" journal="$2" script="run_live.sh"
  local options=()
  if [[ "$SOURCE_SDR" == "sim" ]]; then
    script="demo_sim.sh"
    options=(--loop)
  else
    if [[ "$NOUVELLE_REFERENCE" -eq 1 ]]; then
      options+=(--new-ref)
    fi
    options+=($OPTIONS_HACKDRONE)
  fi
  (cd "$dossier" && exec env PF_SOURCE="$SOURCE_SDR" PF_HTTP_PORT="$PORT_TABLEAU" PF_IQ="$CAPTURE_IQ" PF_TELEMETRY_HZ="$CADENCE_FFT_HZ" PYTHONUNBUFFERED=1 \
    bash "scripts/$script" ${options[@]+"${options[@]}"}) > >(tee -a "$journal" | prefixer "[hackdrone]") 2>&1 &
  PID_HACKDRONE=$!
}

lancer_relais() {
  local journal="$1"
  "$ICI/relais-hackdrone.sh" --entree "hackdrone:$PORT_TABLEAU" > >(tee -a "$journal" | prefixer "[relais]   ") 2>&1 &
  PID_RELAIS=$!
}

est_vivant() {
  [[ -n "$1" ]] && kill -0 "$1" 2>/dev/null
}

arreter() {
  local code="$1" pid limite
  trap - INT TERM
  echo
  echo "Arrêt de hackdrone et du relais…"
  for pid in "$PID_RELAIS" "$PID_HACKDRONE"; do
    if est_vivant "$pid"; then kill -TERM "$pid" 2>/dev/null || true; fi
  done
  limite=$((SECONDS + ATTENTE_ARRET_S))
  while ((SECONDS < limite)) && { est_vivant "$PID_RELAIS" || est_vivant "$PID_HACKDRONE"; }; do
    sleep 0.2
  done
  for pid in "$PID_RELAIS" "$PID_HACKDRONE"; do
    if est_vivant "$pid"; then kill -KILL "$pid" 2>/dev/null || true; fi
  done
  exit "$code"
}

code_de_sortie() {
  local code=0
  wait "$1" 2>/dev/null || code=$?
  echo "$code"
}

surveiller() {
  while true; do
    if [[ -n "$PID_HACKDRONE" ]] && ! est_vivant "$PID_HACKDRONE"; then
      echo "hackdrone s'est arrêté (code $(code_de_sortie "$PID_HACKDRONE")). Voir les lignes [hackdrone] ci-dessus et $DOSSIER_JOURNAUX."
      arreter 1
    fi
    if ! est_vivant "$PID_RELAIS"; then
      echo "Le relais s'est arrêté (code $(code_de_sortie "$PID_RELAIS")). Voir les lignes [relais] ci-dessus et $DOSSIER_JOURNAUX."
      arreter 1
    fi
    sleep 1
  done
}

lire_arguments "$@"
verifier_reglages
"$ICI/relais-hackdrone.sh" --preparer-jeton
uv sync --python 3.12 -q || echouer "Installation de l'environnement du relais impossible (pas de réseau ?)."

mkdir -p "$DOSSIER_JOURNAUX"
horodatage="$(date +%Y%m%d-%H%M%S)"
journal_hackdrone="$DOSSIER_JOURNAUX/hackdrone-$horodatage.log"
journal_relais="$DOSSIER_JOURNAUX/relais-$horodatage.log"

echo "============================================================"
echo " Plateforme : $SERVEUR"
echo " Poste      : « $NOM » à $POSITION"
echo " Tableau de bord hackdrone : http://localhost:$PORT_TABLEAU"
echo " Journaux   : $DOSSIER_JOURNAUX"

trap 'arreter 0' INT TERM

if tableau_repond; then
  echo " hackdrone  : déjà lancé sur le port $PORT_TABLEAU, seul le relais démarre"
  echo "============================================================"
else
  dossier_hackdrone="$(trouver_hackdrone)" || echouer "Dépôt hackdrone introuvable : renseigner DOSSIER_HACKDRONE dans $REGLAGES (dossier passive-fusion)."
  echo " hackdrone  : $dossier_hackdrone, source $SOURCE_SDR, capture I/Q $([[ -n "$CAPTURE_IQ" ]] && echo activée || echo désactivée)"
  echo "============================================================"
  if [[ "$SOURCE_SDR" != "sim" ]]; then
    echo "Si hackdrone apprend sa référence (30 s) : AUCUN drone ni radiocommande allumé pendant ce temps."
  fi
  avertir_paquets_udp
  lancer_hackdrone "$dossier_hackdrone" "$journal_hackdrone"
fi
lancer_relais "$journal_relais"
echo "Ctrl-C pour tout arrêter."
surveiller
