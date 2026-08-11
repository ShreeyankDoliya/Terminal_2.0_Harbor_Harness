#!/bin/bash
# Oracle dispatcher for {{BUNDLE_NAME}}.
set -euo pipefail

python3 /solution/solve.py

echo "[oracle] repaired CLI and wrote /app/out/config.json + /app/out/report.json"
