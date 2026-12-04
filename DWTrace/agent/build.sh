#!/usr/bin/env bash
# Builds the DWTrace agent, runs its tests and copies the jar to agent/dist/dwtrace-agent.jar (where DWTrace expects it).
# Needs JDK 17+ and Maven. Uses the offline repository when MVN_OFFLINE=1 (default 1 if ~/.m2 exists and no network is wanted).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MVN="${MVN:-mvn}"
OFFLINE=""
[[ "${MVN_OFFLINE:-1}" == "1" ]] && OFFLINE="-o"
cd "$HERE"
"$MVN" $OFFLINE verify
mkdir -p dist
cp target/dwtrace-agent.jar dist/dwtrace-agent.jar
echo "Built $HERE/dist/dwtrace-agent.jar"
