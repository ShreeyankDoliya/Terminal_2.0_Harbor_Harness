#!/bin/bash
set -euo pipefail

install -m 0644 /solution/solve.py /app/decode.py

for capture in /app/data/sample_*.{{FORMAT_EXT}}; do
    expected="${capture%.{{FORMAT_EXT}}}.json"
    python3 - "$capture" "$expected" <<'PY'
import json
import subprocess
import sys

capture, expected = sys.argv[1], sys.argv[2]
produced = subprocess.run(
    ["python3", "/app/decode.py", capture],
    capture_output=True,
    text=True,
    check=True,
).stdout
if json.loads(produced) != json.loads(open(expected).read()):
    sys.exit(f"decoder disagrees with the answer key on {capture}")
PY
done

echo "[oracle] decoder matches all labelled {{FORMAT_TAG}} samples"
