#!/usr/bin/env bash
# Usage: finalize_outputs.sh <jobs_dir> [--judge-model MODEL] [--include-multimodal]
#                            [--include-errored] [--force] [--skip-judge]
#
# Post-processes a Harbor jobs_dir in three steps:
#   1. rescale_rewards.py — reward.txt/json in each trial from [-1,1] to [-100,100]
#   2. judge_trajectory.py — sonnet-4-6 (default) LLM-judges trajectory.json against
#      the task's rubric.json, writes report.json per trial. Runs under the OAuth
#      bridge (python -m claude_oauth.launcher), sourcing ~/.anubis/subscription.env.
#   3. generate_pass_summary.py — aggregates report.json files into pass_summary.json.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" &> /dev/null && pwd)"

# --- judge provider -------------------------------------------------------
# Two judges are available and they reach their model by different routes:
#
#   codex (default)  $DEFAULT_CODEX_JUDGE via the Codex bridge, which fronts
#                    chatgpt.com/backend-api/codex with a ChatGPT OAuth token
#                    and exposes it as /v1/chat/completions.
#   anthropic        claude-sonnet-4-6 via the Claude OAuth bridge.
#
# The default is codex by project decision. That means a machine without a live
# `codex login` cannot finalize: the bridge preflight fails in about a second
# with an actionable message rather than after a full transcript has been built.
# Roll back permanently with ANUBIS_JUDGE_PROVIDER=anthropic in
# ~/.anubis/subscription.env, or per-run with --judge-provider anthropic.
JUDGE_PROVIDER=""
_JUDGE_PROVIDER_EXPLICIT=0
JUDGE_MODEL=""
DEFAULT_ANTHROPIC_JUDGE="claude-sonnet-4-6"
# GPT-5.6 Sol. Env-overridable because the exact id is not confirmed against a
# live account -- a wrong string is then a config fix, not a code change.
DEFAULT_CODEX_JUDGE="${ANUBIS_CODEX_JUDGE_MODEL:-gpt-5.6-sol}"
EXTRA_JUDGE_ARGS=()
SKIP_JUDGE=0
JOBS_DIR=""

while [ $# -gt 0 ]; do
    case "$1" in
        --judge-model)
            JUDGE_MODEL="$2"
            shift 2
            ;;
        --judge-provider)
            JUDGE_PROVIDER="$2"
            # Tracked separately so an explicit `--judge-provider anthropic` is
            # distinguishable from the default and is not then overridden by
            # subscription.env. The reference implementation conflated them.
            _JUDGE_PROVIDER_EXPLICIT=1
            shift 2
            ;;
        --include-multimodal)
            EXTRA_JUDGE_ARGS+=("--include-multimodal")
            shift
            ;;
        --include-errored)
            EXTRA_JUDGE_ARGS+=("--include-errored")
            shift
            ;;
        --force)
            EXTRA_JUDGE_ARGS+=("--force")
            shift
            ;;
        --skip-judge)
            SKIP_JUDGE=1
            shift
            ;;
        -h|--help)
            sed -n '2,10p' "$0"
            exit 0
            ;;
        -*)
            echo "[finalize] unknown flag: $1" >&2
            exit 2
            ;;
        *)
            if [ -z "$JOBS_DIR" ]; then
                JOBS_DIR="$1"
            else
                echo "[finalize] unexpected positional: $1" >&2
                exit 2
            fi
            shift
            ;;
    esac
done

if [ -z "$JOBS_DIR" ]; then
    echo "[finalize] error: <jobs_dir> is required" >&2
    exit 2
fi
if [ ! -d "$JOBS_DIR" ]; then
    echo "[finalize] error: not a directory: $JOBS_DIR" >&2
    exit 2
fi

# Resolve the interpreter for every step below. Step 3 starts the OAuth bridge
# (`$PYTHON -m claude_oauth.launcher`), so this needs fastapi/uvicorn/httpx —
# not merely "a python3".
#
# An explicit PYTHON= always wins. Otherwise prefer scripts/.venv, then the
# harness .venv, which already carries the bridge deps now that these scripts
# live inside the harness. This is the same ladder run-with-subscription.sh
# uses; finalize was missing the middle rung, so on a checkout without
# scripts/.venv it dropped straight to the system interpreter. That python has
# no httpx, so judge_trajectory.py died on import and the whole grading chain
# silently degraded: no report.json -> no pass_summary.json -> empty
# judge_lines in trajectory_usage.json -> blank judge fields downstream.
if [ -n "${PYTHON:-}" ]; then
    :
elif [ -x "${SCRIPT_DIR}/.venv/bin/python3" ]; then
    PYTHON="${SCRIPT_DIR}/.venv/bin/python3"
