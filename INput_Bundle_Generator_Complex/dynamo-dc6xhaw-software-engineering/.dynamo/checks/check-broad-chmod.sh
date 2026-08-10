#!/bin/bash
# Broad recursive chmod (e.g. `chmod -R 755 /app`) rewrites metadata for every COPYed
# file and inflates the layer. chmod only the specific files that need a mode change.
set -u
FAILED=0
for task_dir in "$@"; do
  for df in "$task_dir/environment/Dockerfile" "$task_dir/tests/Dockerfile"; do
    [ -f "$df" ] || continue
    if grep -nE 'chmod[[:space:]]+(-[a-zA-Z]*R|--recursive)' "$df" >/dev/null; then
      echo "FAIL $df: broad recursive chmod found — chmod only the specific files that need it"
      grep -nE 'chmod[[:space:]]+(-[a-zA-Z]*R|--recursive)' "$df" | sed 's/^/    /'
      FAILED=1
    fi
  done
done
exit $FAILED
