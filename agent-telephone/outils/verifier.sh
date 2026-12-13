#!/usr/bin/env bash
set -euo pipefail
racine="$(cd "$(dirname "$0")/.." && pwd)"
outils="$racine/.outils"
jars="$outils/jars"
java="$outils/jdk/Contents/Home/bin/java"
sortie="$outils/construction"
coeur="$racine/android/coeur/src"
app="$racine/android/app/src/main/kotlin"

[ -x "$java" ] || { echo "JDK absent : lancez d'abord outils/preparer.sh"; exit 1; }

compilateur="$jars/kotlin-compiler-embeddable.jar:$jars/kotlin-stdlib.jar:$jars/kotlin-script-runtime.jar:$jars/kotlin-reflect.jar:$jars/kotlin-daemon-embeddable.jar:$jars/trove4j.jar:$jars/kotlinx-coroutines-core-jvm.jar:$jars/annotations.jar"
kotlinc() { "$java" -Xmx2g -cp "$compilateur" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect -jvm-target 17 "$@"; }

rm -rf "$sortie" && mkdir -p "$sortie/coeur" "$sortie/tests" "$sortie/app"

echo "1/3 compilation du cœur (décodeur Remote ID, protocole)"
kotlinc -cp "$jars/kotlin-stdlib.jar" -d "$sortie/coeur" $(find "$coeur/main" -name '*.kt')

echo "2/3 tests unitaires JUnit"
kotlinc -cp "$jars/kotlin-stdlib.jar:$sortie/coeur:$jars/junit.jar" -d "$sortie/tests" $(find "$coeur/test" -name '*.kt')
cp "$coeur/test/resources/vectors.json" "$sortie/tests/"
classes=$(cd "$sortie/tests" && find . -name '*Test.class' | sed 's|^\./||; s|\.class$||; s|/|.|g' | sort)
"$java" -cp "$sortie/tests:$sortie/coeur:$jars/kotlin-stdlib.jar:$jars/junit.jar:$jars/hamcrest-core.jar" org.junit.runner.JUnitCore $classes

if [ -s "$jars/android-all-34.jar" ]; then
  echo "3/3 vérification des types de l'application contre le framework Android 14 (android-all de Robolectric)"
  kotlinc -cp "$jars/kotlin-stdlib.jar:$sortie/coeur:$jars/android-all-34.jar:$jars/okhttp.jar:$jars/okio-jvm.jar:$jars/zxing-android-embedded-classes.jar:$jars/zxing-core.jar" \
    -d "$sortie/app" $(find "$app" -name '*.kt')
  echo "application : compilation Kotlin réussie (pas d'APK : ni SDK Android, ni aapt, ni d8 ici)"
else
  echo "3/3 sautée : android-all-34.jar absent"
fi
