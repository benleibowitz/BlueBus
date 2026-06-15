#!/usr/bin/env bash
# PostToolUse hook: run cppcheck on edited BlueBus firmware C/H files.
# Advisory only — always exits 0 so it never blocks an edit. Findings go to stderr.
set -uo pipefail

input="$(cat)"

# Extract the edited file path from the tool_input JSON.
file="$(printf '%s' "$input" | python3 -c \
  'import sys,json; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' \
  2>/dev/null || true)"
[ -z "$file" ] && exit 0

# Only care about firmware C/H sources.
case "$file" in
  *firmware/*.c|*firmware/*.h) ;;
  *) exit 0 ;;
esac
[ -f "$file" ] || exit 0

if ! command -v cppcheck >/dev/null 2>&1; then
  echo "[cppcheck hook] cppcheck not installed — skipping static analysis." >&2
  echo "[cppcheck hook] Install with: sudo apt install cppcheck" >&2
  exit 0
fi

out="$(cppcheck --enable=warning,style,performance,portability \
  --inline-suppr --std=c99 --language=c --quiet "$file" 2>&1 || true)"

if [ -n "$out" ]; then
  echo "[cppcheck] findings for $file:" >&2
  printf '%s\n' "$out" >&2
else
  echo "[cppcheck] clean: $file" >&2
fi
exit 0
