#!/usr/bin/env bash
# GLM cohort, part 2: the remaining six tasks.
#
# Order is deliberate. toolchain-build-repair carries its own test_weights.json
# and is the last task that measures independently; the five after it share one
# weights file with vault-nonce and reminder-store, so their test percentages
# are expected to come back near-identical. Their trajectories and rubric
# scores are still real, and re-grading against corrected weights later needs
# only finalize_outputs.sh --force, not another agent run.
set -uo pipefail

HARNESS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CORPUS="$(cd "$HARNESS/../forge_tasks" && pwd)"
OUT="$HARNESS/Output_GLM"
mkdir -p "$OUT"

TASKS=(
  55b4f93f-d30a-5177-9407-aff54061ee18   # toolchain-build-repair   (unique weights)
  6ea82877-fe76-533d-9e37-18c7b8589908   # resolver-cache-recovery  (shared)
  80896439-009c-5768-b7e6-c611d17ebc4f   # crashdump-trace-recovery (shared)
  b50192f5-5f0a-5d87-a382-2af7d6da609b   # daemon-journal-recovery  (shared)
  d32ec5c5-4060-55be-aeee-5b6622da638a   # archive-index-recovery   (shared)
  db28cee6-6fab-5e1e-a7d3-e1b6a3398eb2   # catalog-shard-recovery   (shared)
)

# Refuse to start while part 1 is still going: two harbor jobs would race for
# the same Z.ai quota window and each would look like the other's exhaustion.
if pgrep -f 'run_glm_batch\.sh' >/dev/null 2>&1; then
    echo "[batch2] refusing to start: run_glm_batch.sh is still running" >&2
    exit 1
fi

echo "[batch2] $(date '+%F %T') starting ${#TASKS[@]} task(s) -> $OUT"
for u in "${TASKS[@]}"; do
    echo "[batch2] $(date '+%F %T') === $u ==="
    "$HARNESS/scripts/anubis-run" -o "$OUT" "$CORPUS/$u" 8 -n 3 --model glm "$@"
    rc=$?
    echo "[batch2] $(date '+%F %T') $u exit=$rc"
    [ "$rc" -ne 0 ] && echo "[batch2] WARNING: $u exited non-zero; continuing"
    # Stop early if quota died: every later task would write a bundle that
    # logs "all 0 trial(s) completed cleanly", which reads as success.
    if grep -qs 'accounts exhausted\|EXHAUSTED' "$OUT"/*/logs/*.log; then
        echo "[batch2] ABORTING: provider quota exhausted; remaining tasks skipped" >&2
        break
    fi
done

echo "[batch2] $(date '+%F %T') done. Integrity across the cohort:"
for d in "$OUT"/*/; do
    n=$(basename "$d")
    i=$(grep -h 'INTEGRITY' "$d/logs/wrapper.log" 2>/dev/null | sed 's/.*INTEGRITY: //')
    printf '  %-34s %s\n' "$n" "${i:-not finalized}"
done
