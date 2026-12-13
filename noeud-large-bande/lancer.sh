#!/bin/sh
set -eu
cd "$(dirname "$0")"
CONFIG="${CONFIG:-poste.toml}"

lancer() {
  if [ -x .venv/bin/python ]; then
    .venv/bin/python "$@"
  elif command -v uv >/dev/null 2>&1; then
    uv run --python 3.12 python "$@"
  else
    echo "uv est introuvable : voir https://docs.astral.sh/uv/getting-started/installation/" >&2
    exit 1
  fi
}

if [ ! -f "$CONFIG" ]; then
  lancer -m largebande.poste "$CONFIG"
fi
lancer -m largebande.cli --config "$CONFIG" --ouvrir-carte "$@"
