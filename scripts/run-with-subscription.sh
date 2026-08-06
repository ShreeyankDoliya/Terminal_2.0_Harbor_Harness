#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# run-with-subscription.sh — run a Harbor pilot on a Claude Max subscription.
#
# Trajectory generation for Anubis pilots normally bills a metered
# ANTHROPIC_API_KEY. This wrapper instead:
#
#   1. starts the Claude Code OAuth bridge (scripts/claude_oauth/) on the host,
#      which reads this machine's subscription token and fronts
#      api.anthropic.com with it,
#   2. runs `harbor run --agent claude-code ...` with ANTHROPIC_BASE_URL and
#      ANTHROPIC_API_KEY pointed at that bridge,
#   3. tears the bridge down on every exit path, including Ctrl-C.
#
# The agent runs inside Harbor's hermetic Docker container and reaches the
# bridge on the host; the bridge attaches the OAuth bearer, the
# `anthropic-beta: oauth-2025-04-20` header and the Claude Code system prefix
# so the subscription accepts the traffic.
#
# Usage — every argument is passed through to `harbor run`:
#
#   source scripts/anubis-auth login
#   scripts/run-with-subscription.sh --dataset terminal-bench@2.0 \
#       --model anthropic/claude-opus-4-1 --n-concurrent 4
#
# Options consumed by this script (everything else goes to harbor):
#   --judge-with [MODEL]  Route rubric judging through the same bridge, so the
#                         LLM judge also bills the subscription. Defaults to
#                         claude-sonnet-4-6. Only affects tasks whose verifier
#                         runs rewardkit; tasks graded by pytest ignore it.
#   --dry-run             print the command that would run, then exit 0
#   -h, --help            show this help
#
# Defaults injected unless you override them: --agent claude-code,
# --model claude-opus-4-8.
# ---------------------------------------------------------------------------
set -euo pipefail

_script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

_wrapper_log=""
_log_line() { [ -n "$_wrapper_log" ] && printf '[subscription] %s\n' "$*" >> "$_wrapper_log" 2>/dev/null || true; }
_ok()   { printf '\033[32m[subscription]\033[0m %s\n' "$*";        _log_line "$*"; }
_warn() { printf '\033[33m[subscription]\033[0m %s\n' "$*";        _log_line "$*"; }
_err()  { printf '\033[31m[subscription]\033[0m %s\n' "$*" >&2;    _log_line "$*"; }

usage() {
    sed -n '2,36p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

DEFAULT_AGENT="claude-code"
DEFAULT_MODEL="claude-opus-4-8"
DEFAULT_JUDGE="claude-sonnet-4-6"

# Bash tracks execution position by BYTE OFFSET in the source file, not by
# line number. Long runs held this file open for over an hour; when we edit
# it mid-run, offsets shift and bash resumes reading from arbitrary points -
# observed on 2026-08-06 (both telemetry and gcr-v2-hardened runs printed
# `line 258: JUDGE_BASE_URL: unbound variable` after `harbor run` exited).
# Wrapping the whole flow in main() forces bash to parse the entire function
# body up-front so subsequent edits cannot desync the executing image.
main() {
DRY_RUN=0
JUDGE_MODEL=""
HARBOR_ARGS=()
BRIDGE_PORT=""
CONTAINER_HOST=""
JUDGE_BASE_URL=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY_RUN=1 ;;
        -h|--help) usage; exit 0 ;;
        --judge-with)
            # Optional value: `--judge-with` alone takes the default, and
            # `--judge-with MODEL` pins one. Anything starting with `-` is the
            # next flag, not a model name.
            if [ -n "${2:-}" ] && [ "${2#-}" = "$2" ]; then
                JUDGE_MODEL="$2"; shift
            else
                JUDGE_MODEL="$DEFAULT_JUDGE"
            fi
            ;;
        --judge-with=*) JUDGE_MODEL="${1#*=}" ;;
        *) HARBOR_ARGS+=("$1") ;;
    esac
    shift
done

