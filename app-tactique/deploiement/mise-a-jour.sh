#!/usr/bin/env bash
set -euo pipefail

readonly REMOTE_ROOT="/opt/app-tactique"
readonly REPLACED_FOLDERS="src public scripts tests deploiement"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
CATALOGUE_FILE="${APP_DIR}/../catalogue-drones/catalogue.json"
readonly SCRIPT_DIR APP_DIR CATALOGUE_FILE

usage() {
  printf 'Usage : %s utilisateur@adresse-du-vps\n' "$0" >&2
  printf 'Envoie le code en une archive par SSH, installe au premier passage, puis redémarre le service.\n' >&2
  exit 1
}

[[ $# -eq 1 ]] || usage
readonly TARGET="$1"

archive="$(mktemp -t app-tactique)"
build_check="$(mktemp -d -t app-tactique-build)"
readonly archive build_check
trap 'rm -rf "${archive}" "${build_check}"' EXIT

printf '== Vérification locale : la page doit se construire avant tout envoi\n'
(cd "${APP_DIR}" && bun build src/client/index.html --outdir "${build_check}" > /dev/null)

COPYFILE_DISABLE=1 tar czf "${archive}" \
  --exclude node_modules \
  --exclude .certs \
  --exclude dist \
  --exclude captures \
  --exclude revue \
  --exclude '.playwright*' \
  --exclude 'scripts/.essai*' \
  --exclude 'sessions/registre.jsonl*' \
  --exclude 'sessions/session-*.jsonl' \
  --exclude 'sessions/observations' \
  --exclude 'sessions/journal' \
  --exclude 'sessions/captures' \
  --exclude 'sessions/points-de-capture.json*' \
  --exclude 'sessions/cameras.json*' \
  -C "${APP_DIR}" .

printf -v unpack_command 'sudo mkdir -p %q %q && cd %q && sudo rm -rf %s && sudo tar xzf - -C %q' \
  "${REMOTE_ROOT}/app-tactique" "${REMOTE_ROOT}/catalogue-drones" "${REMOTE_ROOT}/app-tactique" "${REPLACED_FOLDERS}" "${REMOTE_ROOT}/app-tactique"
ssh "${TARGET}" "${unpack_command}" < "${archive}"

if [[ -f "${CATALOGUE_FILE}" ]]; then
  printf -v catalogue_command 'sudo tee %q > /dev/null' "${REMOTE_ROOT}/catalogue-drones/catalogue.json"
  ssh "${TARGET}" "${catalogue_command}" < "${CATALOGUE_FILE}"
fi

printf -v install_command 'sudo bash %q' "${REMOTE_ROOT}/app-tactique/deploiement/installer.sh"
ssh "${TARGET}" "${install_command}" < /dev/null

readonly PAGE_CHECK='set -a; . /etc/app-tactique/app-tactique.env; set +a
for attempt in 1 2 3 4 5 6; do
  size="$(curl -s -m 20 -o /dev/null -w "%{size_download}" -H "x-jeton: ${JETON:-}" "http://127.0.0.1:${PORT:-8780}/" || true)"
  if [ "${size:-0}" -gt 0 ]; then printf "== Page servie : %s octets\n" "${size}"; exit 0; fi
  sleep 2
done
printf "== Échec : le serveur répond une page vide, voir journalctl -u app-tactique\n" >&2
exit 1'
printf -v check_command 'sudo bash -c %q' "${PAGE_CHECK}"
ssh "${TARGET}" "${check_command}" < /dev/null
