#!/usr/bin/env bash
# Verifies the DWTrace agent against the REAL DoseWatch classes without modifying the DoseWatch repositories.
# Needs: JDK 21, Maven (offline repo populated), the project's DoseWatchTranslator module already compiled (target/classes),
# and the agent jar built (mvn -o verify in this agent directory).
# Usage: tools/verify-real-classes.sh [path-to-dosewatch-all]
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="${1:-$HOME/project/dosewatch-all}"
MODULE="$PROJECT/dosewatch/Libs/DoseWatchTranslator"
WORK="${TMPDIR:-${TEMP:-/tmp}}/dwtrace-real-check"
JAVA="${JAVA_HOME:+$JAVA_HOME/bin/}java"
JAVAC="${JAVA_HOME:+$JAVA_HOME/bin/}javac"
MVN="${MVN:-mvn}"

native() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi; }
SEP=":"
case "$(uname -s)" in MINGW* | MSYS* | CYGWIN*) SEP=";" ;; esac

mkdir -p "$WORK/classes" "$WORK/events"
# The classpath is written to the work directory only; nothing is written into the project.
( cd "$PROJECT" && "$MVN" -o -q dependency:build-classpath -pl dosewatch/Libs/DoseWatchTranslator -Dmdep.outputFile="$WORK/cp.txt" )

# Long classpaths exceed the Windows command-line limit, so they go through argument files (forward slashes, quoted).
CP="$(native "$MODULE/target/classes")$SEP$(cat "$WORK/cp.txt")"
CP="$(printf '%s' "$CP" | tr '\\' '/')"
printf -- '-cp\n"%s"\n' "$CP" > "$WORK/javac.args"
"$JAVAC" -proc:none -d "$(native "$WORK/classes")" "@$(native "$WORK/javac.args")" "$(native "$HERE/tools/RealClassDriver.java")"

WORKFWD="$(native "$WORK")"
printf -- '-cp\n"%s%s%s"\n' "$WORKFWD/classes" "$SEP" "$CP" > "$WORK/java.args"
AGENT="$(native "$HERE/target/dwtrace-agent.jar")"
"$JAVA" "-javaagent:$AGENT=tags=true;dir=$WORKFWD/events;salt=pepper" "@$(native "$WORK/java.args")" RealClassDriver
sleep 1
echo "--- events written:"
cat "$WORK"/events/tag-trace-*.jsonl
