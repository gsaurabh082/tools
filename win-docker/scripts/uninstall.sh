#!/usr/bin/env bash
# Uninstall WinColima. Runs the uninstaller that the installer placed in the
# install directory. .
#
# Uninstall preserves containers, images, volumes, and preferences by default.
# Interactive uninstall offers an explicit complete-deletion choice.
# Silent uninstall always preserves data.
#
# Usage:
#   uninstall.sh [--silent]
#   --silent  run the uninstaller without its UI (NSIS /S)
set -euo pipefail

SILENT=0
for a in "$@"; do
  case "$a" in
    --silent) SILENT=1 ;;
    -h|--help) awk 'NR==1{next} /^#/{sub(/^# ?/,""); print; next} {exit}' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "Unknown option: $a" >&2; exit 1 ;;
  esac
done

# Locate the installed app directory (perMachine install goes to Program Files).
INSTALL=""
for d in "/c/Program Files/WinColima" "/c/Program Files (x86)/WinColima" "${LOCALAPPDATA:-}/Programs/WinColima"; do
  if [[ -n "$d" && -f "$d/Uninstall WinColima.exe" ]]; then INSTALL="$d"; break; fi
done

if [[ -z "$INSTALL" ]]; then
  echo "No installed WinColima was found."
  echo "Uninstall via Windows Settings > Installed apps > 'WinColima',"
  echo "or the Start Menu 'WinColima' > Uninstall shortcut."
  exit 1
fi

UN="$INSTALL/Uninstall WinColima.exe"
echo "Running uninstaller: $UN"
if [[ "$SILENT" -eq 1 ]]; then "$UN" /S; else "$UN"; fi
echo "Uninstall started. Runtime data is kept unless you explicitly choose complete removal."
