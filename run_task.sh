#!/usr/bin/env bash
#
# Usage:
#   ./run_task.sh
#   ./run_task.sh <task_path>
#   ./run_task.sh <task_path> <agent>
#   ./run_task.sh <task_path> <agent> <job_name>
#
# Defaults: task=Tasks_INPUT/qtm-format-recovery, agent=oracle,
#           job_name=<task-basename>-<timestamp>.
# Output bundle lands in harness/Output/<job_name>/.

set -euo pipefail

HARNESS_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" &> /dev/null && pwd)"
OUTPUT_DIR="${HARNESS_ROOT}/Output"

TASK_PATH="${1:-${HARNESS_ROOT}/Tasks_INPUT/qtm-format-recovery}"
AGENT="${2:-oracle}"
JOB_NAME="${3:-$(basename "${TASK_PATH}")-$(date +%Y%m%d-%H%M%S)}"

if [[ "${TASK_PATH}" != /* ]]; then
    TASK_PATH="${HARNESS_ROOT}/${TASK_PATH}"
fi

# Resolution order: explicit HARBOR_BIN -> PATH -> the harness's own venv.
# (An absolute default pinned to one developer's home directory silently
# skipped PATH on every other machine.)
HARBOR_BIN="${HARBOR_BIN:-}"
if [[ -z "${HARBOR_BIN}" || ! -x "${HARBOR_BIN}" ]]; then
    HARBOR_BIN="$(command -v harbor || true)"
fi
if [[ -z "${HARBOR_BIN}" && -x "${HARNESS_ROOT}/.venv/bin/harbor" ]]; then
    HARBOR_BIN="${HARNESS_ROOT}/.venv/bin/harbor"
fi
if [[ -z "${HARBOR_BIN}" ]]; then
    echo "error: harbor CLI not found. Install with: uv tool install harbor" >&2
    exit 1
fi

if [[ ! -d "${TASK_PATH}" || ! -f "${TASK_PATH}/task.toml" ]]; then
    echo "error: '${TASK_PATH}' is not a Harbor task directory (task.toml missing)" >&2
    exit 1
fi

mkdir -p "${OUTPUT_DIR}"

echo "==> harbor    : ${HARBOR_BIN}"
echo "==> task      : ${TASK_PATH}"
echo "==> agent     : ${AGENT}"
echo "==> job name  : ${JOB_NAME}"
echo "==> output to : ${OUTPUT_DIR}/${JOB_NAME}"
echo

"${HARBOR_BIN}" run \
    --path "${TASK_PATH}" \
    --agent "${AGENT}" \
    --env docker \
    --n-concurrent 1 \
    --n-attempts 1 \
    --job-name "${JOB_NAME}" \
    --jobs-dir "${OUTPUT_DIR}" \
    -y

echo
echo "==> bundle written to: ${OUTPUT_DIR}/${JOB_NAME}"
echo "==> aggregate result : ${OUTPUT_DIR}/${JOB_NAME}/result.json"
