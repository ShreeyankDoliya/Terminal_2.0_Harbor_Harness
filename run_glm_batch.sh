#!/usr/bin/env bash
# Run a GLM cohort into its own output root, detached-safe.
#
# Paths are resolved up front so nohup/& cannot inherit a stale cwd, and each
# task's exit status is recorded: a task that dies mid-batch must not look the
# same as one that finished, and `all 0 trial(s) completed cleanly` in a bundle
# reads like success when it actually means quota ran out.
set -uo pipefail

HARNESS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CORPUS="$(cd "$HARNESS/../forge_tasks" && pwd)"
OUT="$HARNESS/Output_GLM"
mkdir -p "$OUT"

TASKS=(
  0dca64cf-277d-57a3-86cb-7229a34f87fe
  28a5e9c3-0169-57f6-a810-d36a6a7db9d4
  51304c02-f33c-59fb-b8d5-67a79001c3e8
)

echo "[batch] $(date '+%F %T') starting ${#TASKS[@]} task(s) -> $OUT"
for u in "${TASKS[@]}"; do
    echo "[batch] $(date '+%F %T') === $u ==="
    "$HARNESS/scripts/anubis-run" -o "$OUT" "$CORPUS/$u" 8 -n 3 --model glm "$@"
    rc=$?
    echo "[batch] $(date '+%F %T') $u exit=$rc"
    [ "$rc" -ne 0 ] && echo "[batch] WARNING: $u exited non-zero; continuing"
done

echo "[batch] $(date '+%F %T') all done. Integrity check:"
grep -h 'INTEGRITY' "$OUT"/*/logs/wrapper.log 2>/dev/null || echo "[batch] no wrapper logs found"
