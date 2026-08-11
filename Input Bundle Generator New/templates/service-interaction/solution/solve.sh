#!/bin/bash
# Oracle dispatcher for {{BUNDLE_NAME}}.
set -euo pipefail

python3 /solution/solve.py

echo "[oracle] drove local service and wrote /app/out/final_state.json + /app/out/report.json"
