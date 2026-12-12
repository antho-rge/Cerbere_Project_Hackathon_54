#!/usr/bin/env bash
set -euo pipefail

readonly BUN_VERSION="bun-v1.4.2"
readonly BUN_HOME="/opt/bun"
readonly SERVICE_USER="tactique"
readonly INSTALL_ROOT="/opt/app-tactique"
readonly APP_DIR="${INSTALL_ROOT}/app-tactique"
readonly CONFIG_DIR="/etc/app-tactique"
readonly ENV_FILE="${CONFIG_DIR}/app-tactique.env"
readonly UNIT_FILE="/etc/systemd/system/app-tactique.service"
readonly CADDY_KEYRING="/usr/share/keyrings/caddy-stable-archive-keyring.gpg"
readonly CADDY_SOURCE="/etc/apt/sources.list.d/caddy-stable.list"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly SCRIPT_DIR

say() {
  printf '\n== %s\n' "$*"
}

fail() {
  printf 'Erreur : %s\n' "$*" >&2
  exit 1
}

require_root_on_debian() {
  [[ "${EUID}" -eq 0 ]] || fail "lancer avec sudo ou en root"
  command -v apt-get >/dev/null || fail "Debian ou Ubuntu attendu (apt-get introuvable)"
}

install_packages() {
  say "Paquets système"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q
  apt-get install -y -q curl unzip rsync ufw gnupg debian-keyring debian-archive-keyring apt-transport-https openssl ca-certificates
}

install_bun() {
  if [[ -x "${BUN_HOME}/bin/bun" ]] && [[ "$("${BUN_HOME}/bin/bun" --version)" == "${BUN_VERSION#bun-v}" ]]; then
    say "Bun ${BUN_VERSION#bun-v} déjà installé"
  else
    say "Installation de Bun ${BUN_VERSION#bun-v}"
    curl -fsSL https://bun.sh/install | BUN_INSTALL="${BUN_HOME}" bash -s "${BUN_VERSION}"
  fi
  ln -sf "${BUN_HOME}/bin/bun" /usr/local/bin/bun
}

install_caddy() {
  if command -v caddy >/dev/null; then
    say "Caddy déjà installé ($(caddy version | cut -d' ' -f1))"
    return
  fi
  say "Installation de Caddy (dépôt officiel)"
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor --yes -o "${CADDY_KEYRING}"
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > "${CADDY_SOURCE}"
  chmod o+r "${CADDY_KEYRING}" "${CADDY_SOURCE}"
  apt-get update -q
  apt-get install -y -q caddy
}

create_service_user() {
  if id -u "${SERVICE_USER}" >/dev/null 2>&1; then
    say "Utilisateur ${SERVICE_USER} déjà présent"
  else
    say "Utilisateur de service ${SERVICE_USER}"
    useradd --system --home-dir "${INSTALL_ROOT}" --shell /usr/sbin/nologin "${SERVICE_USER}"
  fi
  mkdir -p "${APP_DIR}/sessions"
  chown -R "${SERVICE_USER}:${SERVICE_USER}" "${INSTALL_ROOT}"
}

write_env_file() {
  mkdir -p "${CONFIG_DIR}"
  if [[ ! -f "${ENV_FILE}" ]]; then
    say "Fichier d'environnement ${ENV_FILE}"
    cp "${SCRIPT_DIR}/app-tactique.env.exemple" "${ENV_FILE}"
  fi
  if ! grep -q '^JETON=.\+' "${ENV_FILE}"; then
    say "Jeton d'accès généré"
    sed -i "s/^JETON=.*/JETON=$(openssl rand -hex 16)/" "${ENV_FILE}"
  fi
  if ! grep -q '^DOMAINE=.\+' "${ENV_FILE}"; then
    local domain
    domain="$(sslip_domain)"
    say "Pas de nom de domaine : ${domain}"
    sed -i "s/^DOMAINE=.*/DOMAINE=${domain}/" "${ENV_FILE}"
  fi
  grep -q '^URL_PUBLIQUE=' "${ENV_FILE}" || printf 'URL_PUBLIQUE=\n' >> "${ENV_FILE}"
  if ! grep -q '^URL_PUBLIQUE=.\+' "${ENV_FILE}"; then
    sed -i "s|^URL_PUBLIQUE=.*|URL_PUBLIQUE=https://$(env_value DOMAINE)|" "${ENV_FILE}"
  fi
  chown root:"${SERVICE_USER}" "${ENV_FILE}"
  chmod 640 "${ENV_FILE}"
}

