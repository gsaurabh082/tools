#!/usr/bin/env bash
# Applies/reverts the local-only dev patches (license bypass, hardcoded local SSO
# keystore path, skipped front-end Maven modules, testcontainers/Docker version bump)
# against the dosewatch-all checkout, WITHOUT ever touching git history.
#
# Usage (run from Git Bash / WSL):
#   ./local-patch.sh apply     # before building/running locally
#   ./local-patch.sh revert    # before git add / commit / push
#   ./local-patch.sh status    # check what's currently applied
#
# If this script does not live inside the dosewatch-all checkout, set REPO_ROOT
# once below (or export REPO_ROOT=/path/to/dosewatch-all before running).
set -euo pipefail

REPO_ROOT="${REPO_ROOT:-}"
if [ -z "$REPO_ROOT" ]; then
  if git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel >/dev/null 2>&1; then
    REPO_ROOT="$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
  else
    # Try known candidate paths in both WSL (/mnt/c/...) and Git-Bash (C:/...) form.
    # EDIT/add to this list if your checkout lives somewhere else.
    for candidate in \
      "/mnt/c/Users/250020392/project/dosewatch-all" \
      "C:/Users/250020392/project/dosewatch-all" \
      "/mnt/c/Users/250020392/OneDrive - GE HealthCare/Desktop/project/dosewatch-all" \
      "C:/Users/250020392/project/Final/dosewatch-all"
    do
      if [ -d "$candidate/.git" ]; then
        REPO_ROOT="$candidate"
        break
      fi
    done
  fi
fi

if [ -z "$REPO_ROOT" ] || [ ! -d "$REPO_ROOT/.git" ]; then
  echo "Could not find the dosewatch-all repo automatically." >&2
  echo "Run again with: REPO_ROOT=/mnt/c/Users/250020392/project/dosewatch-all $0 $*" >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# NOTE: this script now lives inside local-setup/patches/, right alongside the
# .patch files themselves (previously it lived one level up, hence the old
# "$SCRIPT_DIR/patches" - that would now double up to patches/patches).
PATCH_DIR="$SCRIPT_DIR"

PATCHES=(
  "$PATCH_DIR/01-testcontainers-docker-compat.patch"
  "$PATCH_DIR/02-local-dev-bypass.patch"
)

usage() { echo "Usage: $0 {apply|revert|status}" >&2; exit 1; }
[ $# -eq 1 ] || usage

cd "$REPO_ROOT"
echo "Repo: $REPO_ROOT"

case "$1" in
  apply)
    for p in "${PATCHES[@]}"; do
      name="$(basename "$p")"
      if git apply --check "$p" 2>/dev/null; then
        git apply "$p"
        echo "applied:  $name"
      elif git apply -R --check "$p" 2>/dev/null; then
        echo "skipped:  $name (already applied)"
      else
        echo "FAILED:   $name -- does not apply cleanly (upstream file likely changed). Resolve manually." >&2
      fi
    done
    ;;
  revert)
    for ((i=${#PATCHES[@]}-1; i>=0; i--)); do
      p="${PATCHES[$i]}"
      name="$(basename "$p")"
      if git apply -R --check "$p" 2>/dev/null; then
        git apply -R "$p"
        echo "reverted: $name"
      elif git apply --check "$p" 2>/dev/null; then
        echo "skipped:  $name (not currently applied)"
      else
        echo "FAILED:   $name -- cannot cleanly revert. Check 'git diff' manually." >&2
      fi
    done
    ;;
  status)
    for p in "${PATCHES[@]}"; do
      name="$(basename "$p")"
      if git apply --check "$p" 2>/dev/null; then
        echo "NOT applied : $name"
      elif git apply -R --check "$p" 2>/dev/null; then
        echo "applied     : $name"
      else
        echo "UNKNOWN     : $name (neither applies nor reverts cleanly right now)"
      fi
    done
    ;;
  *) usage ;;
esac
