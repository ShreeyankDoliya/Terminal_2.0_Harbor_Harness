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
#   2. runs `harbor run --agent openhands ...` (default; claude-code also
#      supported), routing the bridge URL as LLM_* or ANTHROPIC_* env,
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
#   scripts/run-with-subscription.sh -p Tasks_INPUT/<task> -o Output -k 3
#
# Trials run SEQUENTIALLY by default (--n-concurrent 1). Do not raise this
# casually: concurrent trials each install Claude Code inside their own
# container, and three at once blew the 360s agent-setup ceiling, failing an
# entire pass@3 with AgentSetupTimeoutError.
#
# Grading runs automatically after the job (finalize_outputs.sh): rescale ->
# Sonnet 4.6 rubric judge -> pass_summary.json. No second command needed.
#
# Options consumed by this script (everything else goes to harbor):
#   --no-grade            skip the automatic post-run grading step
#   --skip-preflight      skip the subscription quota check before starting
#   --judge-with [MODEL]  Route rubric judging through the same bridge, so the
#                         LLM judge also bills the subscription. Defaults to
#                         claude-sonnet-4-6. Only affects tasks whose verifier
#                         runs rewardkit; tasks graded by pytest ignore it.
#   --dry-run             print the command that would run, then exit 0
#   -h, --help            show this help
#
# Defaults injected unless you override them: --agent openhands,
# --model claude-opus-5.
#
# Model routing (-m/--model):
#   opus-5, opus5                 -> claude-opus-5        via the subscription
#   claude-*, anthropic/*         -> literal              via the subscription
#   glm, glm-5.3, glm5.3          -> $ANUBIS_GLM_MODEL    via Z.ai
#   glm-*, zai/*                  -> literal              via Z.ai
#   bedrock, glm/bedrock,
#   glm-5.3/bedrock               -> glm-5.3 metadata      via AWS Bedrock ARN
# The Z.ai route needs ANUBIS_ZAI_API_KEY (or ~/.zai_api_key from `glm login`).
# The Bedrock route needs ANUBIS_BEDROCK_API_KEY and
# ANUBIS_BEDROCK_MODEL_ARN in ~/.anubis/subscription.env. The rubric judge is
# routed independently; `--judge-with` uses Codex by default.
# ---------------------------------------------------------------------------
set -euo pipefail

_script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

_wrapper_log=""
_log_line() { [ -n "$_wrapper_log" ] && printf '[subscription] %s\n' "$*" >> "$_wrapper_log" 2>/dev/null || true; }
_ok()   { printf '\033[32m[subscription]\033[0m %s\n' "$*";        _log_line "$*"; }
_warn() { printf '\033[33m[subscription]\033[0m %s\n' "$*";        _log_line "$*"; }
_err()  { printf '\033[31m[subscription]\033[0m %s\n' "$*" >&2;    _log_line "$*"; }

# Read the value of a flag already collected into HARBOR_ARGS, handling both
# `--flag value` and `--flag=value`. Prints nothing (and returns 1) if absent.
_harbor_arg_value() {
    local _want="$1" _prev="" _arg
    for _arg in ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"}; do
        [ "$_prev" = "$_want" ] && { printf '%s' "$_arg"; return 0; }
        case "$_arg" in
            "$_want"=*) printf '%s' "${_arg#*=}"; return 0 ;;
        esac
        _prev="$_arg"
    done
    return 1
}

usage() {
    # Print every leading comment line rather than a hardcoded range: the old
    # `sed -n '2,36p'` silently truncated help whenever this header grew.
    awk 'NR==1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "${BASH_SOURCE[0]}"
}

DEFAULT_AGENT="openhands"
DEFAULT_MODEL="claude-opus-5"
DEFAULT_JUDGE="claude-sonnet-4-6"
# GPT-5.6 Sol. Env-overridable because the exact id is not confirmed
# against a live account -- a wrong string is a config fix, not a code
# change, and the Codex backend fails a bad id with a fatal 400.
DEFAULT_CODEX_JUDGE="gpt-5.6-sol"

# LLM knobs the reference harness sets on every run (harness/input/
# agent-command.*.sh). Forwarded to the openhands container via --ae
# below so ours matches reference exactly. Caller env overrides win.
DEFAULT_LLM_TEMPERATURE="1.0"
DEFAULT_LLM_MAX_OUTPUT_TOKENS="64000"
DEFAULT_MAX_ITERATIONS="350"
DEFAULT_LLM_EXTENDED_THINKING_BUDGET="32000"

# --- GLM / Z.ai route -----------------------------------------------------
# Z.ai serves an Anthropic-compatible API, so the claude-code agent needs no
# change: harbor keeps the model string verbatim whenever ANTHROPIC_BASE_URL is
# set (src/harbor/agents/installed/claude_code.py:1435-1449) and pins every
# subagent/Haiku alias to it, so a GLM run cannot silently fall back to Claude.
#
# The model string is env-overridable on purpose: Z.ai's published Claude Code
# docs still list glm-4.x, so `glm-5.3` is unverified against a live account. A
# wrong string is a one-line config fix (ANUBIS_GLM_MODEL), not a code change,
# and the Z.ai pre-flight probe below turns it into a one-second error instead
# of a run that dies inside the first trial.
GLM_MODEL_DEFAULT="glm-5.3"
ZAI_BASE_URL_DEFAULT="https://api.z.ai/api/anthropic"
BEDROCK_REGION_DEFAULT="ap-south-1"
BEDROCK_MODEL_LABEL_DEFAULT="glm-5.3"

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
NO_GRADE=0
SKIP_PREFLIGHT=0
HARBOR_ARGS=()
BRIDGE_PORT=""
CONTAINER_HOST=""
JUDGE_BASE_URL=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY_RUN=1 ;;
        --no-grade) NO_GRADE=1 ;;
        --skip-preflight) SKIP_PREFLIGHT=1 ;;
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

# One setting moves both judges: the in-container rubric judge wired below, and
# the host-side trajectory judge (finalize_outputs.sh reads the same variable).
# Default is codex by project decision; ANUBIS_JUDGE_PROVIDER=anthropic in
# $CONF is the one-line rollback.
JUDGE_PROVIDER="${ANUBIS_JUDGE_PROVIDER:-$(conf_get ANUBIS_JUDGE_PROVIDER)}"
[ -n "$JUDGE_PROVIDER" ] || JUDGE_PROVIDER="codex"

