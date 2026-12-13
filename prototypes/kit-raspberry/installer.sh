#!/usr/bin/env bash
set -euo pipefail

ICI=$(dirname "$(readlink -f "$0")")
SOURCE_NOEUD=$(readlink -f "$ICI/../noeud-wifi-ble")
. "$ICI/commun.sh"

etape() {
  printf '\n== %s\n' "$*"
}

verifier_systeme() {
  if [ "$(id -u)" -ne 0 ]; then
    echo "lancez avec sudo : sudo ./installer.sh" >&2
    exit 1
  fi
  if [ "$(uname -m)" != aarch64 ]; then
    echo "attention : $(uname -m), le kit vise Raspberry Pi OS 64 bits (aarch64)" >&2
  fi
  if [ ! -f "$SOURCE_NOEUD/pyproject.toml" ]; then
    echo "nœud introuvable : $SOURCE_NOEUD (gardez kit-raspberry à côté de noeud-wifi-ble)" >&2
    exit 1
  fi
}

paquet_disponible() {
  apt-cache show "$1" >/dev/null 2>&1
}

installer_paquets() {
  etape "paquets système"
  apt-get update
  apt-get install -y iw tcpdump usbutils rfkill bluez python3 python3-venv rsync curl ca-certificates
  local microcode
  for microcode in firmware-mediatek firmware-misc-nonfree; do
    if paquet_disponible "$microcode"; then
      apt-get install -y "$microcode"
      return 0
    fi
  done
  echo "aucun paquet de microcode MediaTek trouvé : vérifiez /lib/firmware/mediatek" >&2
}

installer_uv() {
  etape "uv"
  if command -v uv >/dev/null 2>&1; then
    uv --version
    return 0
  fi
  curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL=/usr/local/bin sh
  /usr/local/bin/uv --version
}

copier_noeud() {
  etape "copie du nœud dans $NOEUD"
  mkdir -p "$NOEUD" "$KIT" "$DONNEES" "$(dirname "$CONFIG")"
  rsync -a --delete --exclude .venv --exclude __pycache__ --exclude .pytest_cache --exclude esp32 --exclude web \
    "$SOURCE_NOEUD/" "$NOEUD/"
  rsync -a --delete --exclude __pycache__ "$ICI/" "$KIT/"
  chmod +x "$KIT"/*.sh
}

preparer_python() {
  etape "environnement Python"
  local uv_bin
  uv_bin=$(command -v uv || echo /usr/local/bin/uv)
  export UV_PYTHON_INSTALL_DIR="$DOSSIER/python"
  if [ ! -x "$NOEUD/.venv/bin/python" ]; then
    "$uv_bin" venv --python 3.12 "$NOEUD/.venv" || "$uv_bin" venv --python python3 "$NOEUD/.venv"
  fi
  "$uv_bin" pip install --python "$NOEUD/.venv/bin/python" -e "${NOEUD}[ble,dev]"
  (cd "$NOEUD" && .venv/bin/python -m pytest -q)
}

ecrire_config() {
  etape "configuration $CONFIG"
  if [ -f "$CONFIG" ]; then
    echo "déjà présente, gardée telle quelle"
    return 0
  fi
  install -m 600 "$ICI/noeud.conf.exemple" "$CONFIG"
  local identifiant
  identifiant="pi-$(hostname | tr -cd '[:alnum:]-' | tr '[:upper:]' '[:lower:]')"
  sed -i "s/^NODE_ID=.*/NODE_ID=\"$identifiant\"/; s/^NOM=.*/NOM=\"$(hostname)\"/" "$CONFIG"
  echo "créée avec NODE_ID=$identifiant : renseignez SERVEUR, JETON et TELEPHONE"
}

regler_bluetooth_usb() {
  etape "Bluetooth de la carte Alfa"
  charger_config
  local liste_noire=/etc/modprobe.d/noeud-rid-btusb.conf
  if [ "${DECHARGER_BTUSB:-oui}" = oui ]; then
    echo "blacklist btusb" >"$liste_noire"
    echo "btusb mis en liste noire (le Bluetooth interne du Pi passe par hci_uart, il reste actif)"
  else
    rm -f "$liste_noire"
  fi
}

regler_wifi_interne() {
  etape "Wi-Fi interne du Pi"
  charger_config
  local boot
  boot=$(fichier_config_boot)
  if [ "${WIFI_INTERNE:-garde}" = coupe ]; then
    if ! grep -q "^dtoverlay=disable-wifi" "$boot"; then
      echo "dtoverlay=disable-wifi" >>"$boot"
    fi
    echo "Wi-Fi interne coupé au prochain démarrage ($boot)"
  else
    echo "Wi-Fi interne gardé (WIFI_INTERNE=garde)"
  fi
}

verifier_pilote() {
  etape "noyau et pilote $PILOTE"
  uname -r
  avertir_noyau
  if modinfo "$PILOTE" >/dev/null 2>&1; then
    echo "module $PILOTE présent"
  else
    echo "module $PILOTE ABSENT de ce noyau" >&2
  fi
  local fichier
  for fichier in "${FICHIERS_MICROCODE[@]}"; do
    if ls "$fichier"* >/dev/null 2>&1; then
      echo "microcode présent : $fichier"
    else
      echo "microcode ABSENT : $fichier" >&2
    fi
  done
}

installer_service() {
  etape "service systemd"
  install -m 644 "$ICI/noeud-rid.service" /etc/systemd/system/noeud-rid.service
  systemctl daemon-reload
  systemctl enable noeud-rid.service
  systemctl restart noeud-rid.service || true
  sleep 3
  systemctl --no-pager --lines=5 status noeud-rid.service || true
}

verifier_systeme
installer_paquets
installer_uv
copier_noeud
preparer_python
ecrire_config
regler_bluetooth_usb
regler_wifi_interne
verifier_pilote
installer_service
etape "terminé"
echo "éditez $CONFIG puis : sudo systemctl restart noeud-rid ; sudo $KIT/diagnostic.sh"
