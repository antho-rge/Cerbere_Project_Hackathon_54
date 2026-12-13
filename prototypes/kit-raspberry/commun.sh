#!/usr/bin/env bash
# shellcheck disable=SC2034,SC1090

CONFIG=${NOEUD_RID_CONFIG:-/etc/noeud-rid/noeud.conf}
DOSSIER=${NOEUD_RID_DOSSIER:-/opt/noeud-rid}
NOEUD="$DOSSIER/noeud-wifi-ble"
KIT="$DOSSIER/kit"
DONNEES=/var/lib/noeud-rid
PILOTE=mt7921u
USB_ALFA=0e8d:7961
FICHIERS_MICROCODE=(/lib/firmware/mediatek/WIFI_MT7961_patch_mcu_1_2_hdr.bin /lib/firmware/mediatek/WIFI_RAM_CODE_MT7961_1.bin)

charger_config() {
  if [ ! -r "$CONFIG" ]; then
    echo "configuration absente : $CONFIG (lancez installer.sh)" >&2
    return 1
  fi
  . "$CONFIG"
}

pilote_de() {
  basename "$(readlink -f "/sys/class/net/$1/device/driver" 2>/dev/null)" 2>/dev/null
}

interface_alfa() {
  local chemin
  for chemin in /sys/class/net/*; do
    if [ "$(pilote_de "$(basename "$chemin")")" = "$PILOTE" ]; then
      basename "$chemin"
      return 0
    fi
  done
  return 1
}

choisir_interface() {
  if [ -n "${INTERFACE:-}" ] && [ "$INTERFACE" != auto ]; then
    echo "$INTERFACE"
    return 0
  fi
  interface_alfa
}

noyau_a_regression() {
  local version=${1%%[-+]*}
  local majeur mineur correctif
  IFS=. read -r majeur mineur correctif <<<"$version"
  correctif=${correctif:-0}
  if [ "$majeur" != 6 ]; then
    return 1
  fi
  case "$mineur" in
    17 | 18) return 0 ;;
    19) [ "$correctif" -le 7 ] ;;
    *) return 1 ;;
  esac
}

avertir_noyau() {
  local version
  version=$(uname -r)
  if noyau_a_regression "$version"; then
    echo "attention : noyau $version dans la plage signalée pour le mode moniteur MT7921 (voir README du kit)" >&2
  fi
}

fichier_config_boot() {
  if [ -f /boot/firmware/config.txt ]; then
    echo /boot/firmware/config.txt
  else
    echo /boot/config.txt
  fi
}
