#!/bin/sh
set -eu
cd "$(dirname "$0")"

REGLAGES="relais.env"
FICHIER_JETON="jeton.txt"
SERVEUR=""
NOM="SDR hackdrone"
ENTREE="hackdrone"
POSITION=""
AZIMUT=""
ALTITUDE=""
OPTIONS_RELAIS=""
JETON="${JETON:-}"

if [ -f "$REGLAGES" ]; then
  . "./$REGLAGES"
fi

aide() {
  cat <<'FIN'
Relais du logiciel SDR hackdrone vers la plateforme (écoute seule).

  ./relais-hackdrone.sh LATITUDE,LONGITUDE [options du nœud]

  LATITUDE,LONGITUDE   position de l'antenne, degrés décimaux avec un point : 48.81019,7.83826
                       (inutile si POSITION est rempli dans relais.env)

Options utiles, passées telles quelles au nœud :
  --azimut 90          visée d'une antenne directive, degrés depuis le nord
  --altitude 12        hauteur de l'antenne, mètres
  --nom "SDR toit"     nom affiché sur la carte
  --entree hackdrone:8001   tableau de bord pf-fusion sur un autre port
  --envoyer-wifi       envoie aussi les émetteurs par salves (pistes wifi)
  --verbeux            journal détaillé

  --preparer-jeton     demande le jeton s'il manque, le garde dans jeton.txt, puis s'arrête

Réglages : relais.env (SERVEUR, NOM, ENTREE, POSITION, AZIMUT, ALTITUDE, OPTIONS_RELAIS).
Jeton : variable JETON, sinon jeton.txt, sinon demandé une fois (saisie masquée).
FIN
}

echouer() {
  echo "$1" >&2
  exit 1
}

demander_jeton() {
  [ -t 0 ] || echouer "Jeton absent : lancer ce script dans un terminal, ou écrire le jeton dans $FICHIER_JETON."
  printf "Jeton de la plateforme (saisie masquée) : " >&2
  trap 'stty echo' EXIT INT TERM
  stty -echo
  IFS= read -r JETON
  stty echo
  trap - EXIT INT TERM
  printf "\n" >&2
  [ -n "$JETON" ] || echouer "Jeton vide."
  (umask 077 && printf "%s\n" "$JETON" > "$FICHIER_JETON")
  echo "Jeton gardé dans $FICHIER_JETON, lisible par vous seul. Ne pas le partager ni le committer." >&2
}

trouver_jeton() {
  if [ -n "$JETON" ]; then
    return
  fi
  if [ -s "$FICHIER_JETON" ]; then
    JETON="$(tr -d '[:space:]' < "$FICHIER_JETON")"
    return
  fi
  demander_jeton
}

case "${1:-}" in
  -h|--help) aide; exit 0 ;;
  --preparer-jeton) trouver_jeton; exit 0 ;;
  ""|-*) ;;
  *) POSITION="$1"; shift ;;
esac

[ -n "$SERVEUR" ] || echouer "SERVEUR est vide : le renseigner dans $REGLAGES (adresse de la plateforme, sans jeton)."
if [ -z "$POSITION" ]; then
  aide >&2
  echouer "Position de l'antenne manquante."
fi

trouver_jeton
export JETON

if [ -n "$AZIMUT" ]; then
  set -- --azimut "$AZIMUT" "$@"
fi
if [ -n "$ALTITUDE" ]; then
  set -- --altitude "$ALTITUDE" "$@"
fi
set -- --source externe --entree "$ENTREE" --position "$POSITION" --serveur "$SERVEUR" --nom "$NOM" $OPTIONS_RELAIS "$@"

if [ -x .venv/bin/python ]; then
  exec .venv/bin/python -m largebande.cli "$@"
fi
command -v uv >/dev/null 2>&1 || echouer "uv est introuvable : https://docs.astral.sh/uv/getting-started/installation/"
exec uv run --python 3.12 python -m largebande.cli "$@"
