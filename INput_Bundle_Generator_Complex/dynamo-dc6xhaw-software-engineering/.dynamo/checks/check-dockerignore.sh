#!/bin/bash
# A non-trivial build context (the environment/ dir has a source/data subtree) must
# ship a .dockerignore so .git, caches, venvs, and editor metadata aren't COPYed in.
set -u
FAILED=0
for task_dir in "$@"; do
  envdir="$task_dir/environment"
  [ -d "$envdir" ] || continue
  # non-trivial = at least one subdirectory besides the Dockerfile
  if find "$envdir" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | grep -q .; then
    if [ ! -f "$envdir/.dockerignore" ]; then
      echo "FAIL $envdir: non-trivial build context (has subdirectories) but no .dockerignore"
      FAILED=1
    fi
  fi
done
exit $FAILED
