#!/usr/bin/env bash
# Set up the Raspberry Pi for the radar (run ON THE PI, from ~/radar; uses sudo).
# Supports Raspberry Pi OS / Debian 12 (Bookworm) and 13 (Trixie).
# Every step prints OK or ÉCHEC and the script goes on; a summary is printed at the end.
set -u

repo_dir="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bundle_dir="$repo_dir/bundle"
wheels_dir="$bundle_dir/wheels"
driver_archive="$bundle_dir/rtl-sdr-blog-master.tar.gz"
driver_url="https://github.com/rtlsdrblog/rtl-sdr-blog/archive/refs/heads/master.tar.gz"

if [ "$(id -u)" -eq 0 ]; then
    SUDO=()
else
    SUDO=(sudo)
fi

results=()
step_ok() { echo "OK     : $1"; results+=("OK     : $1"); }
step_fail() { echo "ÉCHEC  : $1" >&2; results+=("ÉCHEC  : $1"); }
section() { echo; echo "=== $* ==="; }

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
if "${SUDO[@]}" apt-get update; then
    step_ok "apt-get update"
else
    step_fail "apt-get update (pas d'Internet ? on tente l'installation avec le cache)"
fi
if "${SUDO[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y hackrf rtl-sdr python3-numpy chrony; then
    step_ok "installation hackrf rtl-sdr python3-numpy chrony"
else
    step_fail "installation hackrf rtl-sdr python3-numpy chrony"
fi

# --- 2. RTL-SDR Blog V4 driver ---------------------------------------------
section "2. Pilote RTL-SDR Blog V4"
has_v4_driver() {
    local lib
    lib="$(ldconfig -p 2>/dev/null | awk '/librtlsdr.so/{print $NF; exit}')"
    [ -n "$lib" ] && [ -r "$lib" ] || return 1
    # grep -a instead of strings: binutils is not installed on Raspberry Pi OS Lite.
    if command -v strings >/dev/null 2>&1; then
        strings "$lib" | grep -q "Blog V4"
    else
        grep -qa "Blog V4" "$lib"
    fi
}

build_v4_driver() {
    local work src
    if ! "${SUDO[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y \
            cmake build-essential libusb-1.0-0-dev pkg-config; then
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
            "${SUDO[@]}" make install &&
            "${SUDO[@]}" ldconfig) || return 1
    rm -rf "$work"
}

if has_v4_driver; then
    step_ok "librtlsdr gère déjà le V4"
else
    echo "librtlsdr ne gère pas le V4 (normal sur Debian 12) : compilation du pilote rtl-sdr-blog."
    if build_v4_driver && has_v4_driver; then
        step_ok "pilote rtl-sdr-blog compilé et installé"
    else
        step_fail "pilote V4 (compilation depuis bundle/ ou Internet)"
    fi
fi

# --- 3. Blacklist the DVB-T kernel driver ------------------------------------
section "3. Liste noire du pilote TV dvb_usb_rtl28xxu"
if echo "blacklist dvb_usb_rtl28xxu" | "${SUDO[@]}" tee /etc/modprobe.d/blacklist-rtlsdr.conf >/dev/null; then
    step_ok "/etc/modprobe.d/blacklist-rtlsdr.conf écrit"
else
    step_fail "écriture de /etc/modprobe.d/blacklist-rtlsdr.conf"
fi
if lsmod 2>/dev/null | grep -q '^dvb_usb_rtl28xxu'; then
    if "${SUDO[@]}" modprobe -r dvb_usb_rtl28xxu; then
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
        "${SUDO[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y python3-pip || true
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
