#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# run-with-claude-agent-kiro-judge.sh — hybrid route.
#
#   agent  : openhands-sdk on claude-opus-5, billed to the Claude Max
#            subscription through the claude_oauth bridge (LLM_* env)
#   judge  : gpt-5.6-sol, billed to the Kiro subscription through the
#            kiro_oauth bridge (OPENAI_* env, in-verifier rewardkit)
#
# Neither stock wrapper does this. run-with-kiro-subscription.sh pins the
# agent's LLM_* at the Kiro bridge, and run-with-subscription.sh only knows
# two judges (anthropic | codex). So this script starts the Kiro bridge on
# the OUTSIDE and runs run-with-subscription.sh on the inside, supplying by
# hand the flags the Claude wrapper never injects but these Terminal-Bench
# task definitions require:
#
#   -o <absolute>                        separate verifier `docker compose cp`
#                                        of /logs/agent fails on a relative path
#   --artifact /logs/agent/trajectory.json   separate verifier only receives
#                                        declared artifacts; judge.toml reads
#                                        atif-trajectory from there
#   staged task copy                     [verifier.environment] allowed_hosts
#                                        has no host.docker.internal and harbor
#                                        has no flag to extend it
#   --allow-agent-host <container host>  [agent] allowed_hosts carries only
#                                        api.anthropic.com / api.z.ai
#   --ae LITELLM_LOCAL_MODEL_COST_MAP    litellm's cost-map fetch is blocked by
#                                        the allowlist and the warning it logs
#                                        crashes its own import
#   --ve REWARDKIT_JUDGE + OPENAI_*      re-points rewardkit's judge from
#                                        api.openai.com to the Kiro bridge
#
# Usage:
#   scripts/run-with-claude-agent-kiro-judge.sh -p Tasks_INPUT/<task-id> [-y]
#   scripts/run-with-claude-agent-kiro-judge.sh -p <task-id> --detach
#
# A bare task id is resolved against Tasks_INPUT/. Every argument this script
# does not consume is forwarded to run-with-subscription.sh, and from there to
# `harbor run` — including -k/--n-attempts, -n/--n-concurrent, --skip-preflight
# and --no-grade.
#
# Options consumed here:
#   -p, --path PATH     task directory or task id under Tasks_INPUT/ (required)
#   --judge-model M     judge model id            (default: gpt-5.6-sol)
#   --port N            Kiro bridge port          (default: a free port)
#   --detach [LOG]      run in its own session, logging to LOG
#                       (default: /tmp/kiro-runs/<task>.log), print the pid
#   --dry-run           print the composed command and exit; stages nothing
#   -h, --help          show this help
#
# Defaults forwarded unless you override them: -a openhands-sdk, -m opus-5.
# ---------------------------------------------------------------------------
set -euo pipefail

_script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_repo_dir="$(cd "$_script_dir/.." && pwd)"

_ok()   { printf '\033[32m[hybrid]\033[0m %s\n' "$*"; }
_warn() { printf '\033[33m[hybrid]\033[0m %s\n' "$*"; }
_err()  { printf '\033[31m[hybrid]\033[0m %s\n' "$*" >&2; }

usage() {
    awk 'NR==1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "${BASH_SOURCE[0]}"
}

# --- argument parsing ------------------------------------------------------
TASK_ARG=""
JUDGE_MODEL="gpt-5.6-sol"
BRIDGE_PORT="${ANUBIS_KIRO_BRIDGE_PORT:-}"
DRY_RUN=0
DETACH=0
DETACH_LOG=""
PASSTHRU=()

