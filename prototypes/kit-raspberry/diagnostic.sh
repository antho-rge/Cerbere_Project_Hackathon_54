#!/usr/bin/env bash
set -uo pipefail

ICI=$(dirname "$(readlink -f "$0")")
. "$ICI/commun.sh"

ECOUTE_S=3
echecs=0

bon() {
  printf '  OK    %s\n' "$*"
}

mauvais() {
  printf '  ECHEC %s\n' "$*"
  echecs=$((echecs + 1))
}

note() {
  printf '  info  %s\n' "$*"
}

verifier_config() {
  echo "Configuration"
  if charger_config 2>/dev/null; then
    bon "$CONFIG lu : NODE_ID=${NODE_ID:-?} SERVEUR=${SERVEUR:-?} TELEPHONE=${TELEPHONE:-aucun}"
  else
    mauvais "$CONFIG absent ou illisible"
  fi
}

verifier_carte() {
  echo "Carte vue"
  if lsusb | grep -qi "$USB_ALFA"; then
    bon "USB $USB_ALFA présent ($(lsusb | grep -i "$USB_ALFA" | head -1 | cut -c34-))"
  else
    mauvais "aucun périphérique USB $USB_ALFA : autre port USB 3, autre câble, alimentation"
  fi
  if lsmod | grep -q "^$PILOTE "; then
    bon "module $PILOTE chargé"
  else
    mauvais "module $PILOTE non chargé (sudo modprobe $PILOTE ; dmesg | grep -i mt79)"
  fi
  local version
  version=$(uname -r)
  if noyau_a_regression "$version"; then
    note "noyau $version dans la plage signalée (6.17 à 6.19.7), correctif peut-être rétroporté : le test « trames reçues » tranche"
  else
    bon "noyau $version hors de la plage signalée"
  fi
}

verifier_moniteur() {
  echo "Mode moniteur actif"
  if ! interface=$(choisir_interface); then
    mauvais "aucune interface réseau tenue par $PILOTE"
    return
  fi
  local infos
  infos=$(iw dev "$interface" info 2>/dev/null)
  if grep -q "type monitor" <<<"$infos"; then
    bon "$interface en mode moniteur, $(grep -o 'channel [0-9]*' <<<"$infos" | head -1)"
  else
    mauvais "$interface pas en mode moniteur (sudo $KIT/mettre-en-moniteur.sh)"
    return
  fi
  local avant apres
  avant=$(cat "/sys/class/net/$interface/statistics/rx_packets")
  sleep "$ECOUTE_S"
  apres=$(cat "/sys/class/net/$interface/statistics/rx_packets")
  echo "Trames reçues"
  if [ $((apres - avant)) -gt 0 ]; then
    bon "$((apres - avant)) trames en $ECOUTE_S s sur $interface"
  else
    mauvais "aucune trame en $ECOUTE_S s : antennes vissées ? canal vide ? (sudo tcpdump -i $interface -c 10)"
  fi
}

verifier_service() {
  echo "Service"
  if systemctl is-active --quiet noeud-rid.service; then
    bon "noeud-rid actif depuis $(systemctl show -p ActiveEnterTimestamp --value noeud-rid.service)"
  else
    mauvais "noeud-rid inactif (journalctl -u noeud-rid -n 30)"
  fi
  local redemarrages
  redemarrages=$(systemctl show -p NRestarts --value noeud-rid.service 2>/dev/null || echo "?")
  note "redémarrages du service : $redemarrages"
  journalctl -u noeud-rid.service -n 3 --no-pager -o cat 2>/dev/null | sed 's/^/        /'
}

verifier_liaison() {
  echo "Liaison et serveur"
  local route
  route=$(ip route get 1.1.1.1 2>/dev/null | grep -o 'dev [^ ]*' | cut -d' ' -f2)
  case "$route" in
    usb* | enx* | eth*) bon "sortie Internet par $route (partage USB ou câble)" ;;
    wlan*) note "sortie Internet par $route (Wi-Fi interne) : préférez le partage USB du téléphone" ;;
    "") mauvais "aucune route vers Internet" ;;
    *) note "sortie Internet par $route" ;;
  esac
  if [ -z "${SERVEUR:-}" ]; then
    mauvais "SERVEUR vide dans $CONFIG"
    return
  fi
  local reponse
  if reponse=$("$NOEUD/.venv/bin/python" "$KIT/verifier_serveur.py" "$SERVEUR" --jeton "${JETON:-}" --node-id "${NODE_ID:-pi}" 2>&1); then
    bon "serveur joint : $reponse"
  else
    mauvais "serveur injoignable : $reponse"
  fi
}

verifier_bluetooth() {
  echo "Bluetooth (Remote ID)"
  if [ "${BLE:-oui}" != oui ]; then
    note "BLE=non dans la configuration"
    return
  fi
  if bluetoothctl show 2>/dev/null | grep -q "Powered: yes"; then
    bon "contrôleur Bluetooth allumé"
  else
    mauvais "Bluetooth éteint ou absent (sudo rfkill unblock bluetooth ; bluetoothctl power on)"
  fi
}

verifier_alimentation() {
  echo "Alimentation"
  if ! command -v vcgencmd >/dev/null 2>&1; then
    note "vcgencmd absent"
    return
  fi
  local etat
  etat=$(vcgencmd get_throttled | cut -d= -f2)
  if [ "$etat" = 0x0 ]; then
    bon "aucune sous-tension ni bridage depuis le démarrage"
  else
    mauvais "get_throttled=$etat : sous-tension ou bridage (batterie 5 V 3 A, câble court)"
  fi
  note "température $(vcgencmd measure_temp | cut -d= -f2)"
}

verifier_config
verifier_carte
verifier_moniteur
verifier_service
verifier_liaison
verifier_bluetooth
verifier_alimentation
echo
if [ "$echecs" -eq 0 ]; then
  echo "Tout est bon."
else
  echo "$echecs point(s) à corriger."
fi
exit "$echecs"