# --- credentials ----------------------------------------------------------
# Prefer what `anubis-auth login` exported; otherwise read the per-laptop
# config directly so the script also works from cron / CI shells.
ANUBIS_HOME="${ANUBIS_HOME:-$HOME/.anubis}"
CONF="$ANUBIS_HOME/subscription.env"

conf_get() {
    [ -f "$CONF" ] || return 0
    local line
    line="$(grep -E "^[[:space:]]*$1=" "$CONF" 2>/dev/null | tail -n1)" || return 0
    [ -n "$line" ] || return 0
    line="${line#*=}"; line="${line%\"}"; line="${line#\"}"
    printf '%s' "$line"
}

if [ -z "${ANUBIS_CC_ACCOUNT_POOL:-}" ]; then
    ANUBIS_CC_ACCOUNT_POOL="$(conf_get ANUBIS_CC_ACCOUNT_POOL)"
fi
if [ -z "${ANUBIS_CC_BRIDGE_SECRET:-}" ]; then
    ANUBIS_CC_BRIDGE_SECRET="$(conf_get ANUBIS_CC_BRIDGE_SECRET)"
fi

if [ -z "${ANUBIS_CC_ACCOUNT_POOL:-}" ]; then
    _err "no Claude subscription credentials configured."
    _err "Run:  scripts/anubis-auth setup   (once per laptop), then"
    _err "      source scripts/anubis-auth login"
    exit 1
fi
export ANUBIS_CC_ACCOUNT_POOL
if [ -n "${ANUBIS_CC_BRIDGE_SECRET:-}" ]; then
    export ANUBIS_CC_BRIDGE_SECRET
else
    # The launcher would generate one, but an explicit secret keeps the bridge
    # locked down across restarts and makes `doctor` reproducible.
    _warn "no ANUBIS_CC_BRIDGE_SECRET configured — the launcher will generate a per-run secret."
fi

# --- things that would silently route around the subscription -------------
if [ "${CLAUDE_FORCE_OAUTH:-}" != "" ]; then
    _warn "CLAUDE_FORCE_OAUTH is set; unsetting it — it blanks the API key the bridge authenticates with."
    unset CLAUDE_FORCE_OAUTH
fi
if [ -n "${AWS_BEARER_TOKEN_BEDROCK:-}" ]; then
    _warn "AWS_BEARER_TOKEN_BEDROCK is set; unsetting it — Harbor's claude-code agent auto-enables Bedrock mode when this is present (claude_code.py:_is_bedrock_mode), which pins the container to AWS Bedrock and bypasses the OAuth bridge."
    unset AWS_BEARER_TOKEN_BEDROCK
fi
if [ "${CLAUDE_CODE_USE_BEDROCK:-}" = "1" ]; then
    _warn "CLAUDE_CODE_USE_BEDROCK=1 is set; unsetting it — same Bedrock-mode override that bypasses the OAuth bridge."
    unset CLAUDE_CODE_USE_BEDROCK
fi
if [ -n "${ANTHROPIC_API_KEY:-}" ]; then
    _warn "ANTHROPIC_API_KEY is set in this shell; the bridge secret will replace it for this run."
fi
if [ -n "${ANTHROPIC_BASE_URL:-}" ]; then
    _warn "ANTHROPIC_BASE_URL is set to '$ANTHROPIC_BASE_URL'; the bridge URL will replace it for this run."
fi

# --- interpreter ----------------------------------------------------------
# Prefer a venv local to this directory, then the harness venv one level up.
# Since these scripts moved inside the harness, harness/.venv already carries
# fastapi/uvicorn/httpx, so a second venv is usually redundant.
if [ -x "$_script_dir/.venv/bin/python3" ]; then
    PYTHON="$_script_dir/.venv/bin/python3"
elif [ -x "$_script_dir/../.venv/bin/python3" ] \
    && "$_script_dir/../.venv/bin/python3" -c 'import fastapi, uvicorn, httpx' 2>/dev/null; then
    PYTHON="$_script_dir/../.venv/bin/python3"
