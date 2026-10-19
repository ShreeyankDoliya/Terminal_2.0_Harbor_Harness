#!/usr/bin/env bash
# _kiro_run_and_finalize.sh — inner script run under kiro_oauth.launcher.
#
# Called by run-with-kiro-subscription.sh after the Kiro OAuth bridge is up
# and healthy. Executes `harbor run` with the args forwarded by the wrapper,
# then post-processes the resulting jobs_dir while the bridge is still up so
# the trajectory judge (gpt-5.6-sol by default) can reach it as an
# OpenAI-compatible endpoint.
#
# Post-processing mirrors scripts/finalize_outputs.sh:
#   1. rescale_rewards.py          — rewards rescaled per-trial
#   2. normalize_ctrf.py           — ctrf.json normalized per-trial
#   3. judge_trajectory.py         — LLM judge over trajectory + rubric
#   4. generate_pass_summary.py    — aggregate report.json into pass_summary.json
#   4.5. backfill_thinking_tokens  — attribute reasoning tokens (non-fatal)
#   5. build_trajectory_usage.py --post — POST trajectory_usage to Odoo
#
# Env (set by the wrapper via `export` before launcher invocation):
#   KIRO_WRAPPER_SCRIPT_DIR    absolute path to scripts/
#   KIRO_WRAPPER_PYTHON        interpreter for post-processing
#   KIRO_WRAPPER_OUTPUT_DIR    absolute path harbor writes under (-o)
#   KIRO_WRAPPER_PRE_RUN_DIRS  '|'-joined names present before harbor started
#   KIRO_WRAPPER_JUDGE_MODEL   e.g. gpt-5.6-sol (empty => skip judge step)
#
# Env (set by kiro_oauth.launcher before invoking this script):
#   ANUBIS_KIRO_BRIDGE_URL           http://127.0.0.1:<port>   (host loopback)
#   ANUBIS_KIRO_BRIDGE_CONTAINER_URL http://host.docker.internal:<port>
#   ANUBIS_KIRO_BRIDGE_SECRET        shared bridge secret
#   OPENAI_API_BASE / OPENAI_BASE_URL / OPENAI_API_KEY (defaulted to container URL)
#
# Post-processing failures are non-fatal: the exit code is harbor's exit code
# so a successful trajectory run is never masked by a missing report.
set -u -o pipefail

_ok()   { printf '\033[32m[kiro-finalize]\033[0m %s\n' "$*"; }
_warn() { printf '\033[33m[kiro-finalize]\033[0m %s\n' "$*"; }
_err()  { printf '\033[31m[kiro-finalize]\033[0m %s\n' "$*" >&2; }

SCRIPT_DIR="${KIRO_WRAPPER_SCRIPT_DIR:-}"
PYTHON="${KIRO_WRAPPER_PYTHON:-}"
OUTPUT_DIRS="${KIRO_WRAPPER_OUTPUT_DIRS:-}"  # pipe-separated list of candidate dirs
OUTPUT_DIR="${KIRO_WRAPPER_OUTPUT_DIR:-}"    # single dir (legacy fallback)
PRE_RUN_DIRS="${KIRO_WRAPPER_PRE_RUN_DIRS:-}"
JUDGE_MODEL="${KIRO_WRAPPER_JUDGE_MODEL:-}"

if [ -z "$SCRIPT_DIR" ] || [ -z "$PYTHON" ]; then
    _err "KIRO_WRAPPER_SCRIPT_DIR / KIRO_WRAPPER_PYTHON not set"
    exit 2
fi

# ------- Step 0: run harbor ------------------------------------------------
_ok "harbor run $*"
set +e
harbor run "$@"
HARBOR_EXIT=$?
set -e
_ok "harbor exited with status $HARBOR_EXIT"

# ------- Locate jobs_dir --------------------------------------------------
# If OUTPUT_DIRS is set (from wrapper), scan all candidate dirs.
# Otherwise fall back to single OUTPUT_DIR (backward compat).
if [ -z "$OUTPUT_DIRS" ]; then
    if [ -n "$OUTPUT_DIR" ] && [ -d "$OUTPUT_DIR" ]; then
        OUTPUT_DIRS="$OUTPUT_DIR"
    else
        _warn "OUTPUT_DIRS and OUTPUT_DIR not resolvable; skipping post-processing"
        exit "$HARBOR_EXIT"
    fi
fi