while [ $# -gt 0 ]; do
    case "$1" in
        -p|--path)       TASK_ARG="${2:-}"; shift 2 ;;
        -p=*|--path=*)   TASK_ARG="${1#*=}"; shift ;;
        --judge-model)   JUDGE_MODEL="${2:-}"; shift 2 ;;
        --judge-model=*) JUDGE_MODEL="${1#*=}"; shift ;;
        --port)          BRIDGE_PORT="${2:-}"; shift 2 ;;
        --port=*)        BRIDGE_PORT="${1#*=}"; shift ;;
        --dry-run)       DRY_RUN=1; shift ;;
        --detach)
            DETACH=1
            # Optional value: anything not starting with `-` is the log path.
            if [ -n "${2:-}" ] && [ "${2#-}" = "$2" ]; then
                DETACH_LOG="$2"; shift 2
            else
                shift
            fi
            ;;
        --detach=*)      DETACH=1; DETACH_LOG="${1#*=}"; shift ;;
        --judge-with|--judge-with=*)
            # The Claude wrapper's own judge flag re-points the judge at Codex
            # or Anthropic and would undo this script's entire purpose.
            _err "--judge-with is not accepted on the hybrid route: it re-points the judge"
            _err "at the Codex/Anthropic bridge. The judge is already $JUDGE_MODEL via Kiro;"
            _err "use --judge-model to change the id."
            exit 2
            ;;
        -h|--help)       usage; exit 0 ;;
        *)               PASSTHRU+=("$1"); shift ;;
    esac
done

if [ -z "$TASK_ARG" ]; then
    _err "-p/--path is required (task directory, or a task id under Tasks_INPUT/)"
    exit 2
fi

# --- helpers ---------------------------------------------------------------
# True when the caller already passed a flag, in either `--flag v` or
# `--flag=v` form. Keeps this script from injecting a second copy of
# something the caller is deliberately overriding.
_has_flag() {
    local want="$1" arg
    for arg in ${PASSTHRU[@]+"${PASSTHRU[@]}"}; do
        [ "$arg" = "$want" ] && return 0
        case "$arg" in "$want"=*) return 0 ;; esac
    done
    return 1
}

# True when the caller already set a specific --ae/--ve KEY=..., whose value
# lives in the following argument rather than in the flag itself.
_has_env_assignment() {
    local flag="$1" key="$2" prev="" arg
    for arg in ${PASSTHRU[@]+"${PASSTHRU[@]}"}; do
        if [ "$prev" = "$flag" ]; then
            case "$arg" in "$key"=*) return 0 ;; esac
        fi
        case "$arg" in "$flag=$key"=*) return 0 ;; esac
        prev="$arg"
    done
    return 1
}

# --- task resolution -------------------------------------------------------
TASK_SRC=""
for _cand in "$TASK_ARG" "$_repo_dir/$TASK_ARG" "$_repo_dir/Tasks_INPUT/$TASK_ARG"; do
    if [ -f "$_cand/task.toml" ]; then
        TASK_SRC="$(cd "$_cand" && pwd -P)"
        break
    fi
done
if [ -z "$TASK_SRC" ]; then
    _err "no task.toml found for '$TASK_ARG'"
    _err "tried: $TASK_ARG, $_repo_dir/$TASK_ARG, $_repo_dir/Tasks_INPUT/$TASK_ARG"
    exit 2
fi
TASK_ID="$(basename "$TASK_SRC")"
_ok "task: $TASK_ID ($TASK_SRC)"

