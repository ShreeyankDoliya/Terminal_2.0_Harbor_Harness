#!/usr/bin/env bash
# qc3_regrade.sh SOURCE_JOB_DIR TASK_DIR JOB_NAME
# Re-runs verification (test_output + rubric judge) for a recorded job, with the
# judge routed through the Codex subscription bridge instead of an OpenAI API key.
set -euo pipefail

SOURCE="$1"; TASK_DIR="$2"; JOB_NAME="$3"
HARNESS="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPTS="$HARNESS/scripts"
PY="$SCRIPTS/.venv/bin/python3"

PORT="$("$PY" -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')"
HOST="$(PYTHONPATH="$SCRIPTS" "$PY" -c 'from codex_oauth.launcher import default_container_host; print(default_container_host())')"
URL="http://${HOST}:${PORT}"
export ANUBIS_CODEX_BRIDGE_SECRET="${ANUBIS_CODEX_BRIDGE_SECRET:-$("$PY" -c 'import secrets;print(secrets.token_urlsafe(24))')}"
JUDGE_MODEL="${ANUBIS_CODEX_JUDGE_MODEL:-gpt-5.6-sol}"

echo "[qc3] regrade source=$SOURCE task=$TASK_DIR job=$JOB_NAME judge=$JUDGE_MODEL via $URL"

cd "$HARNESS"
exec env PYTHONPATH="$SCRIPTS" "$PY" -m codex_oauth.launcher --port "$PORT" --check-container -- \
  harbor job regrade "$SOURCE" \
    -p "$TASK_DIR" \
    -o "$HARNESS/Output/qc3" \
    --job-name "$JOB_NAME" \
    -n 1 -y \
    --ve "REWARDKIT_JUDGE=$JUDGE_MODEL" \
    --ve "OPENAI_API_BASE=$URL" \
    --ve "OPENAI_BASE_URL=$URL" \
    --ve "OPENAI_API_KEY=$ANUBIS_CODEX_BRIDGE_SECRET" \
    --allow-environment-host "$HOST"
