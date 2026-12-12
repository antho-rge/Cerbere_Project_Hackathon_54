#!/usr/bin/env bash
# Set up the Raspberry Pi for the radar (run ON THE PI, from ~/radar; uses sudo).
# Supports Raspberry Pi OS / Debian 12 (Bookworm) and 13 (Trixie).
#
# What it does:
#   1. apt: hackrf, python3-numpy, chrony, and the Debian rtl-sdr package unless
#      a self-built driver is already installed in /usr/local.
#   2. RTL-SDR Blog V4 driver. The check looks at the librtlsdr that `rtl_sdr`
#      REALLY loads (ldd), not at ldconfig's cache. If it lacks V4 support
#      (normal on Debian 12; Debian 13's package may already have it, then
#      nothing is built), the Debian packages rtl-sdr / librtlsdr0 /
#      librtlsdr2 / librtlsdr-dev are purged FIRST (otherwise their library,
#      listed before /usr/local/lib by ld.so, shadows the new one), hackrf is
#      reinstalled if the purge took it away, rtl-sdr-blog is built from
#      bundle/ (or downloaded) and installed in /usr/local, then ldconfig,
#      hash -r, and we check that `command -v rtl_sdr` is
#      /usr/local/bin/rtl_sdr and that its librtlsdr contains "Blog V4".
#   3. Blacklists the DVB-T kernel driver.  4. numpy.  5. Summary + hardware checks.
# Every step prints OK or ÉCHEC and the script goes on; a summary is printed at the end.
#
# Manual check afterwards (dongle plugged in):
#   command -v rtl_sdr                       -> /usr/local/bin/rtl_sdr (if built)
#   ldd "$(command -v rtl_sdr)" | grep librtlsdr
#   rtl_test -t                              -> must print "RTL-SDR Blog V4 Detected"
#
# Tests source this file (functions only, main is not run) with SUDO= and fake
# apt-get/dpkg-query/ldd/... on PATH.
set -u

repo_dir="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bundle_dir="$repo_dir/bundle"
wheels_dir="$bundle_dir/wheels"
driver_archive="$bundle_dir/rtl-sdr-blog-master.tar.gz"
driver_url="https://github.com/rtlsdrblog/rtl-sdr-blog/archive/refs/heads/master.tar.gz"
# Where rtl-sdr-blog's `make install` puts rtl_sdr (overridable for tests).
local_bin="${PI_SETUP_LOCAL_BIN:-/usr/local/bin}"
debian_rtlsdr_pkgs=(rtl-sdr librtlsdr0 librtlsdr2 librtlsdr-dev)

# SUDO unset: "sudo" unless already root. SUDO= (empty) runs commands directly.
if [ -z "${SUDO+x}" ]; then
    if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi
fi
as_root() {
    if [ -n "$SUDO" ]; then "$SUDO" "$@"; else "$@"; fi
}
apt_get() { as_root env DEBIAN_FRONTEND=noninteractive apt-get "$@"; }

results=()
step_ok() { echo "OK     : $1"; results+=("OK     : $1"); }
step_fail() { echo "ÉCHEC  : $1" >&2; results+=("ÉCHEC  : $1"); }
section() { echo; echo "=== $* ==="; }