[ -n "${ANUBIS_CC_ACCOUNT_POOL:-}" ] && export ANUBIS_CC_ACCOUNT_POOL
[ -n "${ANUBIS_CC_BRIDGE_SECRET:-}" ] && export ANUBIS_CC_BRIDGE_SECRET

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

# --- Headroom context compression -----------------------------------------
# Off by default (force-disabled): the bridge would compress the accumulated
# tool output in each request before it is billed as input tokens. Structural
# fields (tool_use/tool_result pairing, cache_control markers) are never
# touched, and any failure sends the original body, so the worst case is that
# a run costs what it costs today.
#
# Force-disabled below regardless of caller env; edit the line below to re-enable.
#
# Whether the package is actually importable is reported by the bridge at
# startup — probing it here would spend an extra "$PYTHON" invocation, which
# the wrapper's integration tests stub and count.
ANUBIS_CC_HEADROOM=0
export ANUBIS_CC_HEADROOM

# In-process compression for agents that call LiteLLM inside Harbor itself
# (terminus-2, computer-1, the in-process judge) — disjoint from the bridge
# path above, which only sees traffic from sandboxed agents like claude-code.
# Defaulted here as well as in scripts/anubis-run so a direct invocation of
# this wrapper gets the same behaviour as the one-command entry point.
#
# Deliberately no importability probe and no model warmup here: both would cost
# an extra "$PYTHON" invocation, which this wrapper's integration tests stub and
# count. Harbor's maybe_compress() already no-ops when headroom-ai is absent,
# and scripts/anubis-run owns the warmup.
#
# Force-disabled below regardless of caller env; edit the line below to re-enable.
HARBOR_HEADROOM_ENABLED=0
export HARBOR_HEADROOM_ENABLED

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

# --- agent selection ------------------------------------------------------
# Trajectory generation defaults to openhands; the bridge serves both agents
# (openhands via LLM_* env, claude-code via ANTHROPIC_* env -- see the
# agent-provider block below). An explicit --agent/-a wins, but we warn when
# it names something neither branch knows how to configure.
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
    AGENT_NAME="$DEFAULT_AGENT"
else
    AGENT_NAME="$(_harbor_arg_value --agent || true)"
    [ -n "$AGENT_NAME" ] || AGENT_NAME="$(_harbor_arg_value -a || true)"
    case "$AGENT_NAME" in
        openhands|openhands-sdk|claude-code) ;;
        *) _warn "agent '$AGENT_NAME' is not wired for the subscription bridge; LLM env vars will not be injected." ;;
    esac