elif [ -x "${SCRIPT_DIR}/../.venv/bin/python3" ] \
    && "${SCRIPT_DIR}/../.venv/bin/python3" -c 'import fastapi, uvicorn, httpx' 2>/dev/null; then
    PYTHON="${SCRIPT_DIR}/../.venv/bin/python3"
else
    PYTHON="$(command -v python3)"
fi

if [ -d "$JOBS_DIR/logs" ]; then
    exec > >(tee -a "$JOBS_DIR/logs/finalize.log") 2>&1
fi

echo "[finalize] jobs_dir=$JOBS_DIR"
echo "[finalize] python=$PYTHON"

# Say so up front rather than letting step 3 die on `import httpx` sixty lines
# later. Not fatal: steps 1, 2, 4 and 5 do not need the bridge deps, and
# --skip-judge is a legitimate way to run this script.
if [ "$SKIP_JUDGE" != "1" ] && ! "$PYTHON" -c 'import httpx' 2>/dev/null; then
    echo "[finalize] WARNING: $PYTHON cannot import httpx — the judge step will fail"
    echo "[finalize]          and no report.json / pass_summary.json will be produced."
    echo "[finalize]          Re-run with: PYTHON=<harness>/.venv/bin/python3 $0 $JOBS_DIR"
fi

echo "[finalize] step 1/4: rescale_rewards.py"
"$PYTHON" "${SCRIPT_DIR}/rescale_rewards.py" "$JOBS_DIR"

echo "[finalize] step 2/4: normalize_ctrf.py"
"$PYTHON" "${SCRIPT_DIR}/normalize_ctrf.py" "$JOBS_DIR"

if [ "$SKIP_JUDGE" = "1" ]; then
    echo "[finalize] step 3/4: judge_trajectory.py — SKIPPED (--skip-judge)"
else
    echo "[finalize] step 3/4: judge_trajectory.py under the OAuth bridge"
    SUBSCRIPTION_ENV="${HOME}/.anubis/subscription.env"
    if [ -f "$SUBSCRIPTION_ENV" ]; then
        set -a
        # shellcheck disable=SC1090
        . "$SUBSCRIPTION_ENV"
        set +a
    fi
    # subscription.env may set ANUBIS_JUDGE_PROVIDER; it only wins when the
    # caller did not pass --judge-provider explicitly.
    if [ "$_JUDGE_PROVIDER_EXPLICIT" -eq 0 ]; then
        JUDGE_PROVIDER="${ANUBIS_JUDGE_PROVIDER:-codex}"
    fi

    case "$JUDGE_PROVIDER" in
        anthropic)
            JUDGE_LAUNCHER="claude_oauth.launcher"
            JUDGE_WIRE="anthropic"
            [ -n "$JUDGE_MODEL" ] || JUDGE_MODEL="$DEFAULT_ANTHROPIC_JUDGE"
            ;;
        codex|openai)
            JUDGE_LAUNCHER="codex_oauth.launcher"
            JUDGE_WIRE="openai"
            [ -n "$JUDGE_MODEL" ] || JUDGE_MODEL="$DEFAULT_CODEX_JUDGE"
            ;;
        *)
            echo "[finalize] error: unknown --judge-provider '$JUDGE_PROVIDER' (valid: anthropic | codex)" >&2
            exit 3
            ;;
    esac

    echo "[finalize] judge: $JUDGE_MODEL via $JUDGE_PROVIDER ($JUDGE_LAUNCHER)"

    # The Claude account pool is only required for the Claude bridge. A
    # Codex-judged run must not be blocked by a credential it does not use.
    if [ "$JUDGE_WIRE" = "anthropic" ] && [ -z "${ANUBIS_CC_ACCOUNT_POOL:-}" ]; then
        echo "[finalize] error: ANUBIS_CC_ACCOUNT_POOL is empty (did $SUBSCRIPTION_ENV load?)" >&2
        exit 3
    fi
    if [ -n "${AWS_BEARER_TOKEN_BEDROCK:-}" ]; then unset AWS_BEARER_TOKEN_BEDROCK; fi
    if [ "${CLAUDE_CODE_USE_BEDROCK:-}" = "1" ]; then unset CLAUDE_CODE_USE_BEDROCK; fi

    export PYTHONPATH="${SCRIPT_DIR}${PYTHONPATH:+:${PYTHONPATH}}"

    # --container-host 127.0.0.1: judge_trajectory.py runs on the HOST (not in a
    # container), so ANTHROPIC_BASE_URL must use loopback. Launcher's default is
    # host.docker.internal, which the host itself cannot resolve (DNS failure).
    # judge_trajectory.py exits 1 when ANY trial fails to grade, but the trials
    # it DID grade still have report.json written. Under `set -e` that non-zero
    # exit killed the script before step 3, leaving a job with per-trial reports
    # and no pass_summary.json. Capture the status instead and carry on; the
    # summary step simply aggregates whatever reports exist.
    set +e
    "$PYTHON" -m "$JUDGE_LAUNCHER" \
        --container-host 127.0.0.1 \
        -- "$PYTHON" "${SCRIPT_DIR}/judge_trajectory.py" \
            --model "$JUDGE_MODEL" \
            --provider "$JUDGE_WIRE" \
            ${EXTRA_JUDGE_ARGS[@]+"${EXTRA_JUDGE_ARGS[@]}"} \
            "$JOBS_DIR"
    JUDGE_STATUS=$?
    set -e
    if [ "$JUDGE_STATUS" -ne 0 ]; then
        echo "[finalize] warning: judge exited $JUDGE_STATUS (some trials ungraded); continuing to step 3"
    fi
