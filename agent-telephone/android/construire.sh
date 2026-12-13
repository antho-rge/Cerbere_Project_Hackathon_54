#!/usr/bin/env bash
set -euo pipefail

ANDROID_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOLS_DIR="${ANDROID_DIR}/../.outils"
readonly ANDROID_DIR TOOLS_DIR
readonly APK="${ANDROID_DIR}/app/build/outputs/apk/debug/app-debug.apk"
readonly SERVER_DOWNLOADS="${ANDROID_DIR}/../../app-tactique/telechargements"

if [[ -d "${TOOLS_DIR}/jdk/Contents/Home" ]]; then
  export JAVA_HOME="${TOOLS_DIR}/jdk/Contents/Home"
fi
if [[ ! -f "${ANDROID_DIR}/local.properties" && -d "${TOOLS_DIR}/sdk" ]]; then
  printf 'sdk.dir=%s\n' "${TOOLS_DIR}/sdk" > "${ANDROID_DIR}/local.properties"
fi

gradle_command="gradle"
if [[ -x "${TOOLS_DIR}/gradle-8.10.2/bin/gradle" ]]; then
  gradle_command="${TOOLS_DIR}/gradle-8.10.2/bin/gradle"
fi

cd "${ANDROID_DIR}"
"${gradle_command}" --quiet :coeur:test :app:assembleDebug
printf 'APK : %s\n' "${APK}"

case "${1:-}" in
  --installer)
    adb install -r "${APK}"
    adb shell am start -n fr.hackathon54.agent/.MainActivity
    ;;
  --publier)
    mkdir -p "${SERVER_DOWNLOADS}"
    cp "${APK}" "${SERVER_DOWNLOADS}/agent-drone.apk"
    printf 'Copié dans %s : envoyer au serveur avec deploiement/mise-a-jour.sh\n' "${SERVER_DOWNLOADS}"
    ;;
esac
