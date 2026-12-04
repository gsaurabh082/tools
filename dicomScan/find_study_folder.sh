#!/usr/bin/env bash
# Find which folder(s) contain a given StudyInstanceUID, searching recursively under a root folder.
# Works regardless of file extension (.dcm, no extension, etc.) -- does a raw text search for the
# UID inside each file rather than relying on filename conventions or a DICOM parser.
#
# Usage:
#   ./find_study_folder.sh "<root_folder>" "<StudyInstanceUID>"
#   ./find_study_folder.sh                     (prompts for both interactively)

set -uo pipefail

ROOT="${1:-}"
STUDY_UID="${2:-}"

if [ -z "$ROOT" ]; then
    read -rp "Paste/type the FOLDER PATH to search, then press Enter: " ROOT
fi
# strip surrounding quotes if pasted with them
ROOT="${ROOT%\"}"
ROOT="${ROOT#\"}"

if [ -z "$ROOT" ]; then
    echo "No folder entered. Exiting."
    exit 1
fi

if [ ! -d "$ROOT" ]; then
    echo "ERROR: folder not found: $ROOT"
    exit 1
fi

if [ -z "$STUDY_UID" ]; then
    read -rp "Paste/type the StudyInstanceUID to search for, then press Enter: " STUDY_UID
fi

if [ -z "$STUDY_UID" ]; then
    echo "No StudyInstanceUID entered. Exiting."
    exit 1
fi

echo
echo "Searching \"$ROOT\" for $STUDY_UID"
echo "(scans every file under that folder -- can take a while on large folders)"
echo "---- output below ----"
echo

START=$(date +%s)
TMP_MATCHES=$(mktemp)

# -P 4: search up to 4 files in parallel (I/O bound work, helps a lot on slow/networked folders)
find "$ROOT" -type f -print0 2>/dev/null | xargs -0 -P 4 grep -l -- "$STUDY_UID" 2>/dev/null > "$TMP_MATCHES"

MATCH_COUNT=$(wc -l < "$TMP_MATCHES" | tr -d ' ')
END=$(date +%s)

if [ "$MATCH_COUNT" -eq 0 ]; then
    echo "NOT FOUND under $ROOT"
else
    echo "Found $MATCH_COUNT matching file(s):"
    while IFS= read -r f; do
        echo "MATCH $f"
    done < "$TMP_MATCHES"
    echo
    echo "Folder(s) containing matches:"
    while IFS= read -r f; do
        dirname "$f"
    done < "$TMP_MATCHES" | sort | uniq -c | sort -rn
fi

echo
echo "DONE scanned_root=\"$ROOT\" matched=$MATCH_COUNT elapsed=$((END-START))s"

RESULT_FILE="$(cd "$(dirname "$0")" && pwd)/find_study_folder.result.txt"
{
    while IFS= read -r f; do echo "MATCH $f"; done < "$TMP_MATCHES"
    echo "DONE scanned_root=\"$ROOT\" matched=$MATCH_COUNT elapsed=$((END-START))s"
} > "$RESULT_FILE"
rm -f "$TMP_MATCHES"
echo "Result saved to: $RESULT_FILE"
