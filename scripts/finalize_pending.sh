#!/usr/bin/env bash
# Usage: finalize_pending.sh <jobs_dir> [--judge-model MODEL] [--skip-judge] [-q]
#
# Scans <jobs_dir> for any completed Harbor job (result.json with finished_at)
# that has NOT been finalized yet (pass_summary.json missing), and runs
# finalize_outputs.sh on each. Idempotent — jobs with pass_summary.json are
# skipped. Safe to run repeatedly. Designed to catch bundles produced by bare
# `harbor run` (which does not fire the wrapper's post-run finalize hook).
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" &> /dev/null && pwd)"

JOBS_DIR=""
QUIET=0
FORWARD_ARGS=()

while [ $# -gt 0 ]; do
    case "$1" in
        -h|--help)
            sed -n '2,7p' "$0"
            exit 0
            ;;
        -q|--quiet)
            QUIET=1
            shift
            ;;
        --judge-model|--include-multimodal|--force|--skip-judge)
            FORWARD_ARGS+=("$1")
            if [ "$1" = "--judge-model" ] && [ $# -ge 2 ]; then
                FORWARD_ARGS+=("$2")
                shift
            fi
            shift
            ;;
        -*)
            echo "[finalize_pending] unknown flag: $1" >&2
            exit 2
            ;;
        *)
            if [ -z "$JOBS_DIR" ]; then
                JOBS_DIR="$1"
            else
                echo "[finalize_pending] unexpected positional: $1" >&2
                exit 2
            fi
            shift
            ;;
    esac
done

if [ -z "$JOBS_DIR" ]; then
    echo "[finalize_pending] error: <jobs_dir> is required" >&2
    exit 2
fi
if [ ! -d "$JOBS_DIR" ]; then
    [ "$QUIET" = "1" ] || echo "[finalize_pending] $JOBS_DIR does not exist; nothing to do"
    exit 0
fi

# Same ladder as finalize_outputs.sh (which this script shells out to): explicit
# PYTHON wins, then scripts/.venv, then the harness .venv. Without the middle
# rung a checkout with no scripts/.venv silently lands on the system
# interpreter. The helpers invoked here are stdlib-only, so unlike
# finalize_outputs.sh this is not gated on the bridge deps being importable —
# preferring the harness venv is simply the better default.
if [ -n "${PYTHON:-}" ]; then
    :
elif [ -x "${SCRIPT_DIR}/.venv/bin/python3" ]; then
    PYTHON="${SCRIPT_DIR}/.venv/bin/python3"
elif [ -x "${SCRIPT_DIR}/../.venv/bin/python3" ]; then
    PYTHON="${SCRIPT_DIR}/../.venv/bin/python3"
else
    PYTHON="$(command -v python3)"
fi

# A finalized bundle keeps its job-level files in trajectory/<model>/ (see
# reshape_trajectories.py), so both locations are consulted. Looking only at
# the job root would be right by accident today -- restructuring happens only
# after pass_summary.json exists -- but would silently stop finding work the
# moment that ordering changed.
_bundle_file() {  # <job dir> <file name> -> path on stdout, empty if absent
    if [ -f "$1/$2" ]; then
        printf '%s\n' "$1/$2"
        return 0
    fi
    local _hit
    for _hit in "$1"/trajectory/*/"$2"; do
        [ -f "$_hit" ] && { printf '%s\n' "$_hit"; return 0; }
    done
    return 0
}

_pending=()
for _job in "$JOBS_DIR"/*/; do
    _job="${_job%/}"
    [ -d "$_job" ] || continue
    _result="$(_bundle_file "$_job" result.json)"
    [ -n "$_result" ] || continue
    [ -n "$(_bundle_file "$_job" pass_summary.json)" ] && continue
    _finished=$("$PYTHON" -c "
import json,sys
try:
    d=json.load(open(sys.argv[1]))
    print('yes' if d.get('finished_at') else 'no')
except Exception:
    print('no')
" "$_result" 2>/dev/null)
    [ "$_finished" = "yes" ] && _pending+=("$_job")
done

if [ ${#_pending[@]} -eq 0 ]; then
    [ "$QUIET" = "1" ] || echo "[finalize_pending] no pending bundles in $JOBS_DIR"
    exit 0
fi

[ "$QUIET" = "1" ] || echo "[finalize_pending] found ${#_pending[@]} pending bundle(s) in $JOBS_DIR"

_ok=0
_fail=0
for _job in "${_pending[@]}"; do
    [ "$QUIET" = "1" ] || echo "[finalize_pending] finalizing: $_job"
    if bash "${SCRIPT_DIR}/finalize_outputs.sh" ${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"} "$_job"; then
        _ok=$((_ok + 1))
        if [ -x "${SCRIPT_DIR}/aggregate_logs.py" ]; then
            "$PYTHON" "${SCRIPT_DIR}/aggregate_logs.py" "$_job" ${QUIET:+-q} 2>/dev/null || true
        fi
        if [ -x "${SCRIPT_DIR}/reshape_trajectories.py" ]; then
            "$PYTHON" "${SCRIPT_DIR}/reshape_trajectories.py" "$_job" ${QUIET:+-q} 2>/dev/null || true
        fi
    else
        _fail=$((_fail + 1))
        echo "[finalize_pending] warn: finalize failed for $_job" >&2
    fi
done

[ "$QUIET" = "1" ] || echo "[finalize_pending] done: $_ok ok, $_fail failed"
[ $_fail -eq 0 ]