fi

echo "[finalize] step 4/5: generate_pass_summary.py"
"$PYTHON" "${SCRIPT_DIR}/generate_pass_summary.py" "$JOBS_DIR"

# Attribute reasoning output to thinking_tokens where the provider reports none.
# Anthropic counts reasoning in output_tokens_details.thinking_tokens; Z.ai's
# Anthropic-compatible endpoint returns it as reasoning_content and leaves that
# counter at zero, so a GLM trajectory records 0 thinking tokens while carrying
# the reasoning text. Runs before build_trajectory_usage.py so the attribution
# reaches the usage record rather than landing after it.
#
# Non-fatal: it only annotates usage metrics, never grading, so a failure here
# must not turn a graded bundle into a failed one.
# Record which provider served the run. A GLM run is driven by the Claude Code
# CLI against Z.ai's Anthropic-compatible endpoint, so agent.name reads
# "claude-code" on every route and nothing in the bundle says Z.ai was involved.
# Non-fatal: it annotates, it does not grade.
if [ -x "${SCRIPT_DIR}/annotate_agent_provider.py" ]; then
    echo "[finalize] step 4.4/5: annotate_agent_provider.py"
    "$PYTHON" "${SCRIPT_DIR}/annotate_agent_provider.py" "$JOBS_DIR" \
        || echo "[finalize] annotate_agent_provider.py exited non-zero (bundle unaffected)"
fi

if [ -x "${SCRIPT_DIR}/backfill_thinking_tokens.py" ]; then
    echo "[finalize] step 4.5/5: backfill_thinking_tokens.py"
    "$PYTHON" "${SCRIPT_DIR}/backfill_thinking_tokens.py" "$JOBS_DIR" \
        || echo "[finalize] backfill_thinking_tokens.py exited non-zero (bundle unaffected)"
fi

# Trajectory-usage records: written into the bundle, and submitted when
# ANUBIS_USAGE_API_URL is configured. Safe to re-run -- each accepted record is
# noted in trajectory_usage.sent.json, so a re-finalise (finalize_pending.sh
# sweeps bundles on every run) skips it instead of duplicating a billing row.
# Deliberately last and non-fatal: this is metadata about a run that already
# happened, so a failure here must never turn a graded bundle into a failed one.
echo "[finalize] step 5/5: build_trajectory_usage.py"
# Prefer an interpreter that can import litellm: judge_cost_usd is priced from
# litellm's table (the same source harbor uses for agent cost), and the scripts
# venv does not carry it. Falls back to $PYTHON, which just leaves the cost null.
_USAGE_PYTHON="$PYTHON"
for _cand in "${SCRIPT_DIR}/../.venv/bin/python3" "$PYTHON"; do
    if [ -x "$_cand" ] && "$_cand" -c 'import litellm' 2>/dev/null; then
        _USAGE_PYTHON="$_cand"
        break
    fi
done
_USAGE_ARGS=("$JOBS_DIR" -o "$JOBS_DIR/trajectory_usage.json")
if [ -n "${ANUBIS_USAGE_API_URL:-}" ]; then
    _USAGE_ARGS+=(--post)
else
    echo "[finalize] ANUBIS_USAGE_API_URL unset — writing the record locally, not submitting"
fi
"$_USAGE_PYTHON" "${SCRIPT_DIR}/build_trajectory_usage.py" "${_USAGE_ARGS[@]}" \
    || echo "[finalize] warning: trajectory usage step failed (grading is unaffected)"

echo "[finalize] done. bundle: $JOBS_DIR"
