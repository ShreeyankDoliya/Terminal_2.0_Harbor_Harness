#!/bin/bash
set -euo pipefail

cp /solution/solve.py /app/decode.py
chmod +x /app/decode.py

for capture in /app/data/capture_*.qtm; do
    expected="${capture%.qtm}.json"
    python3 - "$capture" "$expected" <<'PY'
import json
import subprocess
import sys

capture, expected = sys.argv[1], sys.argv[2]
produced = subprocess.run(
    ["python3", "/app/decode.py", capture],
    capture_output=True, text=True, check=True,
).stdout

if json.loads(produced) != json.loads(open(expected).read()):
    sys.exit(f"decoder disagrees with the answer key on {capture}")
PY
done

echo "reference decoder reproduces all $(ls /app/data/capture_*.qtm | wc -l) answer keys"