sslip_domain() {
  local address
  address="$(curl -4 -fsS --max-time 10 https://api.ipify.org || true)"
  [[ -n "${address}" ]] || address="$(hostname -I | awk '{print $1}')"
  [[ "${address}" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || fail "adresse IPv4 publique introuvable, renseigner DOMAINE dans ${ENV_FILE}"
  printf '%s.sslip.io' "${address//./-}"
}

env_value() {
  grep "^$1=" "${ENV_FILE}" | head -n 1 | cut -d= -f2-
}

write_caddyfile() {
  local candidate
  candidate="$(mktemp)"
  sed -e "s/__DOMAINE__/$(env_value DOMAINE)/" -e "s/__PORT__/$(env_value PORT)/" "${SCRIPT_DIR}/Caddyfile.modele" > "${candidate}"
  mkdir -p /var/log/caddy
  chown -R caddy:caddy /var/log/caddy
  if cmp -s "${candidate}" /etc/caddy/Caddyfile && systemctl is-active --quiet caddy; then
    say "Caddyfile inchangé, Caddy laissé en marche"
    rm -f "${candidate}"
    return
  fi
  say "Caddyfile (HTTPS automatique, proxy WebSocket)"
  install -m 644 "${candidate}" /etc/caddy/Caddyfile
  rm -f "${candidate}"
  runuser -u caddy -- caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
  systemctl enable caddy
  systemctl restart caddy
}

open_firewall() {
  say "Pare-feu : 22, 80, 443"
  ufw allow 22/tcp
  ufw allow 80/tcp
  ufw allow 443/tcp
  ufw allow 443/udp
  ufw --force enable
}

install_dependencies() {
  if [[ ! -f "${APP_DIR}/package.json" ]]; then
    say "Code absent de ${APP_DIR} : lancer deploiement/mise-a-jour.sh depuis le poste de l'équipe"
    return 1
  fi
  say "Dépendances JavaScript"
  chown -R "${SERVICE_USER}:${SERVICE_USER}" "${INSTALL_ROOT}"
  (cd "${APP_DIR}" && runuser -u "${SERVICE_USER}" -- env HOME="${INSTALL_ROOT}" /usr/local/bin/bun install --frozen-lockfile) ||
    (cd "${APP_DIR}" && runuser -u "${SERVICE_USER}" -- env HOME="${INSTALL_ROOT}" /usr/local/bin/bun install)
}

start_service() {
  say "Service systemd app-tactique"
  install -m 644 "${SCRIPT_DIR}/app-tactique.service" "${UNIT_FILE}"
  systemctl daemon-reload
  systemctl enable app-tactique
  systemctl restart app-tactique
}

print_access() {
  local url
  url="https://$(env_value DOMAINE)/?jeton=$(env_value JETON)"
  say "Prêt"
  printf 'Adresse à ouvrir (contient le jeton, ne pas la publier) :\n  %s\n' "${url}"
  printf 'Journal du serveur : journalctl -u app-tactique -f\n'
}

main() {
  require_root_on_debian
  install_packages
  install_bun
  install_caddy
  create_service_user
  write_env_file
  open_firewall
  write_caddyfile
  if install_dependencies; then
    start_service
    print_access
  fi
}

main "$@"