else
    PYTHON="$(command -v python3 || true)"
    if [ -z "$PYTHON" ]; then
        _err "python3 not found. Run: scripts/anubis-auth setup"
        exit 1
    fi
    if ! "$PYTHON" -c 'import fastapi, uvicorn, httpx' 2>/dev/null; then
        _err "the bridge needs fastapi/uvicorn/httpx, which are not importable with $PYTHON."
        _err "Run: scripts/anubis-auth setup"
        exit 1
    fi
fi

# --- harbor ---------------------------------------------------------------
HARBOR_BIN="${HARBOR_BIN:-}"
if [ -z "$HARBOR_BIN" ]; then
    if command -v harbor >/dev/null 2>&1; then
        HARBOR_BIN="$(command -v harbor)"
    elif [ -x "$_script_dir/../.venv/bin/harbor" ]; then
        HARBOR_BIN="$_script_dir/../.venv/bin/harbor"
    else
        _err "harbor not found on PATH. Install the harness (see ../README.md) or set HARBOR_BIN."
        exit 1
    fi
fi

if ! docker info >/dev/null 2>&1; then
    _err "the Docker daemon is not responding — Harbor runs every task in a container."
    exit 1
fi

# Default the agent to claude-code; that is the only agent the bridge serves.
# An explicit --agent/-a wins, but warn since a different agent will not be
# billed to the subscription.
has_agent=0
has_model=0
for arg in ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"}; do
    case "$arg" in
        -a|--agent|--agent=*) has_agent=1 ;;
        -m|--model|--model=*) has_model=1 ;;
    esac
done
if [ "$has_agent" -eq 0 ]; then
    HARBOR_ARGS=("--agent" "$DEFAULT_AGENT" ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"})
else
    _warn "an explicit --agent was passed; only 'claude-code' is routed through the subscription bridge."
fi
if [ "$has_model" -eq 0 ]; then
    HARBOR_ARGS=("--model" "$DEFAULT_MODEL" ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"})
    _ok "model: $DEFAULT_MODEL (default)"
fi

# --- log capture ----------------------------------------------------------
# Reserve <jobs_dir>/<job_name>/logs/ before harbor starts so wrapper.log
# captures the bridge preflight and every warning printed above. When
# --job-name is not supplied, harbor picks its own trial-derived name only
# after materialising the job dir, so there is no path to point tee at ahead
# of time — the tail-end aggregate step still runs from the discovered dir.
_jobs_root=""
_job_name=""
_prev=""
for arg in ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"}; do
    case "$_prev" in
        -o|--jobs-dir) _jobs_root="$arg" ;;
        --job-name) _job_name="$arg" ;;
    esac
    case "$arg" in
        --jobs-dir=*) _jobs_root="${arg#*=}" ;;
        --job-name=*) _job_name="${arg#*=}" ;;
    esac
    _prev="$arg"
done
[ -n "$_jobs_root" ] || _jobs_root="jobs"

_logs_dir=""
if [ -n "$_job_name" ]; then
    _logs_dir="$_jobs_root/$_job_name/logs"
    mkdir -p "$_logs_dir"
    _wrapper_log="$_logs_dir/wrapper.log"
    _ok "wrapper log: $_wrapper_log"
    _ok "for live trial output from another terminal: scripts/tail_run.sh"
fi