# A fresh run adds exactly one new top-level dir (the timestamped bundle).
# Diff against the pre-run snapshot to find it, taking the newest by mtime
# as a tiebreak if more than one appeared (concurrent runs, cleanup, etc.).
JOBS_DIR=""
JOBS_DIR_MTIME=0
_old_ifs="$IFS"; IFS='|'
read -r -a _pre_arr <<< "$PRE_RUN_DIRS"
IFS="$_old_ifs"

# Iterate across all candidate output directories
IFS='|'
for _od in $OUTPUT_DIRS; do
    IFS="$_old_ifs"  # Reset IFS for nested loop
    [ -d "$_od" ] || continue
    for d in "$_od"/*/; do
        [ -d "$d" ] || continue
        name="$(basename "$d")"
        is_new=1
        for prev in "${_pre_arr[@]:-}"; do
            if [ "$prev" = "$name" ]; then is_new=0; break; fi
        done
        if [ "$is_new" = "1" ]; then
            m="$(stat -f %m "$d" 2>/dev/null || stat -c %Y "$d" 2>/dev/null || echo 0)"
            if [ "$m" -gt "$JOBS_DIR_MTIME" ]; then
                JOBS_DIR="${d%/}"
                JOBS_DIR_MTIME="$m"
            fi
        fi
    done
done
IFS="$_old_ifs"

if [ -z "$JOBS_DIR" ] || [ ! -d "$JOBS_DIR" ]; then
    _warn "could not locate new jobs_dir under ($OUTPUT_DIRS); skipping post-processing"
    exit "$HARBOR_EXIT"
fi
_ok "jobs_dir: $JOBS_DIR"

# ------- Point OpenAI-compatible env at the host loopback -----------------
# Launcher defaults OPENAI_API_BASE to the CONTAINER URL (host.docker.internal)
# because that is what the agent inside the container needs. Post-processing
# runs on the HOST, which cannot resolve host.docker.internal, so override to
# the launcher's loopback URL. OPENAI_API_KEY stays as the bridge secret.
if [ -n "${ANUBIS_KIRO_BRIDGE_URL:-}" ]; then
    export OPENAI_API_BASE="$ANUBIS_KIRO_BRIDGE_URL"
    export OPENAI_BASE_URL="$ANUBIS_KIRO_BRIDGE_URL"
fi

# ------- Step 1: rescale rewards ------------------------------------------
_ok "step 1/5: rescale_rewards.py"
"$PYTHON" "$SCRIPT_DIR/rescale_rewards.py" "$JOBS_DIR" \
    || _warn "rescale_rewards.py exited non-zero (non-fatal)"

# ------- Step 2: normalize ctrf -------------------------------------------
_ok "step 2/5: normalize_ctrf.py"
"$PYTHON" "$SCRIPT_DIR/normalize_ctrf.py" "$JOBS_DIR" \
    || _warn "normalize_ctrf.py exited non-zero (non-fatal)"

# ------- Step 3: judge trajectory -----------------------------------------
if [ -z "$JUDGE_MODEL" ]; then
    _warn "step 3/5: judge_trajectory.py SKIPPED (no --judge-with model given)"
else
    _ok "step 3/5: judge_trajectory.py (model=$JUDGE_MODEL via Kiro bridge)"
    set +e
    "$PYTHON" "$SCRIPT_DIR/judge_trajectory.py" \
        --model "$JUDGE_MODEL" \
        --provider openai \
        "$JOBS_DIR"
    JUDGE_STATUS=$?
    set -e
    if [ "$JUDGE_STATUS" -ne 0 ]; then
        _warn "judge_trajectory.py exited $JUDGE_STATUS (some trials ungraded); continuing"
    fi
fi

# ------- Step 4: generate pass_summary.json -------------------------------
_ok "step 4/5: generate_pass_summary.py"
"$PYTHON" "$SCRIPT_DIR/generate_pass_summary.py" "$JOBS_DIR" \
    || _warn "generate_pass_summary.py exited non-zero (non-fatal)"

# ------- Step 4.5: backfill thinking tokens (optional) --------------------
if [ -x "$SCRIPT_DIR/backfill_thinking_tokens.py" ]; then
    _ok "step 4.5/5: backfill_thinking_tokens.py"
    "$PYTHON" "$SCRIPT_DIR/backfill_thinking_tokens.py" "$JOBS_DIR" \
        || _warn "backfill_thinking_tokens.py exited non-zero (non-fatal)"
fi

# ------- Step 5: build & submit trajectory_usage --------------------------
_ok "step 5/5: build_trajectory_usage.py"
# --no-account-subscription: the Claude-account fallback for subscription_id
# describes the Claude route, not Kiro (and refreshes an unrelated token).
USAGE_ARGS=("$JOBS_DIR" -o "$JOBS_DIR/trajectory_usage.json" --no-account-subscription)
if [ -n "${ANUBIS_USAGE_API_URL:-}" ]; then
    USAGE_ARGS+=(--post)
    _ok "will POST trajectory_usage to $ANUBIS_USAGE_API_URL"
else
    _warn "ANUBIS_USAGE_API_URL unset — writing trajectory_usage.json locally only"
fi

# Prefer a Python that can import litellm (for judge_cost_usd pricing);
# fall back to KIRO_WRAPPER_PYTHON, which just leaves the cost null.
USAGE_PYTHON="$PYTHON"
for _cand in "$SCRIPT_DIR/../.venv/bin/python3" "$PYTHON"; do
    if [ -x "$_cand" ] && "$_cand" -c 'import litellm' 2>/dev/null; then
        USAGE_PYTHON="$_cand"
        break
    fi
done
"$USAGE_PYTHON" "$SCRIPT_DIR/build_trajectory_usage.py" "${USAGE_ARGS[@]}" \
    || _warn "build_trajectory_usage.py exited non-zero (non-fatal; grading unaffected)"

# ------- Step 6: bundle layout + deliverables (as run-with-subscription.sh) -
# Order matters: logs are aggregated and trials reshaped into
# trajectory/<model>/Run <N>/ before the job is renamed after its task, and
# deliverables are built last from the finished bundle.
JOBS_ROOT="$(dirname "$JOBS_DIR")"
_ok "step 6/6: aggregate_logs / reshape_trajectories / name_job_by_task / build_deliverables / package_rfp_bundles"
"$PYTHON" "$SCRIPT_DIR/aggregate_logs.py" "$JOBS_DIR" \
    || _warn "aggregate_logs.py exited non-zero (non-fatal)"

_n_err=$(find "$JOBS_DIR" -maxdepth 2 -name exception.txt 2>/dev/null | wc -l | tr -d ' ')
_n_ok=$(find "$JOBS_DIR" -maxdepth 3 -path '*/verifier/reward.json' 2>/dev/null | wc -l | tr -d ' ')
if [ "$_n_err" -gt 0 ]; then
    _warn "INTEGRITY: $_n_err trial(s) errored; their 0.0 is an infrastructure failure, not a score."