# --- RTL-SDR driver helpers -------------------------------------------------
# Path of the librtlsdr that `rtl_sdr` really loads (empty if none / not found).
rtl_sdr_lib() {
    local bin lib
    bin="$(command -v rtl_sdr)" || return 1
    lib="$(ldd "$bin" 2>/dev/null | awk '/librtlsdr/{print $3; exit}')"
    case "$lib" in /*) echo "$lib" ;; *) return 1 ;; esac
}

lib_has_v4() {
    local lib="${1:-}"
    [ -n "$lib" ] && [ -r "$lib" ] || return 1
    # grep -a as fallback: binutils (strings) is not installed on Raspberry Pi OS Lite.
    if command -v strings >/dev/null 2>&1; then
        strings "$lib" | grep -q "Blog V4"
    else
        grep -qa "Blog V4" "$lib"
    fi
}

has_v4_driver() {
    hash -r
    lib_has_v4 "$(rtl_sdr_lib)"
}

# True when rtl_sdr is the self-built one AND its library supports the V4.
v4_driver_installed_ok() {
    hash -r
    [ "$(command -v rtl_sdr)" = "$local_bin/rtl_sdr" ] && has_v4_driver
}

installed_debian_rtlsdr_pkgs() {
    local p
    for p in "${debian_rtlsdr_pkgs[@]}"; do
        if dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "install ok installed"; then
            echo "$p"
        fi
    done
}

purge_debian_rtlsdr() {
    local pkgs
    mapfile -t pkgs < <(installed_debian_rtlsdr_pkgs)
    if [ "${#pkgs[@]}" -eq 0 ]; then
        echo "aucun paquet Debian rtl-sdr/librtlsdr installé"
        return 0
    fi
    echo "purge des paquets Debian : ${pkgs[*]}"
    apt_get purge -y "${pkgs[@]}"
}

build_v4_driver() {
    local work src
    if ! apt_get install -y cmake build-essential libusb-1.0-0-dev pkg-config; then
        echo "outils de compilation non installés" >&2
        return 1
    fi
    work="$(mktemp -d)" || return 1
    if [ -s "$driver_archive" ]; then
        cp "$driver_archive" "$work/driver.tar.gz" || return 1
    else
        echo "bundle/ sans archive du pilote : téléchargement depuis $driver_url" >&2
        curl -fL --retry 3 -o "$work/driver.tar.gz" "$driver_url" || return 1
    fi
    tar -xzf "$work/driver.tar.gz" -C "$work" || return 1
    src="$(find "$work" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
    [ -n "$src" ] || return 1
    mkdir -p "$src/build" &&
        (cd "$src/build" &&
            cmake .. -DINSTALL_UDEV_RULES=ON -DDETACH_KERNEL_DRIVER=ON &&
            make -j"$(nproc)" &&
            as_root make install) || return 1
    rm -rf "$work"
}

# Step 2 as a whole; each sub-step reports OK / ÉCHEC and the next one still runs.
setup_v4_driver() {
    if has_v4_driver; then
        step_ok "librtlsdr chargée par $(command -v rtl_sdr) gère déjà le V4 ($(rtl_sdr_lib)) : rien à compiler"
        return 0
    fi
    echo "librtlsdr chargée par rtl_sdr ne gère pas le V4 (normal sur Debian 12) : compilation de rtl-sdr-blog."

    if purge_debian_rtlsdr; then
        step_ok "purge des paquets Debian rtl-sdr/librtlsdr*"
    else
        step_fail "purge des paquets Debian rtl-sdr/librtlsdr* (l'ancienne bibliothèque risque de masquer la nouvelle)"
    fi

    hash -r
    if command -v hackrf_transfer >/dev/null 2>&1; then
        step_ok "hackrf_transfer toujours présent après la purge"
    elif apt_get install -y hackrf && hash -r && command -v hackrf_transfer >/dev/null 2>&1; then
        step_ok "hackrf réinstallé après la purge"
    else
        step_fail "hackrf_transfer absent après la purge (apt-get install hackrf)"
    fi

    if build_v4_driver; then
        step_ok "rtl-sdr-blog compilé et installé"
    else
        step_fail "compilation/installation de rtl-sdr-blog (depuis bundle/ ou Internet)"
    fi

    if as_root ldconfig; then
        step_ok "ldconfig"
    else
        step_fail "ldconfig"
    fi
    hash -r

    if v4_driver_installed_ok; then
        step_ok "rtl_sdr = $local_bin/rtl_sdr, bibliothèque $(rtl_sdr_lib) avec « Blog V4 »"
        return 0
    fi
    step_fail "pilote V4 : rtl_sdr=$(command -v rtl_sdr || echo absent), librtlsdr=$(rtl_sdr_lib || echo introuvable) (attendu $local_bin/rtl_sdr + « Blog V4 »)"
    if ! command -v rtl_sdr >/dev/null 2>&1; then
        echo "plus aucun rtl_sdr : réinstallation du paquet Debian (sans V4) en secours"
        if apt_get install -y rtl-sdr; then
            hash -r
            step_ok "paquet Debian rtl-sdr réinstallé en secours (V4 NON géré)"
        else
            step_fail "réinstallation de secours du paquet Debian rtl-sdr"
        fi
    fi
    return 1
}

main() {
# --- Distribution ----------------------------------------------------------
os_id="inconnu"
os_version="?"
os_codename="?"
if [ -r /etc/os-release ]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    os_id="${ID:-inconnu}"
    os_version="${VERSION_ID:-?}"
    os_codename="${VERSION_CODENAME:-?}"
fi
section "Système : $os_id $os_version ($os_codename), $(uname -m)"
case "$os_version" in
    12|13) ;;
    *) echo "AVERTISSEMENT : version non testée (prévu : Debian 12 Bookworm ou 13 Trixie) ; on continue." >&2 ;;
esac

# --- 1. Packages -------------------------------------------------------------
section "1. Paquets (hackrf, rtl-sdr, python3-numpy, chrony)"
if as_root apt-get update; then
    step_ok "apt-get update"
else
    step_fail "apt-get update (pas d'Internet ? on tente l'installation avec le cache)"
fi
pkgs=(hackrf python3-numpy chrony)
if [ -x "$local_bin/rtl_sdr" ]; then
    # Re-run after a successful build: do NOT bring back the Debian librtlsdr.
    echo "$local_bin/rtl_sdr existe (pilote compilé) : paquet Debian rtl-sdr non installé."
else
    pkgs+=(rtl-sdr)
fi
if apt_get install -y "${pkgs[@]}"; then
    step_ok "installation ${pkgs[*]}"
else
    step_fail "installation ${pkgs[*]}"
fi
hash -r

# --- 2. RTL-SDR Blog V4 driver ---------------------------------------------
section "2. Pilote RTL-SDR Blog V4"
setup_v4_driver || true

# --- 3. Blacklist the DVB-T kernel driver ------------------------------------
section "3. Liste noire du pilote TV dvb_usb_rtl28xxu"
if echo "blacklist dvb_usb_rtl28xxu" | as_root tee /etc/modprobe.d/blacklist-rtlsdr.conf >/dev/null; then
    step_ok "/etc/modprobe.d/blacklist-rtlsdr.conf écrit"
else
    step_fail "écriture de /etc/modprobe.d/blacklist-rtlsdr.conf"
fi
if lsmod 2>/dev/null | grep -q '^dvb_usb_rtl28xxu'; then
    if as_root modprobe -r dvb_usb_rtl28xxu; then
        step_ok "module dvb_usb_rtl28xxu déchargé"
    else
        step_fail "déchargement de dvb_usb_rtl28xxu (débrancher/rebrancher le RTL-SDR ou redémarrer)"
    fi
else
    step_ok "module dvb_usb_rtl28xxu non chargé"
fi

# --- 4. numpy ----------------------------------------------------------------
section "4. numpy pour python3"
if python3 -c "import numpy" 2>/dev/null; then
    step_ok "numpy déjà disponible ($(python3 -c 'import numpy; print(numpy.__version__)'))"
else
    if ! python3 -m pip --version >/dev/null 2>&1; then
        as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y python3-pip || true
    fi
    if python3 -m pip --version >/dev/null 2>&1 &&
            python3 -m pip install --user --no-index --find-links "$wheels_dir" \
                --break-system-packages numpy &&
            python3 -c "import numpy" 2>/dev/null; then
        step_ok "numpy installé depuis bundle/wheels"
    else
        # Last resort without pip: a wheel is a zip, unpack it into the user site-packages.
        pytag="cp$(python3 -c 'import sys; print(f"{sys.version_info[0]}{sys.version_info[1]}")')"
        wheel="$(find "$wheels_dir" -maxdepth 1 -name "numpy-*-$pytag-*aarch64.whl" 2>/dev/null | sort | tail -n 1)"
        site="$(python3 -c 'import site; print(site.getusersitepackages())')"
        if [ -n "$wheel" ] && mkdir -p "$site" &&
                python3 -m zipfile -e "$wheel" "$site" &&
                python3 -c "import numpy" 2>/dev/null; then
            step_ok "numpy décompressé depuis $(basename "$wheel")"
        else
            step_fail "numpy introuvable (ni paquet, ni roue $pytag dans bundle/wheels)"
        fi
    fi
fi

# --- 5. Summary ----------------------------------------------------------------
section "5. Bilan"
echo "python3 : $(python3 --version 2>&1)"
echo "numpy   : $(python3 -c 'import numpy; print(numpy.__version__)' 2>&1 | tail -n 1)"
echo "hackrf  : $(dpkg-query -W -f='${Version}' hackrf 2>/dev/null || echo absent)"
echo "rtl-sdr : $(dpkg-query -W -f='${Version}' rtl-sdr 2>/dev/null || echo absent)"
echo "rtl_sdr : $(command -v rtl_sdr || echo absent) -> $(rtl_sdr_lib || echo librtlsdr introuvable)"
echo "chrony  : $(dpkg-query -W -f='${Version}' chrony 2>/dev/null || echo absent)"

if out="$(timeout 10 hackrf_info 2>&1)" && echo "$out" | grep -q "Found HackRF"; then
    step_ok "hackrf_info : HackRF trouvé"
else
    echo "$out" | tail -n 3
    step_fail "hackrf_info : pas de HackRF (branché ? alimentation ?)"
fi

out="$(timeout 2 rtl_test -t 2>&1)"
if echo "$out" | grep -q "Blog V4"; then
    step_ok "rtl_test -t : RTL-SDR Blog V4 détecté"
elif echo "$out" | grep -qi "Found [1-9]"; then
    echo "$out" | tail -n 3
    step_fail "rtl_test -t : RTL-SDR trouvé mais pas reconnu comme V4 (pilote ?)"
else
    echo "$out" | tail -n 3
    step_fail "rtl_test -t : pas de RTL-SDR"
fi

if "$repo_dir/scripts/radar" --help >/dev/null 2>&1; then
    step_ok "python3 -m radar --help (via scripts/radar)"
else
    step_fail "python3 -m radar --help (via scripts/radar)"
fi

if command -v timedatectl >/dev/null 2>&1; then
    echo "heure   : $(timedatectl show -p NTPSynchronized --value 2>/dev/null | sed 's/yes/synchronisée/;s/no/NON synchronisée/')"
fi

echo
echo "=== Résumé ==="
n_fail=0
for r in "${results[@]}"; do
    echo "$r"
    case "$r" in ÉCHEC*) n_fail=$((n_fail + 1)) ;; esac
done
if [ "$n_fail" -eq 0 ]; then
    echo "Tout est OK."
else
    echo "$n_fail étape(s) en ÉCHEC (voir ci-dessus)."
fi
exit 0
}

# Run only when executed, not when sourced (tests source the functions).
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
