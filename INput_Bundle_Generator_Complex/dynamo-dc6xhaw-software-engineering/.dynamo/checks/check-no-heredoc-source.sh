#!/bin/bash
# Source/data files must be real files COPYed into the image, not embedded in the
# Dockerfile via a heredoc (e.g. `RUN cat >/app/foo.py <<'EOF' ... EOF`), which is
# un-lintable, un-diffable, and impossible to test outside the container.
set -u
FAILED=0
for task_dir in "$@"; do
  for df in "$task_dir/environment/Dockerfile" "$task_dir/tests/Dockerfile"; do
    [ -f "$df" ] || continue
    # a line that redirects (cat/tee/printf) into a file AND opens a heredoc
    if grep -nE '(cat|tee|printf)[^<]*>[^<]*<<-?[[:space:]]*[A-Za-z'"'"'"]' "$df" >/dev/null; then
      echo "FAIL $df: source embedded via heredoc (cat/tee > file <<EOF). Put it in a real file and COPY it."
      grep -nE '(cat|tee|printf)[^<]*>[^<]*<<-?[[:space:]]*[A-Za-z'"'"'"]' "$df" | sed 's/^/    /'
      FAILED=1
    fi
  done
done
exit $FAILED