else
    _ok "INTEGRITY: all $_n_ok trial(s) completed cleanly"
fi
if [ -f "$JOBS_DIR/pass_summary.json" ]; then
    _ok "summary: $JOBS_DIR/pass_summary.json"
else
    _warn "no pass_summary.json was produced for $JOBS_DIR"
fi

"$PYTHON" "$SCRIPT_DIR/reshape_trajectories.py" "$JOBS_DIR" --quiet \
    || _warn "reshape_trajectories.py exited non-zero (non-fatal)"

_named="$("$PYTHON" "$SCRIPT_DIR/name_job_by_task.py" "$JOBS_DIR" --apply 2>&1)" \
    || _warn "name_job_by_task.py exited non-zero (job left under its original name)"
if [ -n "$_named" ]; then
    printf '%s\n' "$_named"
fi
_slug="$(printf '%s\n' "$_named" | sed -n 's/^\[name_job\] .* -> \(.*\)$/\1/p' | head -1)"
if [ -n "$_slug" ] && [ -d "$JOBS_ROOT/$_slug" ] && [ ! -d "$JOBS_DIR" ]; then
    JOBS_DIR="$JOBS_ROOT/$_slug"
fi

"$PYTHON" "$SCRIPT_DIR/build_deliverables.py" "$JOBS_ROOT" \
    || _warn "build_deliverables.py exited non-zero (the bundle itself is unaffected)"
"$PYTHON" "$SCRIPT_DIR/package_rfp_bundles.py" --jobs "$JOBS_ROOT" \
    || _warn "package_rfp_bundles.py exited non-zero (the bundle itself is unaffected)"

_ok "finalize complete. jobs_dir=$JOBS_DIR  harbor_exit=$HARBOR_EXIT"
exit "$HARBOR_EXIT"
