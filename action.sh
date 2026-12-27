#!/usr/bin/env bash
# Compare two versions, then decide whether the pull request may merge. action.yml sets the variables.
set -euo pipefail

# No EXIT trap: with one, bash 3.2 (macOS) can exit 0 after `set -u` stops the script.
comparison=$(mktemp "${TMPDIR:-/tmp}/evalkit.XXXXXX")

# The checkout belongs to the pull request: -P and PYTHONPATH keep its files from replacing our modules.
export PYTHONPATH="$GITHUB_ACTION_PATH"

# `--name=value` and `--` keep a value that starts with a dash from being read as an option.
status=0
python3 -P -m evalkit compare --json --baseline="$BASELINE" --candidate="$CANDIDATE" --target="${TARGET:-10}" \
  -- "$RESULTS" > "$comparison" &&
  python3 -P -m evalkit gate "$comparison" || status=$?
rm -f "$comparison"
exit "$status"
