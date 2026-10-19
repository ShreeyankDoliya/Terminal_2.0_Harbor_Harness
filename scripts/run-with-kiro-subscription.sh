#!/usr/bin/env bash
# run-with-kiro-subscription.sh
# Wrapper that launches the kiro_oauth bridge and runs Harbor with openhands-sdk agent.
# The bridge proxies to kiro-cli acp subprocess, translating OpenAI-compatible HTTP to ACP JSON-RPC.
#
# Usage: scripts/run-with-kiro-subscription.sh -p TASK_PATH -o OUTPUT_DIR --agent openhands-sdk --model opus-5 --judge-with gpt-5.6-sol
# All non-special arguments are passed through to harbor run.

set -euo pipefail

_script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

_ok()   { printf '\033[32m[kiro-bridge]\033[0m %s\n' "$*"; }
_warn() { printf '\033[33m[kiro-bridge]\033[0m %s\n' "$*"; }
_err()  { printf '\033[31m[kiro-bridge]\033[0m %s\n' "$*" >&2; }

# --- Python ---------------------------------------------------------------
PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
    if [ -x "$_script_dir/../.venv/bin/python3" ]; then
        PYTHON="$_script_dir/../.venv/bin/python3"
    elif command -v python3 >/dev/null 2>&1; then
        PYTHON="$(command -v python3)"
    else
        _err "python3 not found"
        exit 1
    fi
fi

# --- Argument parsing and model resolution ---------------------------------
# Collect arguments; special ones are handled separately, rest pass through to harbor.
HARBOR_ARGS=()
DEFAULT_AGENT="openhands-sdk"
DEFAULT_MODEL="claude-opus-5"  # resolved form, not alias
MODEL_REQUEST=""
AGENT_NAME=""
JUDGE_MODEL="gpt-5.6-sol"   # default judge via Kiro bridge; override with --judge-with
PASS_THROUGH_ARGS=()

while [ $# -gt 0 ]; do
    case "$1" in
        --agent=*)      AGENT_NAME="${1#*=}"; shift ;;
        --agent)        AGENT_NAME="${2:-}"; shift 2 ;;
        --model=*)      MODEL_REQUEST="${1#*=}"; shift ;;
        --model)        MODEL_REQUEST="${2:-}"; shift 2 ;;
        --judge-with=*) JUDGE_MODEL="${1#*=}"; shift ;;
        --judge-with)   JUDGE_MODEL="${2:-}"; shift 2 ;;
        *)              PASS_THROUGH_ARGS+=("$1"); shift ;;
    esac
done

# Resolve model alias to literal string
if [ -z "$MODEL_REQUEST" ]; then
    MODEL_STRING="$DEFAULT_MODEL"
