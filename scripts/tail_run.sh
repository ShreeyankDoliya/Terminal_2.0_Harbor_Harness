#!/usr/bin/env bash
# Usage: tail_run.sh [<job_dir>]
#
# Follows every log stream a live Harbor run is producing so a second terminal
# gets full visibility while the wrapper's foreground shows only a spinner.
# When called with no argument, picks the most recently modified job dir under
# ./Output/. Uses `tail -F` (macOS BSD tail) so files that don't exist yet
# start streaming the moment harbor creates them.
set -euo pipefail

HARNESS_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." &> /dev/null && pwd)"

case "${1:-}" in
    -h|--help)
        sed -n '2,8p' "$0"
        exit 0
        ;;
esac

JOB_DIR="${1:-}"
if [ -z "$JOB_DIR" ]; then
    JOB_DIR="$(ls -1td "$HARNESS_ROOT"/Output/*/ 2>/dev/null | head -n1 || true)"
    JOB_DIR="${JOB_DIR%/}"
fi
if [ -z "$JOB_DIR" ] || [ ! -d "$JOB_DIR" ]; then
    echo "tail_run: no job dir given and none found under Output/" >&2
    echo "usage: tail_run.sh [<job_dir>]" >&2
    exit 1
fi

echo ">>> tailing $JOB_DIR"

FILES=()

# Job-level. All appear immediately when harbor materialises the job dir.
# job.log moves into trajectory/<model>/ once the bundle is finalized, so both
# spellings are offered; the missing one is skipped by the existing -f test.
for name in job.log trajectory/*/job.log logs/wrapper.log logs/bridge.log logs/finalize.log; do
    FILES+=("$JOB_DIR/$name")
done

# Per-trial. Harbor names trials <task>__<hash>; glob picks up new ones as
# they appear. If none exist yet, tail -F will retry until they do.
shopt -s nullglob
for trial in "$JOB_DIR"/*/; do
    trial="${trial%/}"
    case "$(basename "$trial")" in
        logs) continue ;;
    esac
    for name in trial.log agent/claude-code.txt verifier/test-stdout.txt; do
        FILES+=("$trial/$name")
    done
done

# tail -F retries on missing files and follows through renames, so trials
# created after this script starts are picked up on the next inotify tick.
exec tail -F "${FILES[@]}"
