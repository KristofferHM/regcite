#!/usr/bin/env bash
# PostToolUse on Edit|Write: ruff format, ruff check --fix, and format again (a fix such as a
# removed import can leave the file unformatted), on the one edited .py file.
# Reads the hook's JSON on stdin. Silent and exit 0 when clean or not a .py file; exit 2, with
# ruff's report on stderr (which Claude reads), only when ruff fails on what it cannot fix.
set -u
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
file="$(uv run --quiet python -c 'import json, sys
print(json.load(sys.stdin).get("tool_input", {}).get("file_path", ""))')" || exit 0
case "$file" in *.py) ;; *) exit 0 ;; esac
[ -f "$file" ] || exit 0
for step in "format --quiet" "check --fix --quiet" "format --quiet"; do
  # shellcheck disable=SC2086  # $step is two or three words on purpose
  if ! out="$(uv run --quiet ruff $step "$file" 2>&1)"; then
    printf 'ruff %s %s:\n%s\n' "${step%% *}" "$file" "$out" >&2
    exit 2
  fi
done
exit 0
