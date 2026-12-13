#!/bin/sh
set -eu
cd "$(dirname "$0")"

SERVEUR="${1:-}"
POSITION="${2:-}"
DEPOT_HACKDRONE="${3:-}"
SORTIE="dist"
NOM_KIT="relais-sdr"
KIT="$SORTIE/$NOM_KIT"
ARCHIVE="$SORTIE/$NOM_KIT.zip"
TESTS_DU_KIT="conftest.py test_hackdrone.py test_hackdrone_enrichi.py test_externe.py test_position.py test_acces.py"
PARTIES_HACKDRONE="src scripts pyproject.toml uv.lock README.md docs/RUNBOOK.md docs/INSTALL.md"
FORME_POSITION='^-?[0-9]+\.[0-9]+,-?[0-9]+\.[0-9]+$'

echouer() {
  echo "$1" >&2
  exit 1
}

[ -n "$SERVEUR" ] && [ -n "$POSITION" ] || echouer "usage : ./construire-kit.sh https://hote-de-la-plateforme LATITUDE,LONGITUDE [dépôt hackdrone à joindre]"
case "$SERVEUR" in
  *jeton=*) echouer "Adresse refusée : elle contient un jeton, qui ne doit pas entrer dans le kit." ;;
esac
echo "$POSITION" | grep -Eq "$FORME_POSITION" || echouer "Position illisible : $POSITION (attendu 48.81019,7.83826)."
if [ -n "$DEPOT_HACKDRONE" ] && [ ! -f "$DEPOT_HACKDRONE/passive-fusion/scripts/run_live.sh" ]; then
  echouer "Dépôt hackdrone illisible : $DEPOT_HACKDRONE/passive-fusion/scripts/run_live.sh est absent."
fi

rm -rf "$KIT" "$ARCHIVE"
mkdir -p "$KIT/tests"

cp -R largebande "$KIT/largebande"
cp -R tests/donnees "$KIT/tests/donnees"
for fichier in $TESTS_DU_KIT; do
  cp "tests/$fichier" "$KIT/tests/$fichier"
done
cp pyproject.toml demarrer.sh relais-hackdrone.sh faux_pf_fusion.py "$KIT/"
for notice in LISEZMOI.md PROMPT-CLAUDE.md; do
  sed -e "s|{{SERVEUR}}|$SERVEUR|g" -e "s|{{POSITION}}|$POSITION|g" "kit/$notice" > "$KIT/$notice"
done
cp "$KIT/PROMPT-CLAUDE.md" "$SORTIE/PROMPT-CLAUDE.md"
cp kit/gitignore "$KIT/.gitignore"
sed -e "s|^SERVEUR=.*|SERVEUR=\"$SERVEUR\"|" -e "s|^POSITION=.*|POSITION=\"$POSITION\"|" relais.exemple.env > "$KIT/relais.env"
chmod +x "$KIT/demarrer.sh" "$KIT/relais-hackdrone.sh"

if [ -n "$DEPOT_HACKDRONE" ]; then
  mkdir -p "$KIT/hackdrone/passive-fusion/docs"
  for partie in $PARTIES_HACKDRONE; do
    cp -R "$DEPOT_HACKDRONE/passive-fusion/$partie" "$KIT/hackdrone/passive-fusion/$partie"
  done
fi
find "$KIT" \( -name __pycache__ -o -name .venv -o -name node_modules \) -type d -prune -exec rm -rf {} +

(cd "$SORTIE" && zip -qr "$NOM_KIT.zip" "$NOM_KIT")
echo "Kit : $ARCHIVE ($(wc -c < "$ARCHIVE" | tr -d ' ') octets, $(find "$KIT" -type f | wc -l | tr -d ' ') fichiers)"