# --- absolutise a caller-supplied jobs dir --------------------------------
# Harbor's default is the relative `jobs`, and a relative path makes the
# separate verifier's `docker compose cp` of /logs/agent fail, so the judge
# never sees the trajectory. The default injected below is already absolute;
# this covers the caller's own -o/--jobs-dir.
_abspath() {
    mkdir -p "$1" 2>/dev/null || true
    (cd "$1" 2>/dev/null && pwd -P) || printf '%s' "$1"
}
if [ "${#PASSTHRU[@]}" -gt 0 ]; then
    _rewritten=()
    _prev=""
    for _arg in "${PASSTHRU[@]}"; do
        case "$_prev" in
            -o|--jobs-dir)
                _rewritten+=("$(_abspath "$_arg")"); _prev="$_arg"; continue ;;
        esac
        case "$_arg" in
            -o=*|--jobs-dir=*)
                _rewritten+=("${_arg%%=*}=$(_abspath "${_arg#*=}")"); _prev="$_arg"; continue ;;
        esac
        _rewritten+=("$_arg")
        _prev="$_arg"
    done
    PASSTHRU=("${_rewritten[@]}")
fi

# --- detach ----------------------------------------------------------------
# Runs take hours. Re-exec ourselves in a new session so closing the terminal
# or Ctrl-C in another window cannot kill the run. Done before any setup so
# the child does the whole job, including staging.
if [ "$DETACH" = "1" ] && [ "$DRY_RUN" = "1" ]; then
    _warn "--dry-run wins over --detach; printing the command instead of detaching"
    DETACH=0
fi
if [ "$DETACH" = "1" ] && [ "${_HYBRID_DETACHED:-}" != "1" ]; then
    [ -n "$DETACH_LOG" ] || DETACH_LOG="/tmp/kiro-runs/$TASK_ID.log"
    mkdir -p "$(dirname "$DETACH_LOG")"
    _self="${BASH_SOURCE[0]}"
    _args=("-p" "$TASK_SRC" "--judge-model" "$JUDGE_MODEL")
    [ -n "$BRIDGE_PORT" ] && _args+=("--port" "$BRIDGE_PORT")
    _args+=(${PASSTHRU[@]+"${PASSTHRU[@]}"})
    # setsid does not exist on macOS; python's start_new_session is portable.
    _HYBRID_DETACHED=1 python3 - "$_self" "$DETACH_LOG" ${_args[@]+"${_args[@]}"} <<'PY'
import os, subprocess, sys
self_path, log_path, *args = sys.argv[1:]
with open(log_path, "w") as log:
    p = subprocess.Popen(
        ["bash", self_path, *args],
        stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        start_new_session=True, env={**os.environ, "_HYBRID_DETACHED": "1"},
    )
print(f"pid {p.pid}")
PY
    _ok "detached; log: $DETACH_LOG"
    _ok "monitor:  tail -f $DETACH_LOG"
    exit 0
fi

# --- interpreter -----------------------------------------------------------
# The bridge needs fastapi/uvicorn/httpx, so "a python3" is not enough.
PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
    for _cand in "$_repo_dir/.venv/bin/python3" "$_script_dir/.venv/bin/python3"; do
        if [ -x "$_cand" ] && "$_cand" -c 'import fastapi, uvicorn, httpx' 2>/dev/null; then
            PYTHON="$_cand"
            break
        fi
    done
fi
if [ -z "$PYTHON" ]; then
    _err "no interpreter with fastapi/uvicorn/httpx found."
    _err "Create it:  uv venv .venv && uv pip install --python .venv/bin/python \\"
    _err "              fastapi==0.128.0 uvicorn==0.48.0 httpx==0.28.1 pydantic==2.12.5 litellm==1.86.2"
    exit 1
fi
export PYTHONPATH="$_script_dir${PYTHONPATH:+:$PYTHONPATH}"

# --- preflight -------------------------------------------------------------
# Both subscriptions are spent by this run, so a missing credential must fail
# in a second rather than halfway through a multi-hour trial.
if [ ! -x "$_script_dir/run-with-subscription.sh" ]; then
    _err "scripts/run-with-subscription.sh is missing or not executable"
    exit 1
fi
if [ "$DRY_RUN" = "0" ]; then
    if ! docker info >/dev/null 2>&1; then
        _err "the Docker daemon is not responding — harbor runs every task in a container"
        exit 1
    fi
    if ! command -v kiro-cli >/dev/null 2>&1; then
        _err "kiro-cli not found on PATH; the judge bridge cannot start"
        exit 1
    fi
    if ! kiro-cli whoami >/dev/null 2>&1; then
        _err "kiro-cli is not logged in — run 'kiro-cli login', then try again"
        exit 1
    fi
fi
# The Claude side reads its pool from the same per-laptop config the stock
# wrapper uses; surface a missing one here instead of after the bridge starts.
if [ -z "${ANUBIS_CC_ACCOUNT_POOL:-}" ] && [ -f "$HOME/.anubis/subscription.env" ]; then
    ANUBIS_CC_ACCOUNT_POOL="$(grep -E '^[[:space:]]*ANUBIS_CC_ACCOUNT_POOL=' "$HOME/.anubis/subscription.env" 2>/dev/null | tail -n1 | sed 's/^[^=]*=//; s/^"//; s/"$//')" || true
fi
if [ -z "${ANUBIS_CC_ACCOUNT_POOL:-}" ]; then
    _err "no Claude subscription credentials configured (ANUBIS_CC_ACCOUNT_POOL)."
    _err "Run:  scripts/anubis-auth setup   then   source scripts/anubis-auth login"
    exit 1
fi

# --- Kiro bridge coordinates ----------------------------------------------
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
CONTAINER_HOST="${ANUBIS_KIRO_BRIDGE_HOST:-}"
if [ -z "$CONTAINER_HOST" ]; then
    CONTAINER_HOST="$("$PYTHON" -c \
        'from kiro_oauth.launcher import default_container_host; print(default_container_host())')"
fi
JUDGE_URL="http://${CONTAINER_HOST}:${BRIDGE_PORT}"

# The verifier must present the secret the bridge expects, so it cannot be
# left to the launcher's per-run random default.
if [ -z "${ANUBIS_KIRO_BRIDGE_SECRET:-}" ]; then
    ANUBIS_KIRO_BRIDGE_SECRET="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(24))')"
fi
export ANUBIS_KIRO_BRIDGE_SECRET

_ok "kiro bridge: $JUDGE_URL (judge $JUDGE_MODEL)"

# Per-run usage ledger. The bridge appends one estimated-usage row per
# completion and judge_trajectory.py attributes judge spend from it over the
# verifier window; without it the judge's tokens and cost land empty.
if [ -z "${ANUBIS_KIRO_USAGE_LEDGER:-}" ]; then
    mkdir -p "$_repo_dir/jobs/.kiro-usage"
    ANUBIS_KIRO_USAGE_LEDGER="$(cd "$_repo_dir/jobs/.kiro-usage" && pwd -P)/$(date +%Y%m%d-%H%M%S)-$$.jsonl"
fi
export ANUBIS_KIRO_USAGE_LEDGER

# finalize_outputs.sh wraps judge_trajectory.py in a bridge launcher, keyed on
# this variable and defaulting to codex. The host-side step reuses the
# in-verifier Kiro verdicts and makes no model call either way, so point it at
# the bridge this machine is already authenticated for.
export ANUBIS_JUDGE_PROVIDER="${ANUBIS_JUDGE_PROVIDER:-anthropic}"

# --- staged task copy ------------------------------------------------------
# A verifier allowlist blocks the judge's route to the bridge, and harbor has
# no CLI flag to extend a [verifier.environment] allowlist. Run a copy whose
# verifier allowlists also admit $CONTAINER_HOST. The copy keeps the task's
# directory name, so task ids and reporting match, and the original is never
# touched — the hand-off package is still built from it.
RUN_PATH="$TASK_SRC"
if [ "$DRY_RUN" = "1" ]; then
    _warn "dry run: task staging skipped (would stage into .kiro-staged-tasks/$TASK_ID)"
else
    RUN_PATH="$("$PYTHON" "$_script_dir/kiro_oauth/stage_task.py" \
        "$TASK_SRC" "$_repo_dir/.kiro-staged-tasks" "$CONTAINER_HOST")"
    if [ "$RUN_PATH" != "$TASK_SRC" ]; then
        _ok "verifier allowlist extended with $CONTAINER_HOST (staged: $RUN_PATH)"
    else
        _ok "task verifier has no allowlist; running the original task directory"
    fi
fi

# --- compose the inner command --------------------------------------------
ARGS=("-p" "$RUN_PATH")

# Agent and model: openhands-sdk reads LLM_*, which the Claude wrapper wires
# to its own bridge. `opus-5` is resolved to claude-opus-5 there.
_has_flag -a      || _has_flag --agent || ARGS+=("-a" "openhands-sdk")
_has_flag -m      || _has_flag --model || ARGS+=("-m" "opus-5")

# Absolute jobs dir. The separate verifier container is created with
# --project-directory <task>/tests, so a relative `jobs/...` makes
# `docker compose cp` of /logs/agent fail and the judge never sees the
# trajectory (RewardFileNotFoundError).
if ! _has_flag -o && ! _has_flag --jobs-dir; then
    mkdir -p "$_repo_dir/jobs"
    ARGS+=("-o" "$(cd "$_repo_dir/jobs" && pwd -P)")
fi

# Agent reachability: the task's [agent] allowlist admits api.anthropic.com
# but not the host, so the agent cannot reach the Claude bridge without this.
# One host covers both bridges — they differ only by port.
_has_flag --allow-agent-host || ARGS+=("--allow-agent-host" "$CONTAINER_HOST")

# A separate verifier only receives declared artifacts, and judge.toml reads
# atif-trajectory = /logs/agent/trajectory.json.
_has_flag --artifact || ARGS+=("--artifact" "/logs/agent/trajectory.json")

# Agent install downloads can exceed harbor's 360s ceiling.
_has_flag --agent-setup-timeout-multiplier \
    || ARGS+=("--agent-setup-timeout-multiplier" "${ANUBIS_SETUP_TIMEOUT_MULTIPLIER:-3}")

# litellm fetches its model cost map from GitHub at import time; under the
# task's network allowlist that fetch fails, and the warning it logs crashes
# litellm's own import (circular import in litellm/_logging).
_has_env_assignment --ae LITELLM_LOCAL_MODEL_COST_MAP \
    || ARGS+=("--ae" "LITELLM_LOCAL_MODEL_COST_MAP=True")

# openhands-sdk writes its profile store under $HOME; task.toml may run the
# agent as user=1000:1000, where / is not writable.
_has_env_assignment --ae HOME || ARGS+=("--ae" "HOME=/tmp")

# Transient Kiro and Anthropic throttles surface as retryable 429/5xx from the
# bridges; give the agent more than the SDK default of 5.
_has_env_assignment --ae LLM_NUM_RETRIES \
    || ARGS+=("--ae" "LLM_NUM_RETRIES=${LLM_NUM_RETRIES:-10}")

# Judge wiring. REWARDKIT_JUDGE overrides each rubric's [judge] field, so one
# flag re-points every rubric without editing any of them. Both base-url names
# are set: litellm reads OPENAI_API_BASE, the OpenAI SDK reads OPENAI_BASE_URL.
_has_env_assignment --ve REWARDKIT_JUDGE || ARGS+=("--ve" "REWARDKIT_JUDGE=$JUDGE_MODEL")
_has_env_assignment --ve OPENAI_API_BASE || ARGS+=("--ve" "OPENAI_API_BASE=$JUDGE_URL")
_has_env_assignment --ve OPENAI_BASE_URL || ARGS+=("--ve" "OPENAI_BASE_URL=$JUDGE_URL")
_has_env_assignment --ve OPENAI_API_KEY  || ARGS+=("--ve" "OPENAI_API_KEY=$ANUBIS_KIRO_BRIDGE_SECRET")

ARGS+=(${PASSTHRU[@]+"${PASSTHRU[@]}"})

CMD=("$PYTHON" -m kiro_oauth.launcher --port "$BRIDGE_PORT" --
     bash "$_script_dir/run-with-subscription.sh" ${ARGS[@]+"${ARGS[@]}"})

if [ "$DRY_RUN" = "1" ]; then
    _ok "would run:"
    printf '  %q' "${CMD[@]}"; printf '\n'
    exit 0
fi

_ok "agent: openhands-sdk on the Claude subscription bridge"
_ok "judge: $JUDGE_MODEL on the Kiro bridge ($JUDGE_URL)"
_ok "usage ledger: $ANUBIS_KIRO_USAGE_LEDGER"

# The caller's working directory has to survive so relative paths in the
# forwarded arguments still resolve against where they ran this.
exec "${CMD[@]}"
