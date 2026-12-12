#!/usr/bin/env bash
# Build bundle/ on the PC (network required, no sudo): offline fallback for the Pi.
#   - bundle/rtl-sdr-blog-master.tar.gz : RTL-SDR Blog V4 driver sources
#   - bundle/wheels/                    : numpy wheels for aarch64, CPython 3.11 and 3.13
#   - bundle/MANIFEST.txt               : files, sizes, SHA-256
# Idempotent: files already present and valid are kept (FORCE=1 re-downloads).
# A failed download is reported and the script goes on (exit code 0).
set -u

repo_dir="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bundle_dir="${RADAR_BUNDLE_DIR:-$repo_dir/bundle}"
wheels_dir="$bundle_dir/wheels"
driver_url="https://github.com/rtlsdrblog/rtl-sdr-blog/archive/refs/heads/master.tar.gz"
driver_file="$bundle_dir/rtl-sdr-blog-master.tar.gz"
python_versions=(3.11 3.13)
force="${FORCE:-0}"

failures=0
ok() { echo "OK     : $*"; }
fail() { echo "ÉCHEC  : $*" >&2; failures=$((failures + 1)); }

mkdir -p "$wheels_dir" || { echo "ÉCHEC  : impossible de créer $wheels_dir" >&2; exit 1; }

# 1. Driver source archive.
if [ "$force" != "1" ] && [ -s "$driver_file" ] && tar -tzf "$driver_file" >/dev/null 2>&1; then
    ok "archive du pilote déjà présente ($(basename "$driver_file"))"
else
    tmp="$driver_file.part"
    rm -f "$tmp"
    if command -v curl >/dev/null 2>&1; then
        curl -fL --retry 3 --connect-timeout 20 -o "$tmp" "$driver_url"
    elif command -v wget >/dev/null 2>&1; then
        wget -O "$tmp" "$driver_url"
    else
        false
    fi
    rc=$?
    if [ "$rc" -eq 0 ] && tar -tzf "$tmp" >/dev/null 2>&1; then
        mv -f "$tmp" "$driver_file"
        ok "archive du pilote téléchargée ($(basename "$driver_file"))"
    else
        rm -f "$tmp"
        fail "téléchargement de l'archive du pilote ($driver_url)"
    fi
fi

# 2. numpy wheels for the Pi (aarch64).
pip_download() {
    local pyver="$1"
    local args=(download numpy --only-binary=:all:
        --platform manylinux2014_aarch64 --platform manylinux_2_28_aarch64
        --python-version "$pyver" -d "$wheels_dir")
    if command -v uv >/dev/null 2>&1; then
        uv run --no-project --with pip python -m pip "${args[@]}"
    else
        python3 -m pip "${args[@]}"
    fi
}

for pyver in "${python_versions[@]}"; do
    tag="cp${pyver/./}"
    if [ "$force" != "1" ] && compgen -G "$wheels_dir/numpy-*-$tag-*aarch64.whl" >/dev/null; then
        ok "roue numpy $tag aarch64 déjà présente"
        continue
    fi
    if pip_download "$pyver" && compgen -G "$wheels_dir/numpy-*-$tag-*aarch64.whl" >/dev/null; then
        ok "roue numpy $tag aarch64 téléchargée"
    else
        fail "téléchargement de la roue numpy pour Python $pyver (aarch64)"
    fi
done

# 3. Manifest (always rewritten so it matches the directory content).
manifest="$bundle_dir/MANIFEST.txt"
if {
    echo "# bundle radar — généré le $(date -u +%Y-%m-%dT%H:%M:%SZ) par scripts/pi_bundle.sh"
    echo "# taille_octets  sha256  chemin"
    (cd "$bundle_dir" && find . -type f ! -name MANIFEST.txt ! -name '*.part' -print | LC_ALL=C sort) |
        while IFS= read -r f; do
            path="${f#./}"
            size="$(stat -c %s "$bundle_dir/$path")"
            sum="$(sha256sum "$bundle_dir/$path" | cut -d' ' -f1)"
            printf '%s  %s  %s\n' "$size" "$sum" "$path"
        done
} > "$manifest"; then
    ok "manifeste écrit ($manifest)"
else
    fail "écriture du manifeste"
fi

if [ "$failures" -gt 0 ]; then
    echo "AVERTISSEMENT : $failures étape(s) en échec ; bundle/ incomplet (réseau ?). Relancer plus tard." >&2
else
    echo "Bundle complet : $bundle_dir"
fi
exit 0
