#!/bin/sh
set -eu
cd "$(dirname "$0")"

DEPOT="${1:-}"
DOSSIER="relais-sdr"

if [ -z "$DEPOT" ] || [ ! -d "$DEPOT/passive-fusion" ]; then
  echo "usage : ./publier-dans-hackdrone.sh /chemin/du/depot/hackdrone (après ./construire-kit.sh)" >&2
  exit 1
fi
[ -d "dist/$DOSSIER" ] || { echo "dist/$DOSSIER est absent : lancer ./construire-kit.sh d'abord." >&2; exit 1; }

rsync -a --delete --exclude 'hackdrone/' --exclude '.venv' --exclude 'jeton.txt' --exclude 'journaux' \
  --exclude '.pytest_cache' --exclude '__pycache__' --exclude '.DS_Store' "dist/$DOSSIER/" "$DEPOT/$DOSSIER/"
cp kit/README-depot.md "$DEPOT/$DOSSIER/README.md"
echo "Relais copié dans $DEPOT/$DOSSIER ($(find "$DEPOT/$DOSSIER" -type f | wc -l | tr -d ' ') fichiers). Rien n'est committé."
