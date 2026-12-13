#!/usr/bin/env bash
set -euo pipefail
racine="$(cd "$(dirname "$0")/.." && pwd)"
outils="$racine/.outils"
jars="$outils/jars"
maven="https://repo1.maven.org/maven2"
mkdir -p "$jars"

telecharger() {
  local chemin="$1" fichier="$2"
  [ -s "$jars/$fichier" ] && return 0
  curl -sfL --retry 3 -m 900 -o "$jars/$fichier.part" "$maven/$chemin"
  mv "$jars/$fichier.part" "$jars/$fichier"
  echo "ok $fichier"
}

if [ ! -x "$outils/jdk/Contents/Home/bin/java" ]; then
  [ -s "$outils/corretto17.tar.gz" ] || curl -sfL -m 1800 -o "$outils/corretto17.tar.gz" \
    https://corretto.aws/downloads/resources/17.0.21.1.2/amazon-corretto-17.0.21.1.2-macosx-aarch64.tar.gz
  rm -rf "$outils/jdk-extrait" && mkdir -p "$outils/jdk-extrait"
  tar -xzf "$outils/corretto17.tar.gz" -C "$outils/jdk-extrait"
  mv "$outils/jdk-extrait"/*/ "$outils/jdk"
  rm -rf "$outils/jdk-extrait"
fi

kotlin=2.0.21
telecharger org/jetbrains/kotlin/kotlin-compiler-embeddable/$kotlin/kotlin-compiler-embeddable-$kotlin.jar kotlin-compiler-embeddable.jar
telecharger org/jetbrains/kotlin/kotlin-stdlib/$kotlin/kotlin-stdlib-$kotlin.jar kotlin-stdlib.jar
telecharger org/jetbrains/kotlin/kotlin-script-runtime/$kotlin/kotlin-script-runtime-$kotlin.jar kotlin-script-runtime.jar
telecharger org/jetbrains/kotlin/kotlin-reflect/1.6.10/kotlin-reflect-1.6.10.jar kotlin-reflect.jar
telecharger org/jetbrains/kotlin/kotlin-daemon-embeddable/$kotlin/kotlin-daemon-embeddable-$kotlin.jar kotlin-daemon-embeddable.jar
telecharger org/jetbrains/intellij/deps/trove4j/1.0.20200330/trove4j-1.0.20200330.jar trove4j.jar
telecharger org/jetbrains/kotlinx/kotlinx-coroutines-core-jvm/1.6.4/kotlinx-coroutines-core-jvm-1.6.4.jar kotlinx-coroutines-core-jvm.jar
telecharger org/jetbrains/annotations/13.0/annotations-13.0.jar annotations.jar
telecharger junit/junit/4.13.2/junit-4.13.2.jar junit.jar
telecharger org/hamcrest/hamcrest-core/1.3/hamcrest-core-1.3.jar hamcrest-core.jar
telecharger com/squareup/okhttp3/okhttp/4.12.0/okhttp-4.12.0.jar okhttp.jar
telecharger com/squareup/okio/okio-jvm/3.6.0/okio-jvm-3.6.0.jar okio-jvm.jar
telecharger com/journeyapps/zxing-android-embedded/4.3.0/zxing-android-embedded-4.3.0.aar zxing-android-embedded.aar
telecharger com/google/zxing/core/3.4.1/core-3.4.1.jar zxing-core.jar
if [ "${AVEC_ANDROID:-1}" = "1" ]; then
  telecharger org/robolectric/android-all/14-robolectric-10818077/android-all-14-robolectric-10818077.jar android-all-34.jar
fi
if [ ! -s "$jars/zxing-android-embedded-classes.jar" ]; then
  rm -rf "$outils/aar" && mkdir -p "$outils/aar"
  (cd "$outils/aar" && "$outils/jdk/Contents/Home/bin/jar" xf "$jars/zxing-android-embedded.aar" classes.jar)
  mv "$outils/aar/classes.jar" "$jars/zxing-android-embedded-classes.jar"
  rm -rf "$outils/aar"
fi
echo "outils prêts dans $outils"
