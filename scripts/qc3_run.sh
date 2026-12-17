#!/usr/bin/env bash
# qc3_run.sh TASK_DIR AGENT JOB_NAME
# Runs one harbor job (agent = oracle | nop) with the rubric judge routed
# through the Codex subscription bridge instead of an OpenAI API key.
set -euo pipefail

TASK_DIR="$1"; AGENT="$2"; JOB_NAME="$3"; BRIEF="${4:-}"
# AGENT is "oracle" or "nop"; both are routed to the trajectory-writing
# wrappers in scripts/qc3_agents.py so the rubric judge has an ATIF file.
case "$AGENT" in
  oracle) AGENT_IMPL="qc3_agents:OracleWithTrajectory" ;;
  nop)    AGENT_IMPL="qc3_agents:NopWithTrajectory" ;;
  *)      AGENT_IMPL="$AGENT" ;;
esac
HARNESS="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPTS="$HARNESS/scripts"
PY="$SCRIPTS/.venv/bin/python3"

PORT="$("$PY" -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')"
HOST="$(PYTHONPATH="$SCRIPTS" "$PY" -c 'from codex_oauth.launcher import default_container_host; print(default_container_host())')"
URL="http://${HOST}:${PORT}"
export ANUBIS_CODEX_BRIDGE_SECRET="${ANUBIS_CODEX_BRIDGE_SECRET:-$("$PY" -c 'import secrets;print(secrets.token_urlsafe(24))')}"
JUDGE_MODEL="${ANUBIS_CODEX_JUDGE_MODEL:-gpt-5.6-sol}"

echo "[qc3] task=$TASK_DIR agent=$AGENT job=$JOB_NAME judge=$JUDGE_MODEL via $URL"

AK_BRIEF=()
if [[ -n "$BRIEF" ]]; then
  AK_BRIEF=(--ak "brief_file=$BRIEF")
fi

cd "$HARNESS"
exec env PYTHONPATH="$SCRIPTS" "$PY" -m codex_oauth.launcher --port "$PORT" --check-container -- \
  harbor run \
    -p "$TASK_DIR" \
    -o "$HARNESS/Output/qc3" \
    --job-name "$JOB_NAME" \
    --agent "$AGENT_IMPL" \
    --ak "task_dir=$TASK_DIR" \
    ${AK_BRIEF[@]+"${AK_BRIEF[@]}"} \
    -k 1 -n 1 -y \
    --ve "REWARDKIT_JUDGE=$JUDGE_MODEL" \
    --ve "OPENAI_API_BASE=$URL" \
    --ve "OPENAI_BASE_URL=$URL" \
    --ve "OPENAI_API_KEY=$ANUBIS_CODEX_BRIDGE_SECRET" \
    --allow-environment-host "$HOST"
