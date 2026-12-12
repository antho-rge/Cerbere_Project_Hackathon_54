#!/usr/bin/env bash
# Copy the radar code to the Raspberry Pi (~/radar/) with rsync.
# Usage: scripts/deploy_pi.sh [user@host]   (default: pi@radar-pi.local)
set -u

target="${1:-pi@radar-pi.local}"

case "$target" in
    -h|--help)
        echo "Usage : $0 [utilisateur@hôte]   (défaut : pi@radar-pi.local)"
        echo "Copie src/ tools/ scripts/ fixtures/ bundle/ pyproject.toml vers ~/radar/ sur la Pi."
        exit 0
        ;;
esac

repo_dir="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_dir" || { echo "ÉCHEC : dossier du dépôt introuvable ($repo_dir)" >&2; exit 1; }

if ! command -v rsync >/dev/null 2>&1; then
    echo "ÉCHEC : rsync absent sur ce PC." >&2
    exit 1
fi

items=()
for item in src tools scripts fixtures bundle pyproject.toml; do
    if [ -e "$item" ]; then
        items+=("$item")
    elif [ "$item" = "bundle" ]; then
        echo "AVERTISSEMENT : bundle/ absent (lancer scripts/pi_bundle.sh) ; la Pi aura besoin d'Internet pour pi_setup.sh." >&2
    else
        echo "AVERTISSEMENT : $item absent, ignoré." >&2
    fi
done

echo "Déploiement vers $target:~/radar/ : ${items[*]}"
# Trailing-slash-free sources so each directory lands as ~/radar/<name>.
# --exclude keeps Python caches out of the copy.
if rsync -az --delete --exclude '__pycache__/' --exclude '*.pyc' \
        "${items[@]}" "$target:radar/"; then
    echo "OK : code copié dans ~/radar/ sur $target"
    echo "Ensuite : ssh $target  puis  cd ~/radar && bash scripts/pi_setup.sh"
else
    rc=$?
    echo "ÉCHEC : rsync a rendu le code $rc (Pi joignable ? ssh $target)" >&2
    exit "$rc"
fi