else
    case "$MODEL_REQUEST" in
        opus-5|opus5)       MODEL_STRING="claude-opus-5" ;;
        glm-5|glm5)         MODEL_STRING="glm-5" ;;
        gpt-5.6-sol)        MODEL_STRING="gpt-5.6-sol" ;;
        claude-*|anthropic/*) MODEL_STRING="$MODEL_REQUEST" ;;
        *)                  MODEL_STRING="$MODEL_REQUEST" ;;
    esac
fi

# Set agent to default if not provided
if [ -z "$AGENT_NAME" ]; then
    AGENT_NAME="$DEFAULT_AGENT"
fi

# Build harbor arguments with resolved values
HARBOR_ARGS=("${PASS_THROUGH_ARGS[@]}")
HARBOR_ARGS+=("--agent" "$AGENT_NAME")
HARBOR_ARGS+=("--model" "$MODEL_STRING")

_ok "model: $MODEL_STRING (kiro subscription bridge)"
_ok "agent: $AGENT_NAME"
[ -n "$JUDGE_MODEL" ] && _ok "judge: $JUDGE_MODEL"

# --- Pre-pick bridge port --------------------------------------------------
BRIDGE_PORT="${ANUBIS_KIRO_BRIDGE_PORT:-}"
if [ -z "$BRIDGE_PORT" ]; then
    BRIDGE_PORT="$("$PYTHON" - <<'PY'
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()
PY
)"
fi

_ok "bridge port: $BRIDGE_PORT"

# --- Container host -------------------------------------------------------
CONTAINER_HOST="${ANUBIS_KIRO_BRIDGE_HOST:-}"
if [ -z "$CONTAINER_HOST" ]; then
    CONTAINER_HOST="$(PYTHONPATH="$_script_dir" "$PYTHON" -c \
        'from kiro_oauth.launcher import default_container_host; print(default_container_host())')"
fi

BRIDGE_URL="http://${CONTAINER_HOST}:${BRIDGE_PORT}"
_ok "container host: $CONTAINER_HOST"

# --- openhands-sdk LLM environment (LiteLLM OpenAI-compatible) -----------
# LiteLLM needs the openai/ prefix for OpenAI-compatible endpoints
_oh_llm_model="openai/$MODEL_STRING"
_oh_llm_url="$BRIDGE_URL"
_oh_llm_key="${ANUBIS_KIRO_BRIDGE_SECRET:-}"
if [ -z "$_oh_llm_key" ]; then
    _oh_llm_key="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(24))')"
    export ANUBIS_KIRO_BRIDGE_SECRET="$_oh_llm_key"
fi

HARBOR_ARGS+=("--ae" "LLM_BASE_URL=$_oh_llm_url")
HARBOR_ARGS+=("--ae" "LLM_API_KEY=$_oh_llm_key")
HARBOR_ARGS+=("--ae" "LLM_MODEL=$_oh_llm_model")

# openhands-sdk writes its profile store under $HOME/.openhands; ensure HOME is writable
# (task.toml may run the agent as user=1000:1000 where / is not writable)
HARBOR_ARGS+=("--ae" "HOME=/tmp")

# litellm fetches its model cost map from GitHub at import time; under a task
# network allowlist that fetch fails and the warning it logs crashes litellm's
# import (circular import in litellm/_logging). Use the bundled map instead.
HARBOR_ARGS+=("--ae" "LITELLM_LOCAL_MODEL_COST_MAP=True")

# Optional: forward thinking budget if set
[ -n "${LLM_EXTENDED_THINKING_BUDGET:-}" ] && HARBOR_ARGS+=("--ae" "LLM_EXTENDED_THINKING_BUDGET=$LLM_EXTENDED_THINKING_BUDGET")

_ok "openhands env: LLM_MODEL=$_oh_llm_model LLM_BASE_URL=$_oh_llm_url"

# --- Verifier environment (rewardkit judge on Kiro bridge) ------------------
if [ -n "$JUDGE_MODEL" ]; then
    HARBOR_ARGS+=("--ve" "REWARDKIT_JUDGE=$JUDGE_MODEL")
    HARBOR_ARGS+=("--ve" "OPENAI_API_BASE=$_oh_llm_url")
    HARBOR_ARGS+=("--ve" "OPENAI_API_KEY=$_oh_llm_key")
    _ok "verifier judge: $JUDGE_MODEL via Kiro bridge"
fi

# --- Agent reachability + resilience --------------------------------------
# The agent reaches the bridge at $CONTAINER_HOST; tasks with an agent
# allowlist block it unless it is added for the agent phase.
_has_agent_host=0
for _a in "${HARBOR_ARGS[@]}"; do
    [ "$_a" = "$CONTAINER_HOST" ] && _has_agent_host=1
done
[ "$_has_agent_host" = 1 ] || HARBOR_ARGS+=("--allow-agent-host" "$CONTAINER_HOST")
# Transient Kiro throttles surface as retryable 429/5xx from the bridge;
# give the agent more retries than the SDK default of 5.
HARBOR_ARGS+=("--ae" "LLM_NUM_RETRIES=${LLM_NUM_RETRIES:-10}")

# --- Separate-verifier support --------------------------------------------
# A separate verifier container only receives declared artifacts, so a
# judge that reads /logs/agent/trajectory.json (rewardkit atif-trajectory)
# finds nothing unless the trajectory is declared as one.
HARBOR_ARGS+=("--artifact" "/logs/agent/trajectory.json")

# Tasks whose verifier has its own network allowlist (e.g. only
# api.openai.com) block the judge's route to the bridge, and harbor has no
# CLI flag to extend a [verifier.environment] allowlist. Run a staged copy
# of the task whose verifier allowlists also contain $CONTAINER_HOST. The
# copy keeps the task's directory name, so task ids and reporting match.
if [ -n "$JUDGE_MODEL" ]; then
    _p_idx=-1
    _i=0
    while [ "$_i" -lt "${#HARBOR_ARGS[@]}" ]; do
        case "${HARBOR_ARGS[$_i]}" in -p|--path) _p_idx=$((_i + 1)); break ;; esac
        _i=$((_i + 1))
    done
    if [ "$_p_idx" -ge 0 ] && [ "$_p_idx" -lt "${#HARBOR_ARGS[@]}" ]; then
        _task_src="$(cd "${HARBOR_ARGS[$_p_idx]}" 2>/dev/null && pwd -P)" || _task_src=""
        if [ -n "$_task_src" ] && [ -f "$_task_src/task.toml" ]; then
            _staged="$("$PYTHON" "$_script_dir/kiro_oauth/stage_task.py" \
                "$_task_src" "$_script_dir/../.kiro-staged-tasks" "$CONTAINER_HOST")"
            if [ "$_staged" != "$_task_src" ]; then
                HARBOR_ARGS[$_p_idx]="$_staged"
                _ok "verifier allowlist extended with $CONTAINER_HOST (staged task: $_staged)"
            fi
        fi
    fi
fi

# --- Setup timeout multiplier (install downloads can exceed default 6min) --
HARBOR_ARGS+=("--agent-setup-timeout-multiplier" "3")

# --- Post-processing context (consumed by _kiro_run_and_finalize.sh) ------
# Resolve where harbor will write (-o/--output-dir, or default <root>/Output)
# and snapshot its current contents so the finalize script can pick out the
# new timestamped jobs_dir deterministically.
KIRO_OUTPUT_DIR=""
_out_idx=-1
_i=0
while [ "$_i" -lt "${#HARBOR_ARGS[@]}" ]; do
    case "${HARBOR_ARGS[$_i]}" in
        -o|--output-dir|--jobs-dir)
            _j=$((_i + 1))
            [ "$_j" -lt "${#HARBOR_ARGS[@]}" ] && KIRO_OUTPUT_DIR="${HARBOR_ARGS[$_j]}" && _out_idx="$_j"
            break
            ;;
        -o=*|--output-dir=*|--jobs-dir=*)
            KIRO_OUTPUT_DIR="${HARBOR_ARGS[$_i]#*=}"
            _out_idx="$_i"
            break
            ;;
    esac
    _i=$((_i + 1))
done
# Harbor must get an ABSOLUTE jobs dir: the separate verifier container is
# created with --project-directory <task>/tests, so a relative `jobs/...` path
# makes `docker compose cp` of /logs/agent fail and the judge never sees the
# trajectory (RewardFileNotFoundError).
if [ -z "$KIRO_OUTPUT_DIR" ]; then
    KIRO_OUTPUT_DIR="$_script_dir/../jobs"
    mkdir -p "$KIRO_OUTPUT_DIR"
    KIRO_OUTPUT_DIR="$(cd "$KIRO_OUTPUT_DIR" && pwd -P)"
    HARBOR_ARGS+=("--jobs-dir" "$KIRO_OUTPUT_DIR")
else
    case "$KIRO_OUTPUT_DIR" in /*) ;; *) KIRO_OUTPUT_DIR="$_script_dir/../$KIRO_OUTPUT_DIR" ;; esac
    mkdir -p "$KIRO_OUTPUT_DIR"
    KIRO_OUTPUT_DIR="$(cd "$KIRO_OUTPUT_DIR" && pwd -P)"
    case "${HARBOR_ARGS[$_out_idx]}" in
        *=*) HARBOR_ARGS[$_out_idx]="--jobs-dir=$KIRO_OUTPUT_DIR" ;;
        *)   HARBOR_ARGS[$_out_idx]="$KIRO_OUTPUT_DIR" ;;
    esac
fi
# Candidate output directories. If the user passed -o/--output-dir, use only
# that path. Otherwise snapshot BOTH `jobs/` (harbor >=0.16 default) and
# `Output/` (legacy default) so finalize can locate the new timestamped
# bundle regardless of which one harbor writes to.
_candidate_outputs=()
if [ -n "$KIRO_OUTPUT_DIR" ]; then
    case "$KIRO_OUTPUT_DIR" in /*) ;; *) KIRO_OUTPUT_DIR="$_script_dir/../$KIRO_OUTPUT_DIR" ;; esac
    mkdir -p "$KIRO_OUTPUT_DIR" 2>/dev/null || true
    _abs="$(cd "$KIRO_OUTPUT_DIR" 2>/dev/null && pwd -P)" || _abs=""
    [ -n "$_abs" ] && _candidate_outputs+=("$_abs")
else
    for _d in "$_script_dir/../jobs" "$_script_dir/../Output"; do
        mkdir -p "$_d" 2>/dev/null || true
        _abs="$(cd "$_d" 2>/dev/null && pwd -P)" || continue
        _candidate_outputs+=("$_abs")
    done
fi

# Snapshot existing children across all candidate dirs. Timestamped names
# are unique in practice, so a single merged pre-run list is sufficient.
_pre_dirs=""
for _od in "${_candidate_outputs[@]}"; do
    [ -d "$_od" ] || continue
    for d in "$_od"/*/; do
        [ -d "$d" ] || continue
        name="$(basename "$d")"
        if [ -z "$_pre_dirs" ]; then
            _pre_dirs="$name"
        else
            _pre_dirs="${_pre_dirs}|${name}"
        fi
    done
