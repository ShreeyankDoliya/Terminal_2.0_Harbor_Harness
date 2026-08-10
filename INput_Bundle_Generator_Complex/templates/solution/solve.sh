#!/bin/bash
set -euo pipefail

cp /solution/solve.py /app/solve.py
python3 /app/solve.py

test -s /app/report.json
python3 -c 'import json; obj = json.load(open("/app/report.json")); assert isinstance(obj, dict) and obj, "empty report"'

echo "[oracle] /app/report.json produced OK"