fi
# --- model routing --------------------------------------------------------
# Resolve the requested model into a literal model string plus a provider
# route. Only this block knows aliases exist; everything downstream (harbor,
# pre-flight, trajectory metadata) sees the resolved string, so the two can
# never drift.
MODEL_ROUTE="subscription"
if [ "$has_model" -eq 0 ]; then
    MODEL_STRING="$DEFAULT_MODEL"
    HARBOR_ARGS=("--model" "$MODEL_STRING" ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"})
    _ok "model: $MODEL_STRING (default)"
else
    MODEL_REQUEST="$(_harbor_arg_value --model || true)"
    [ -n "$MODEL_REQUEST" ] || MODEL_REQUEST="$(_harbor_arg_value -m || true)"
    case "$MODEL_REQUEST" in
        glm|glm-5.3|glm5.3)
            MODEL_STRING="${ANUBIS_GLM_MODEL:-$(conf_get ANUBIS_GLM_MODEL)}"
            [ -n "$MODEL_STRING" ] || MODEL_STRING="$GLM_MODEL_DEFAULT"
            MODEL_ROUTE="zai"
            ;;
        bedrock|glm/bedrock|glm-5.3/bedrock)
            BEDROCK_MODEL_ARN="${ANUBIS_BEDROCK_MODEL_ARN:-$(conf_get ANUBIS_BEDROCK_MODEL_ARN)}"
            MODEL_STRING="${ANUBIS_BEDROCK_MODEL_LABEL:-$BEDROCK_MODEL_LABEL_DEFAULT}"
            MODEL_ROUTE="bedrock"
            ;;
        glm-*|zai/*)
            # Literal pass-through, so the requirements-pinned glm-5.2 string
            # works without a code change.
            MODEL_STRING="$MODEL_REQUEST"
            MODEL_ROUTE="zai"
            ;;
        opus-5|opus5)
            MODEL_STRING="claude-opus-5"
            ;;
        claude-*|anthropic/*)
            MODEL_STRING="$MODEL_REQUEST"
            ;;
        *)
            _err "unknown --model '$MODEL_REQUEST'."
            _err "Valid: opus-5 | glm (=$GLM_MODEL_DEFAULT) | bedrock |"
            _err "glm/bedrock | glm-5.3/bedrock | any literal claude-*,"
            _err "anthropic/*, glm-* or zai/* string."
            exit 2
            ;;
    esac
    # Write the resolved string back, covering `--model X`, `-m X` and
    # `--model=X`. Rebuilt rather than edited in place so an alias can never
    # reach harbor.
    _rewritten=()
    _prev=""
    for arg in ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"}; do
        case "$_prev" in
            -m|--model)
                _rewritten+=("$MODEL_STRING"); _prev="$arg"; continue ;;
        esac
        case "$arg" in
            --model=*)
                _rewritten+=("--model=$MODEL_STRING"); _prev="$arg"; continue ;;
        esac
        _rewritten+=("$arg")
        _prev="$arg"
    done
    HARBOR_ARGS=(${_rewritten[@]+"${_rewritten[@]}"})
fi

# Bedrock supplies the agent directly, and Codex supplies its own judge bridge.
# In that combination Claude OAuth is not in the data path and must not block a
# run merely because an unrelated Anthropic credential is expired.
NEEDS_CLAUDE_BRIDGE=1
if [ "$MODEL_ROUTE" = "bedrock" ] \
    && { [ -z "$JUDGE_MODEL" ] || [ "$JUDGE_PROVIDER" = "codex" ] || [ "$JUDGE_PROVIDER" = "openai" ]; }; then
    NEEDS_CLAUDE_BRIDGE=0
fi
if [ "$NEEDS_CLAUDE_BRIDGE" -eq 1 ]; then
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
        _warn "no ANUBIS_CC_BRIDGE_SECRET configured — the launcher will generate a per-run secret."
    fi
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

# Sweep the jobs dir under an advisory lock. Several wrappers may share one
# jobs root when runs go in parallel, and two sweeps over the same bundle
# rewrite the same reward/report/usage files, so only one sweep runs at a
# time. A lock held by a dead process is reclaimed; a lock held by a live one
# makes this sweep a no-op, which is safe because whoever holds it covers the
# same bundles.
_sweep_pending() {
    local label="$1"
    if [ "$label" = "pre-sweep" ] && [ "${ANUBIS_SKIP_PRE_SWEEP:-0}" = "1" ]; then
        _ok "finalize_pending pre-sweep: disabled for this run"
        return 0
    fi
    if [ "$label" = "post-sweep" ] && [ "${ANUBIS_SKIP_POST_SWEEP:-0}" = "1" ]; then
        _ok "finalize_pending post-sweep: disabled for this run"
        return 0
    fi
    [ -d "$_jobs_root" ] || return 0
    [ -x "$_script_dir/finalize_pending.sh" ] || return 0

    local lock="$_jobs_root/.finalize-sweep.lock"
    if ! mkdir "$lock" 2>/dev/null; then
        local holder=""
        [ -f "$lock/pid" ] && holder="$(cat "$lock/pid" 2>/dev/null || true)"
        if [ -n "$holder" ] && kill -0 "$holder" 2>/dev/null; then
            _ok "finalize_pending $label: another run holds the sweep lock (pid $holder) — skipping"
            return 0
        fi
        _warn "finalize_pending $label: reclaiming stale sweep lock"
        rm -rf "$lock"
        mkdir "$lock" 2>/dev/null || {
            _warn "finalize_pending $label: could not take sweep lock — skipping"
            return 0
        }
    fi
    echo "$$" >"$lock/pid" 2>/dev/null || true

    bash "$_script_dir/finalize_pending.sh" "$_jobs_root" --quiet ||
        _warn "finalize_pending $label exited non-zero (continuing)"
    rm -rf "$lock"
}

# Catch up any orphan bundles left by earlier bare `harbor run` invocations
# before starting a new run. finalize_pending.sh silently exits when there is
# nothing pending, so this is a no-op on a clean tree.
_sweep_pending pre-sweep

# --- judge routing --------------------------------------------------------
# rewardkit runs inside the *verifier* container and calls litellm, which reads
# ANTHROPIC_API_BASE from its environment. Harbor's --ve injects env there, so
# pointing the judge at the bridge needs no harness change — only the port,
# which the launcher would otherwise pick for itself. So when judging is on we
# choose the port here and hand it to the launcher, keeping one source of truth
# for the container-facing hostname (launcher.default_container_host()).
LAUNCHER_ARGS=()
CODEX_LAUNCHER_PREFIX=()
if [ -n "$JUDGE_MODEL" ]; then
    # REWARDKIT_JUDGE overrides each rubric's [judge] field, so one flag
    # re-points every rubric in the task without editing any of them.
    if [ "$JUDGE_PROVIDER" = "codex" ] || [ "$JUDGE_PROVIDER" = "openai" ]; then
        CODEX_BRIDGE_PORT="${ANUBIS_CODEX_BRIDGE_PORT:-$("$PYTHON" - <<'PY'
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()
PY
)}"
        CODEX_CONTAINER_HOST="$(PYTHONPATH="$_script_dir" "$PYTHON" -c \
            'from codex_oauth.launcher import default_container_host; print(default_container_host())')"
        CODEX_JUDGE_URL="http://${CODEX_CONTAINER_HOST}:${CODEX_BRIDGE_PORT}"
        # The verifier must present the same secret the bridge expects, so it
        # cannot be left to the launcher's per-run random default.
        if [ -z "${ANUBIS_CODEX_BRIDGE_SECRET:-}" ]; then
            ANUBIS_CODEX_BRIDGE_SECRET="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(24))')"
            export ANUBIS_CODEX_BRIDGE_SECRET
        fi
        if [ -n "$JUDGE_MODEL" ] && [ "$JUDGE_MODEL" != "$DEFAULT_JUDGE" ]; then
            _warn "--judge-with '$JUDGE_MODEL' is ignored on the codex route; using \$ANUBIS_CODEX_JUDGE_MODEL."
        fi
        JUDGE_MODEL="${ANUBIS_CODEX_JUDGE_MODEL:-$DEFAULT_CODEX_JUDGE}"
        # Nested before harbor: the Claude launcher starts the agent's bridge,
        # this one starts the judge's, and harbor runs inside both.
        CODEX_LAUNCHER_PREFIX=("$PYTHON" -m codex_oauth.launcher
                               --port "$CODEX_BRIDGE_PORT" --check-container --)
        # Both names: litellm reads OPENAI_API_BASE, the OpenAI SDK reads
        # OPENAI_BASE_URL, and rewardkit may route through either.
        HARBOR_ARGS+=(
            "--ve" "REWARDKIT_JUDGE=$JUDGE_MODEL"
            "--ve" "OPENAI_API_BASE=$CODEX_JUDGE_URL"
            "--ve" "OPENAI_BASE_URL=$CODEX_JUDGE_URL"
            "--ve" "OPENAI_API_KEY=$ANUBIS_CODEX_BRIDGE_SECRET"
            # Separate verifier environments inherit the environment baseline,
            # not the agent-phase allowlist. Permit only the exact host-side
            # bridge name so RewardKit can reach the local Codex bridge.
            "--allow-environment-host" "$CODEX_CONTAINER_HOST"
        )
        _ok "judge: $JUDGE_MODEL via $CODEX_JUDGE_URL (ChatGPT subscription)"
    else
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
        HARBOR_ARGS+=(
            "--ve" "REWARDKIT_JUDGE=$JUDGE_MODEL"
            "--ve" "ANTHROPIC_API_BASE=$JUDGE_BASE_URL"
            "--ve" "ANTHROPIC_API_KEY=$ANUBIS_CC_BRIDGE_SECRET"
        )
        _ok "judge: $JUDGE_MODEL via $JUDGE_BASE_URL (subscription)"
    fi
    # rewardkit prefers ANTHROPIC_API_KEY over a subscription token unless
    # REWARDKIT_FORCE_OAUTH is set — which would send a raw OAuth token the
    # bridge rejects. Warn rather than silently produce all-zero rubric scores.
    if [ -n "${REWARDKIT_FORCE_OAUTH:-}" ]; then
        _warn "REWARDKIT_FORCE_OAUTH is set; unsetting it — it would bypass the bridge secret and 401 every criterion."
        unset REWARDKIT_FORCE_OAUTH
    fi
fi

# --- concurrency ----------------------------------------------------------
# Force sequential trials unless the caller says otherwise. Harbor defaults to
# 4, and concurrent trials each run their own `apt-get install` plus a Claude
# Code download; three at once exceeded the 360s agent-setup ceiling and killed
# every trial in a pass@3 with AgentSetupTimeoutError. Sequential costs wall
# clock, not correctness -- and a lost run costs far more of both.
_has_concurrency=0
for arg in ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"}; do
    case "$arg" in
        -n|--n-concurrent|--n-concurrent=*) _has_concurrency=1 ;;
    esac
done
if [ "$_has_concurrency" -eq 0 ]; then
    HARBOR_ARGS+=("--n-concurrent" "1")
    _ok "concurrency: 1 (sequential; pass -n N to override)"
fi

# The post-run finalize step below can only locate the job directory when it
# knows the job name, and harbor otherwise picks an unpredictable timestamp.
# Without this, omitting --job-name silently skipped grading altogether.
_has_job_name=0
for arg in ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"}; do
    case "$arg" in
        --job-name|--job-name=*) _has_job_name=1 ;;
    esac
done
if [ "$_has_job_name" -eq 0 ]; then
    _gen_task=""
    _gen_prev=""
    for arg in ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"}; do
        case "$_gen_prev" in
            -p|--path) _gen_task="$arg" ;;
        esac
        case "$arg" in
            --path=*) _gen_task="${arg#*=}" ;;
        esac
        _gen_prev="$arg"
    done
    _gen_name="$(basename "${_gen_task:-job}")-$(date +%Y%m%d-%H%M%S)"
    HARBOR_ARGS+=("--job-name" "$_gen_name")
    _ok "job name: $_gen_name (generated so grading can locate the output)"
fi

# Separate verifier environments do not share /logs/agent with the agent
# container. Harbor's supported artifact channel copies declared paths through
# the host and into that isolated verifier. RewardKit reads the ATIF transcript
# from this exact path, so declare it for every run unless the caller already
# did. Without this, a successful (and paid) agent rollout can become
# ungradeable with RewardFileNotFoundError.
_has_agent_trajectory_artifact=0
_prev=""
for arg in ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"}; do
    if [ "$_prev" = "--artifact" ] && [ "$arg" = "/logs/agent/trajectory.json" ]; then
        _has_agent_trajectory_artifact=1
    fi
    case "$arg" in
        --artifact=/logs/agent/trajectory.json) _has_agent_trajectory_artifact=1 ;;
    esac
    _prev="$arg"
done
if [ "$_has_agent_trajectory_artifact" -eq 0 ]; then
    HARBOR_ARGS+=("--artifact" "/logs/agent/trajectory.json")
    _ok "verifier handoff: /logs/agent/trajectory.json"
fi

# --- agent provider env ---------------------------------------------------
# On the Z.ai route the agent must reach Z.ai rather than the subscription
# bridge. The bridge still starts, because the judge needs it; only the harbor
# process's inherited environment is re-pointed, via an `env` wrapper rather
# than a global export so nothing else in this shell is affected.
AGENT_ENV_PREFIX=()
if [ "$MODEL_ROUTE" = "zai" ]; then
    ZAI_BASE_URL="${ANUBIS_ZAI_BASE_URL:-$(conf_get ANUBIS_ZAI_BASE_URL)}"
    [ -n "$ZAI_BASE_URL" ] || ZAI_BASE_URL="$ZAI_BASE_URL_DEFAULT"
    ZAI_API_KEY="${ANUBIS_ZAI_API_KEY:-$(conf_get ANUBIS_ZAI_API_KEY)}"
    # Fall back to the credential `glm login` already wrote, so a laptop set up
    # for the standalone zai-bridge needs no extra harness configuration.
    if [ -z "$ZAI_API_KEY" ] && [ -f "$HOME/.zai_api_key" ]; then
        ZAI_API_KEY="$(tr -d '[:space:]' < "$HOME/.zai_api_key")"
    fi
    if [ -z "$ZAI_API_KEY" ]; then
        _err "model '$MODEL_STRING' needs a Z.ai API key and none is configured."
        _err "Add ANUBIS_ZAI_API_KEY=<key> to $CONF, export it, or run 'glm login'."
        exit 5
    fi
    # `env -u CLAUDE_CODE_OAUTH_TOKEN` is load-bearing: it guarantees a Claude
    # subscription bearer can never be transmitted to a third-party endpoint.
    # Both key variables are set because harbor forwards whichever it finds,
    # and Z.ai honours ANTHROPIC_AUTH_TOKEN.
    AGENT_ENV_PREFIX=(env -u CLAUDE_CODE_OAUTH_TOKEN
                      "ANTHROPIC_BASE_URL=$ZAI_BASE_URL"
                      "ANTHROPIC_API_KEY=$ZAI_API_KEY"
                      "ANTHROPIC_AUTH_TOKEN=$ZAI_API_KEY")
    _ok "model: $MODEL_STRING via Z.ai ($ZAI_BASE_URL)"
    _warn "GLM route: the agent bypasses the subscription bridge and bills your Z.ai key."
    _warn "The judge stays on ${JUDGE_MODEL:-$DEFAULT_JUDGE} via the subscription."
elif [ "$MODEL_ROUTE" = "bedrock" ]; then
    if [ "$AGENT_NAME" != "openhands" ] && [ "$AGENT_NAME" != "openhands-sdk" ]; then
        _err "the Bedrock route supports only the openhands and openhands-sdk agents."
        _err "Remove --agent or pass --agent openhands."
        exit 2
    fi
    BEDROCK_API_KEY="${ANUBIS_BEDROCK_API_KEY:-$(conf_get ANUBIS_BEDROCK_API_KEY)}"
    BEDROCK_REGION="${ANUBIS_BEDROCK_REGION:-$(conf_get ANUBIS_BEDROCK_REGION)}"
    [ -n "$BEDROCK_REGION" ] || BEDROCK_REGION="$BEDROCK_REGION_DEFAULT"
    if [ -z "$BEDROCK_API_KEY" ]; then
        _err "the Bedrock route needs ANUBIS_BEDROCK_API_KEY and none is configured."
        _err "Add it to $CONF or export it before running."
        exit 5
    fi
    if [ -z "${BEDROCK_MODEL_ARN:-}" ]; then
        _err "the Bedrock route needs ANUBIS_BEDROCK_MODEL_ARN and none is configured."
        _err "Add the application inference profile ARN to $CONF."
        exit 5
    fi
    if [[ ! "$BEDROCK_MODEL_ARN" =~ ^arn:aws:bedrock:[a-z0-9-]+:[0-9]{12}:(application-inference-profile|inference-profile)/[^[:space:]]+$ ]]; then
        _err "ANUBIS_BEDROCK_MODEL_ARN is not a supported Bedrock inference-profile ARN."
        _err "Expected arn:aws:bedrock:<region>:<12-digit-account>:application-inference-profile/<id>."
        exit 5
    fi
    BEDROCK_ARN_REGION="$(printf '%s' "$BEDROCK_MODEL_ARN" | cut -d: -f4)"
    if [ "$BEDROCK_ARN_REGION" != "$BEDROCK_REGION" ]; then
        _err "Bedrock region mismatch: ARN uses '$BEDROCK_ARN_REGION' but ANUBIS_BEDROCK_REGION is '$BEDROCK_REGION'."
        exit 5
    fi
    BEDROCK_RUNTIME_HOST="bedrock-runtime.${BEDROCK_REGION}.amazonaws.com"
    AGENT_ENV_PREFIX=(env
                      -u CLAUDE_CODE_OAUTH_TOKEN
                      -u ANTHROPIC_BASE_URL
                      -u ANTHROPIC_API_KEY
                      -u ANTHROPIC_AUTH_TOKEN
                      -u CLAUDE_CODE_USE_BEDROCK
                      -u AWS_BEARER_TOKEN_BEDROCK
                      -u AWS_REGION_NAME
                      -u AWS_REGION)
    HARBOR_ARGS+=("--allow-agent-host" "$BEDROCK_RUNTIME_HOST")
    _ok "model: $MODEL_STRING via AWS Bedrock profile ($BEDROCK_REGION)"
    _warn "Bedrock route: the agent bypasses the subscription bridge and bills your AWS account."
    _warn "The judge stays on ${JUDGE_MODEL:-$DEFAULT_JUDGE} via its configured provider."
elif [ "$has_model" -ne 0 ]; then
    _ok "model: $MODEL_STRING (subscription bridge)"
fi

# --- openhands LLM_* env --------------------------------------------------
# OpenHands's LiteLLM reads LLM_BASE_URL / LLM_API_KEY / LLM_MODEL, not the
# ANTHROPIC_* names the claude-code launcher exports. Compute the bridge URL
# here (the same helper --judge-with uses) so harbor's --ae forwards the
# translation into the agent's env. Both routes handled: subscription -> OAuth
# bridge, zai -> Z.ai's anthropic-compat endpoint.
case "$AGENT_NAME" in
    openhands|openhands-sdk)
        # LiteLLM prefix selects the provider-specific wire format.
        if [ "$MODEL_ROUTE" = "bedrock" ]; then
            _oh_llm_model="bedrock/$BEDROCK_MODEL_ARN"
        else
            _oh_llm_model="anthropic/$MODEL_STRING"
        fi
        _oh_llm_url=""
        _oh_llm_key=""
        if [ "$MODEL_ROUTE" = "zai" ]; then
            _oh_llm_url="$ZAI_BASE_URL"
            _oh_llm_key="$ZAI_API_KEY"
        elif [ "$MODEL_ROUTE" = "bedrock" ]; then
            _oh_llm_key="$BEDROCK_API_KEY"
        else
            # Pre-pick the bridge port when --judge-with hasn't already done so,
            # then reuse whichever it settled on. The launcher would otherwise
            # pick its own and we would have no way to reach it via --ae.
            if [ -z "$BRIDGE_PORT" ]; then
                BRIDGE_PORT="${ANUBIS_CC_BRIDGE_PORT:-$("$PYTHON" - <<'PY'
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()
PY
)}"
                LAUNCHER_ARGS+=("--port" "$BRIDGE_PORT")
            fi
            if [ -z "$CONTAINER_HOST" ]; then
                CONTAINER_HOST="$(PYTHONPATH="$_script_dir" "$PYTHON" -c \
                    'from claude_oauth.launcher import default_container_host; print(default_container_host())')"
            fi
            if [ -z "${ANUBIS_CC_BRIDGE_SECRET:-}" ]; then
                _err "openhands on the subscription bridge needs ANUBIS_CC_BRIDGE_SECRET so the agent can authenticate."
                _err "Run 'scripts/anubis-auth setup' then 'source scripts/anubis-auth login'."
                exit 1
            fi
            _oh_llm_url="http://${CONTAINER_HOST}:${BRIDGE_PORT}"
            _oh_llm_key="$ANUBIS_CC_BRIDGE_SECRET"
        fi
        HARBOR_ARGS+=(
            "--ae" "LLM_API_KEY=$_oh_llm_key"
            "--ae" "LLM_RUNTIME_MODEL=$_oh_llm_model"
            "--ae" "LLM_TEMPERATURE=${LLM_TEMPERATURE:-$DEFAULT_LLM_TEMPERATURE}"
            "--ae" "LLM_MAX_OUTPUT_TOKENS=${LLM_MAX_OUTPUT_TOKENS:-$DEFAULT_LLM_MAX_OUTPUT_TOKENS}"
            "--ae" "MAX_ITERATIONS=${MAX_ITERATIONS:-$DEFAULT_MAX_ITERATIONS}"
        )
        if [ "$MODEL_ROUTE" = "bedrock" ]; then
            HARBOR_ARGS+=(
                "--ae" "AWS_BEARER_TOKEN_BEDROCK=$BEDROCK_API_KEY"
                "--ae" "AWS_REGION_NAME=$BEDROCK_REGION"
                "--ae" "AWS_REGION=$BEDROCK_REGION"
                "--ae" "LITELLM_LOCAL_MODEL_COST_MAP=True"
            )
        else
            HARBOR_ARGS+=("--ae" "LLM_BASE_URL=$_oh_llm_url")
        fi
        # Optional knobs (reference doesn't set them; forward only when caller does).
        [ -n "${LLM_MAX_INPUT_TOKENS:-}" ]         && HARBOR_ARGS+=("--ae" "LLM_MAX_INPUT_TOKENS=$LLM_MAX_INPUT_TOKENS")
        [ -n "${LLM_REASONING_EFFORT:-}" ]         && HARBOR_ARGS+=("--ae" "LLM_REASONING_EFFORT=$LLM_REASONING_EFFORT")
        # Extended thinking budget: Anthropic-only. Default on the subscription
        # (Anthropic) route so every run emits genuine thinking tokens; opt-in
        # on zai/glm because glm-5.3 doesn't support extended-thinking (LiteLLM
        # would 400 or silently drop). Caller env override wins on both routes.
        if [ "$MODEL_ROUTE" = "subscription" ]; then
            HARBOR_ARGS+=("--ae" "LLM_EXTENDED_THINKING_BUDGET=${LLM_EXTENDED_THINKING_BUDGET:-$DEFAULT_LLM_EXTENDED_THINKING_BUDGET}")
            _oh_thinking_display="${LLM_EXTENDED_THINKING_BUDGET:-$DEFAULT_LLM_EXTENDED_THINKING_BUDGET}"
        elif [ -n "${LLM_EXTENDED_THINKING_BUDGET:-}" ]; then
            HARBOR_ARGS+=("--ae" "LLM_EXTENDED_THINKING_BUDGET=$LLM_EXTENDED_THINKING_BUDGET")
            _oh_thinking_display="$LLM_EXTENDED_THINKING_BUDGET"
        else
            _oh_thinking_display="off ($MODEL_ROUTE route)"
        fi
        _ok "openhands env: LLM_MODEL=$_oh_llm_model LLM_TEMPERATURE=${LLM_TEMPERATURE:-$DEFAULT_LLM_TEMPERATURE} LLM_MAX_OUTPUT_TOKENS=${LLM_MAX_OUTPUT_TOKENS:-$DEFAULT_LLM_MAX_OUTPUT_TOKENS} MAX_ITERATIONS=${MAX_ITERATIONS:-$DEFAULT_MAX_ITERATIONS} LLM_EXTENDED_THINKING_BUDGET=$_oh_thinking_display"
        ;;
esac

if [ "$NEEDS_CLAUDE_BRIDGE" -eq 1 ]; then
    CMD=("$PYTHON" -m claude_oauth.launcher ${LAUNCHER_ARGS[@]+"${LAUNCHER_ARGS[@]}"} -- ${CODEX_LAUNCHER_PREFIX[@]+"${CODEX_LAUNCHER_PREFIX[@]}"} ${AGENT_ENV_PREFIX[@]+"${AGENT_ENV_PREFIX[@]}"} "$HARBOR_BIN" run ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"})
else
    CMD=(${CODEX_LAUNCHER_PREFIX[@]+"${CODEX_LAUNCHER_PREFIX[@]}"} ${AGENT_ENV_PREFIX[@]+"${AGENT_ENV_PREFIX[@]}"} "$HARBOR_BIN" run ${HARBOR_ARGS[@]+"${HARBOR_ARGS[@]}"})
fi

_print_redacted_command() {
    local _arg _name _safe
    for _arg in "$@"; do
        _safe="$_arg"
        case "$_arg" in
            *=*)
                _name="${_arg%%=*}"
                case "$_name" in
                    *KEY*|*TOKEN*|*SECRET*) _safe="${_name}=REDACTED" ;;
                esac
                ;;
        esac
        printf '  %q' "$_safe"
    done
    printf '\n'
}

# --- pre-flight: will this run's usage reach Odoo? ------------------------
# Every trajectory spends real subscription quota, and that spend is only
# recoverable as a billing record if the usage wiring is correct. It is not
# self-announcing when it is wrong: an unset ANUBIS_USAGE_API_URL means the
# record is written locally and silently never sent, and a wrong
# ANUBIS_PROJECT_ID books the spend against the wrong project just as quietly.
# Either way the run succeeds and looks fine.
#
# So this is a hard gate on a real run, with no bypass flag: a run whose cost
# cannot be attributed is not worth starting, and an override would be reached
# for by exactly the person who most needs the check.
#
# A --dry-run spends nothing, so gating it would protect nothing. There the
# result is reported and the run continues, which also makes --dry-run the way
# to inspect the wiring without committing to a trial.
if [ ! -x "$_script_dir/preflight_usage.py" ]; then
    _err "preflight_usage.py is missing from $_script_dir."
    _err "The usage wiring cannot be verified, so the run is refused."
    exit 5
fi
if [ "$DRY_RUN" -eq 1 ]; then
    "$PYTHON" "$_script_dir/preflight_usage.py" --no-probe \
        || _warn "usage wiring is incomplete; a real run would be refused here"
elif ! "$PYTHON" "$_script_dir/preflight_usage.py"; then
    _err "Usage reporting is not wired, so this run's cost could not be booked."
    _err "Fix the configuration above, then run again."
    exit 5
fi

if [ "$DRY_RUN" -eq 1 ]; then
    _ok "would run:"
    _print_redacted_command "${CMD[@]}"
    exit 0
fi

# --- pre-flight: is the subscription actually spendable? -------------------
# A trial whose account is exhausted does not fail fast: Claude Code retries
# against the dead credential for the better part of an hour, then records
# reward 0.0 -- indistinguishable from genuine agent failure. One ~30-token
# call up front turns a 45-minute silent write-off into an immediate abort.
# Deliberately conservative: only a confirmed 401/exhausted response blocks the
# run. Anything else (network blip, bridge hiccup) warns and continues, so
# pre-flight can never become a new way for a good run to fail.
if [ "$SKIP_PREFLIGHT" -eq 0 ]; then
    if [ "$MODEL_ROUTE" = "bedrock" ]; then
        _ok "pre-flight: resolving AWS Bedrock runtime host ($BEDROCK_RUNTIME_HOST)"
        if ! "$PYTHON" - "$BEDROCK_RUNTIME_HOST" <<'PYBEDROCK'
import socket
import sys

socket.getaddrinfo(sys.argv[1], 443, type=socket.SOCK_STREAM)
PYBEDROCK
        then
            _err "AWS Bedrock runtime host could not be resolved: $BEDROCK_RUNTIME_HOST"
            exit 4
        fi
        _ok "pre-flight: AWS Bedrock runtime host resolved"
    fi

    # Z.ai side first. A bad key or a model string Z.ai does not serve would
    # otherwise surface only once a trial is already running; one ~4-token call
    # catches both in about a second. It also reports which model actually
    # answered, since Z.ai maps Claude names to GLM models server-side and an
    # unpinned run would record an opaque cohort.
    if [ "$MODEL_ROUTE" = "zai" ]; then
        _ok "pre-flight: checking Z.ai ($MODEL_STRING)"
        set +e
        _zpf_out="$("$PYTHON" - "$ZAI_BASE_URL" "$ZAI_API_KEY" "$MODEL_STRING" <<'PYZ' 2>&1
import sys
try:
    import httpx
except ImportError:
    print("SKIP no httpx"); sys.exit(0)
base, key, model = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    r = httpx.post(base.rstrip("/") + "/v1/messages", timeout=60,
        headers={"x-api-key": key, "authorization": "Bearer " + key,
                 "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": model, "max_tokens": 4,
              "messages": [{"role": "user", "content": "ok"}]})
except Exception as e:
    print(f"SKIP probe error: {e}"); sys.exit(0)
if r.status_code == 200:
    served = ""
    try:
        served = (r.json() or {}).get("model") or ""
    except Exception:
        pass
    print(f"OK served={served}"); sys.exit(0)
body = r.text[:200]
if r.status_code in (401, 403):
    print(f"BADKEY http {r.status_code}: {body}"); sys.exit(8)
if r.status_code in (400, 404) and "model" in r.text.lower():
    print(f"BADMODEL http {r.status_code}: {body}"); sys.exit(7)
if r.status_code == 429 or "insufficient" in r.text.lower():
    print(f"EXHAUSTED http {r.status_code}: {body}"); sys.exit(9)
print(f"SKIP http {r.status_code}: {body}")
PYZ
)"
        _zpf_status=$?
        set -e
        case "$_zpf_status" in
            7)  _err "Z.ai does not serve model '$MODEL_STRING'."
                _err "  $(printf '%s' "$_zpf_out" | grep -m1 BADMODEL)"
                _err "Set ANUBIS_GLM_MODEL=<string> in $CONF, or pass -m <literal>."
                exit 4 ;;
            8)  _err "Z.ai rejected the API key."
                _err "  $(printf '%s' "$_zpf_out" | grep -m1 BADKEY)"
                _err "Re-run 'glm login', or fix ANUBIS_ZAI_API_KEY in $CONF."
                exit 4 ;;
            9)  _err "the Z.ai Coding Plan is not spendable right now:"
                _err "  $(printf '%s' "$_zpf_out" | grep -m1 EXHAUSTED)"
                _err "Quota refreshes on 5-hour rolling windows. Wait, or pass --skip-preflight."
                exit 4 ;;
        esac
        case "$_zpf_out" in
            *OK*)   _ok "pre-flight: Z.ai OK (served: $(printf '%s' "$_zpf_out" | sed -n 's/.*served=//p' | head -1))" ;;
            *SKIP*) _warn "pre-flight: Z.ai check inconclusive, continuing: $(printf '%s' "$_zpf_out" | grep -m1 SKIP)" ;;
        esac
    fi

    if [ "$NEEDS_CLAUDE_BRIDGE" -eq 0 ]; then
        _ok "pre-flight: Claude subscription is not used; skipping its quota check"
    else
    _ok "pre-flight: checking subscription quota"
    export PYTHONPATH="$_script_dir${PYTHONPATH:+:$PYTHONPATH}"
    _pf_model="$(_harbor_arg_value --model || true)"
    [ -n "$_pf_model" ] || _pf_model="$DEFAULT_MODEL"
    # On the GLM route the agent never touches the subscription, so probing it
    # with a GLM string would ask Anthropic about a model it has never heard
    # of. The subscription is still spent -- by the judge -- so probe that
    # instead and keep the quota check meaningful.
    if [ "$MODEL_ROUTE" = "zai" ] || [ "$MODEL_ROUTE" = "bedrock" ]; then
        # The agent never touches the subscription on this route, so probe what
        # does. That is only the judge, and only while the judge is Anthropic --
        # probing api.anthropic.com with a GPT model id would 404 and degrade
        # the quota check to noise.
        if [ "$JUDGE_PROVIDER" = "codex" ] || [ "$JUDGE_PROVIDER" = "openai" ]; then
            _pf_model="$DEFAULT_JUDGE"
            _ok "pre-flight: agent on $MODEL_ROUTE and judge on Codex; probing the subscription with $_pf_model only to confirm it is spendable"
        else
            _pf_model="${JUDGE_MODEL:-$DEFAULT_JUDGE}"
            _ok "pre-flight: agent runs on $MODEL_ROUTE; probing judge model instead"
        fi
    fi
    set +e
    _pf_out="$("$PYTHON" -m claude_oauth.launcher --container-host 127.0.0.1 -- \
        "$PYTHON" - "$_pf_model" <<'PYPF' 2>&1
import os, sys
try:
    import httpx
except ImportError:
    print("SKIP no httpx"); sys.exit(0)
base = os.environ.get("ANTHROPIC_BASE_URL", "").strip()
key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
if not base or not key:
    print("SKIP bridge env missing"); sys.exit(0)
try:
    r = httpx.post(base.rstrip("/") + "/v1/messages", timeout=60,
        headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": sys.argv[1], "max_tokens": 4,
              "messages": [{"role": "user", "content": "ok"}]})
except Exception as e:
    print(f"SKIP probe error: {e}"); sys.exit(0)
if r.status_code == 200:
    print("OK"); sys.exit(0)
if r.status_code in (401, 429) or "exhausted" in r.text.lower():
    print(f"EXHAUSTED http {r.status_code}: {r.text[:200]}"); sys.exit(9)
print(f"SKIP http {r.status_code}: {r.text[:200]}")
PYPF
)"
    _pf_status=$?
    set -e
    if [ "$_pf_status" -eq 9 ]; then
        _err "subscription is not spendable right now:"
        _err "  $(printf '%s' "$_pf_out" | grep -m1 EXHAUSTED)"
        _err "Every trial would burn wall-clock and then record a bogus 0.0."
        _err "Wait for the quota window, add a second account"
        _err "('scripts/anubis-auth add account_b'), or pass --skip-preflight."
        exit 4
    fi
    case "$_pf_out" in
        *OK*)   _ok "pre-flight: quota OK ($_pf_model)" ;;
        *SKIP*) _warn "pre-flight inconclusive, continuing: $(printf '%s' "$_pf_out" | grep -m1 SKIP)" ;;
        *)      _warn "pre-flight inconclusive, continuing" ;;
    esac
    fi
fi

if [ "$NEEDS_CLAUDE_BRIDGE" -eq 1 ]; then
    _ok "starting Claude bridge, then running Harbor (secret-bearing arguments are not logged)"
else
    _ok "starting provider-specific route, then running Harbor (secret-bearing arguments are not logged)"
fi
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
if [ "$NO_GRADE" -eq 1 ]; then
    [ -n "$_this_job_dir" ] && _warn "grading skipped (--no-grade). Run later: scripts/finalize_outputs.sh $_this_job_dir"
elif [ -n "$_this_job_dir" ] && [ -x "$_script_dir/finalize_outputs.sh" ]; then
    "$_script_dir/finalize_outputs.sh" "$_this_job_dir" || _warn "finalize_outputs.sh exited non-zero (post-run only, harbor exit is preserved)"
fi
if [ -n "$_this_job_dir" ]; then
    "$PYTHON" "$_script_dir/aggregate_logs.py" "$_this_job_dir" || _warn "aggregate_logs.py exited non-zero"
fi

# --- integrity report ------------------------------------------------------
# A trial killed by auth or timeout still writes reward 0.0, and harbor folds
# that into result.json's mean and pass_at_k. pass_summary.json excludes them,
# but the two files then disagree and the harbor one reads lower. Say so
# explicitly rather than letting a corrupted mean be quoted as a result.
if [ -n "$_this_job_dir" ]; then
    _n_err=$(find "$_this_job_dir" -maxdepth 2 -name exception.txt 2>/dev/null | wc -l | tr -d ' ')
    _n_ok=$(find "$_this_job_dir" -maxdepth 3 -path '*/verifier/reward.json' 2>/dev/null | wc -l | tr -d ' ')
    echo
    if [ "$_n_err" -gt 0 ]; then
        _warn "INTEGRITY: $_n_err trial(s) errored and recorded a bogus 0.0."
        _warn "  Those 0.0s are infrastructure failures, not agent scores."
        _warn "  pass_summary.json excludes them; result.json does NOT --"
        _warn "  do not quote result.json's mean or pass_at_k for this job."
        for _e in "$_this_job_dir"/*/exception.txt; do
            [ -f "$_e" ] || continue
            _reason=$(grep -oE '"?api_error_status"?:? ?[0-9]+|AgentSetupTimeoutError|AgentTimeoutError|all [0-9]+ accounts exhausted' "$_e" 2>/dev/null | head -1)
            _warn "  - $(basename "$(dirname "$_e")"): ${_reason:-see exception.txt}"
        done
        _warn "  Valid trials: $((_n_ok - _n_err)) of $_n_ok"
    else
        _ok "INTEGRITY: all $_n_ok trial(s) completed cleanly; scores are trustworthy."
    fi
    _ok "results: $_this_job_dir"
    [ -f "$_this_job_dir/pass_summary.json" ] && _ok "summary: $_this_job_dir/pass_summary.json"
fi

if [ -n "$_this_job_dir" ] && [ -x "$_script_dir/reshape_trajectories.py" ]; then
    "$PYTHON" "$_script_dir/reshape_trajectories.py" "$_this_job_dir" --quiet 2>/dev/null || _warn "reshape_trajectories.py exited non-zero"
fi

# Belt-and-suspenders: sweep the whole jobs-dir for any other bundle that
# finished but didn't get finalized (e.g. parallel bare `harbor run` that
# completed while this wrapper was busy). No-op when nothing is pending.
_sweep_pending post-sweep

# Last step, deliberately after grading and after the pending sweep: give the
# job directory the task's name instead of its uuid. Everything upstream takes
# the job dir as an argument path, and finalize_pending decides by the presence
# of pass_summary.json, so renaming here is inert. The trial layout inside,
# including trajectory/Run <N>/, belongs to reshape_trajectories.py.
if [ -n "$_this_job_dir" ] && [ -x "$_script_dir/name_job_by_task.py" ]; then
    "$PYTHON" "$_script_dir/name_job_by_task.py" "$_this_job_dir" --apply \
        || _warn "name_job_by_task.py exited non-zero (job left under its original name)"
fi

# Build the sole hand-off tree: one directory per task holding the task
# definition alongside every model's trajectories, per scripts/STRUCTURE.md.
# Each run retains report.json, trajectory_usage.json, reward.json,
# reward_raw.json, reward-details.json and test-stdout.txt.
#
# Reads forge_tasks/ for the task side and declines quietly when that is absent,
# which is the normal case on a branch that carries only the harness.
# Non-fatal on the same terms as above.
if [ -d "$_jobs_root" ] && [ -x "$_script_dir/package_rfp_bundles.py" ]; then
    _rfp_root="${ANUBIS_RFP_OUTPUT_ROOT:-$(dirname "$_jobs_root")/Output_RFP}"
    "$PYTHON" "$_script_dir/package_rfp_bundles.py" --jobs "$_jobs_root" --out "$_rfp_root" \
        || _warn "package_rfp_bundles.py exited non-zero (the bundle itself is unaffected)"
fi

exit "$_run_status"
}

main "$@"