done

# Pipe-separated list of candidate dirs for the finalize script to scan.
_output_dirs_joined=""
for _od in "${_candidate_outputs[@]}"; do
    if [ -z "$_output_dirs_joined" ]; then
        _output_dirs_joined="$_od"
    else
        _output_dirs_joined="${_output_dirs_joined}|${_od}"
    fi
done

# Legacy single-dir var (first candidate) for backward-compat logging only.
KIRO_OUTPUT_DIR="${_candidate_outputs[0]:-}"

# Load ~/.anubis/subscription.env so ANUBIS_USAGE_API_URL / project tags
# propagate into the finalize script. Non-fatal if missing — only the
# Odoo POST step is affected.
if [ -f "$HOME/.anubis/subscription.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "$HOME/.anubis/subscription.env"
    set +a
    _ok "loaded $HOME/.anubis/subscription.env"
else
    _warn "$HOME/.anubis/subscription.env not found — Odoo POST will be skipped"
fi

# Export context for the finalize script
export KIRO_WRAPPER_SCRIPT_DIR="$_script_dir"
export KIRO_WRAPPER_PYTHON="$PYTHON"
export KIRO_WRAPPER_OUTPUT_DIR="$KIRO_OUTPUT_DIR"
export KIRO_WRAPPER_OUTPUT_DIRS="$_output_dirs_joined"
export KIRO_WRAPPER_PRE_RUN_DIRS="$_pre_dirs"
export KIRO_WRAPPER_JUDGE_MODEL="$JUDGE_MODEL"
# Loopback bridge URL for host-side post-processing (judge_trajectory.py).
# The agent inside the container reaches the bridge via $CONTAINER_HOST
# (host.docker.internal on macOS), but the finalize script runs on the HOST
# which cannot resolve that. The finalize script keys on this to override
# OPENAI_API_BASE/OPENAI_BASE_URL for host-side scripts.
export ANUBIS_KIRO_BRIDGE_URL="http://127.0.0.1:$BRIDGE_PORT"

_ok "post-processing: output_dir=$KIRO_OUTPUT_DIR judge_model=${JUDGE_MODEL:-<none>}"

# --- Launcher arguments ----------------------------------------------------
LAUNCHER_ARGS=("--port" "$BRIDGE_PORT")

# --- Assemble final command ------------------------------------------------
# The launcher starts the bridge, then execs harbor with the provided arguments
CMD=("$PYTHON" -m kiro_oauth.launcher "${LAUNCHER_ARGS[@]}" -- bash "$_script_dir/_kiro_run_and_finalize.sh" "${HARBOR_ARGS[@]}")

_ok "launching: ${CMD[*]}"

# Per-run usage ledger: the bridge appends one estimated-usage row per
# completion; finalize attributes the verifier judge's rows to report.json.
mkdir -p "$_script_dir/../jobs/.kiro-usage"
export ANUBIS_KIRO_USAGE_LEDGER="$(cd "$_script_dir/../jobs/.kiro-usage" && pwd -P)/$(date +%Y%m%d-%H%M%S)-$$.jsonl"

# --- Execute ---------------------------------------------------------------
cd "$_script_dir/.."
export PYTHONPATH="$_script_dir${PYTHONPATH:+:$PYTHONPATH}"
exec "${CMD[@]}"
