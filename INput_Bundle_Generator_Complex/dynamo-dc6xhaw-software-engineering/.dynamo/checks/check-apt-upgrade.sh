#!/bin/bash
# `apt-get upgrade` / `apt upgrade` defeats digest pinning by pulling whatever the
# mirror has today — forbidden in task Dockerfiles.
set -u
FAILED=0
for task_dir in "$@"; do
  for df in "$task_dir/environment/Dockerfile" "$task_dir/tests/Dockerfile"; do
    [ -f "$df" ] || continue
    if grep -nE 'apt(-get)?[[:space:]]+(.*[[:space:]])?upgrade\b' "$df" >/dev/null; then
      echo "FAIL $df: 'apt upgrade' is not allowed (it breaks reproducible pinned builds)"
      FAILED=1
    fi
  done
done
exit $FAILED