# --- judge routing --------------------------------------------------------
# rewardkit runs inside the *verifier* container and calls litellm, which reads
# ANTHROPIC_API_BASE from its environment. Harbor's --ve injects env there, so
# pointing the judge at the bridge needs no harness change — only the port,
# which the launcher would otherwise pick for itself. So when judging is on we
# choose the port here and hand it to the launcher, keeping one source of truth
# for the container-facing hostname (launcher.default_container_host()).
LAUNCHER_ARGS=()
if [ -n "$JUDGE_MODEL" ]; then
    BRIDGE_PORT="${ANUBIS_CC_BRIDGE_PORT:-$("$PYTHON" - <<'PY'
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()
PY
)}"
    CONTAINER_HOST="$(PYTHONPATH="$_script_dir" "$PYTHON" -c \
        'from claude_oauth.launcher import default_container_host; print(default_container_host())')"
    JUDGE_BASE_URL="http://${CONTAINER_HOST}:${BRIDGE_PORT}"

    if [ -z "${ANUBIS_CC_BRIDGE_SECRET:-}" ]; then
        _err "--judge-with needs ANUBIS_CC_BRIDGE_SECRET so the verifier can authenticate to the bridge."
        _err "Run 'scripts/anubis-auth setup' then 'source scripts/anubis-auth login'."
        exit 1
    fi

    LAUNCHER_ARGS+=("--port" "$BRIDGE_PORT")
    # REWARDKIT_JUDGE overrides each rubric's [judge] field, so one flag
    # re-points every rubric in the task without editing any of them.
    HARBOR_ARGS+=(
        "--ve" "REWARDKIT_JUDGE=$JUDGE_MODEL"
        "--ve" "ANTHROPIC_API_BASE=$JUDGE_BASE_URL"
        "--ve" "ANTHROPIC_API_KEY=$ANUBIS_CC_BRIDGE_SECRET"
    )
    _ok "judge: $JUDGE_MODEL via $JUDGE_BASE_URL (subscription)"
    # rewardkit prefers ANTHROPIC_API_KEY over a subscription token unless
    # REWARDKIT_FORCE_OAUTH is set — which would send a raw OAuth token the
    # bridge rejects. Warn rather than silently produce all-zero rubric scores.
    if [ -n "${REWARDKIT_FORCE_OAUTH:-}" ]; then
        _warn "REWARDKIT_FORCE_OAUTH is set; unsetting it — it would bypass the bridge secret and 401 every criterion."
        unset REWARDKIT_FORCE_OAUTH
    fi
fi

CMD=("$PYTHON" -m claude_oauth.launcher ${LAUNCHER_ARGS[@]+"${LAUNCHER_ARGS[@]}"} -- "$HARBOR_BIN" run ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"})

if [ "$DRY_RUN" -eq 1 ]; then
    _ok "would run:"
    printf '  %q' "${CMD[@]}"; printf '\n'
    exit 0
fi

_ok "starting bridge, then: $HARBOR_BIN run ${HARBOR_ARGS[*]-}"
# Resolve `-m claude_oauth.launcher` via PYTHONPATH rather than cd'ing into
# scripts/ — the caller's working directory has to survive so relative paths
# like `-p samples/dataset/<task>` still resolve against where they ran this.
export PYTHONPATH="$_script_dir${PYTHONPATH:+:$PYTHONPATH}"

# Not `exec`, because there is a post-run step below. The launcher installs its
# own SIGINT/SIGTERM forwarding, so Ctrl-C still reaches harbor and still tears
# the bridge down.
set +e
"${CMD[@]}"
_run_status=$?
set -e

# Whether a task writes reward.txt, reward.json, or both is up to its own
# test.sh, so job output is inconsistent across the corpus. Backfill the JSON
# from the text so every trial has both. Derived, never invented: Harbor
# prefers reward.json when present, so a fabricated value here would override
# the real score on any re-read.
if [ -d "$_jobs_root" ]; then
    "$PYTHON" "$_script_dir/normalize_rewards.py" "$_jobs_root" --quiet || true
fi

_this_job_dir=""
if [ -n "$_job_name" ] && [ -d "$_jobs_root/$_job_name" ]; then
    _this_job_dir="$_jobs_root/$_job_name"
fi
if [ -n "$_this_job_dir" ] && [ -x "$_script_dir/finalize_outputs.sh" ]; then
    "$_script_dir/finalize_outputs.sh" "$_this_job_dir" || _warn "finalize_outputs.sh exited non-zero (post-run only, harbor exit is preserved)"
fi
if [ -n "$_this_job_dir" ]; then
    "$PYTHON" "$_script_dir/aggregate_logs.py" "$_this_job_dir" || _warn "aggregate_logs.py exited non-zero"
fi

exit "$_run_status"
}

main "$@"
