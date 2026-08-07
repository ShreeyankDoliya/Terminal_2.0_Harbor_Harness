#!/bin/bash
set -euo pipefail

# The reference implementation is a single stdlib-only module that dispatches on
# argument count. It is installed as both the decoder and the encoder artifact.
install -m 0644 /solution/solve.py /app/decode.py
install -m 0644 /solution/solve.py /app/encode.py

# 1) The decoder must reproduce every shipped answer key exactly.
for capture in /app/data/sample_*.pacct; do
    expected="${capture%.pacct}.json"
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

# 2) decode->encode must be byte-identical for every labelled capture.
for capture in /app/data/sample_*.pacct; do
    python3 - "$capture" <<'PY'
import json
import subprocess
import sys
import tempfile
from pathlib import Path

capture = sys.argv[1]
decoded = subprocess.run(
    ["python3", "/app/decode.py", capture],
    capture_output=True,
    text=True,
    check=True,
).stdout
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / "doc.json"
    out = Path(tmp) / "out.pacct"
    src.write_text(decoded)
    subprocess.run(["python3", "/app/encode.py", str(src), str(out)], check=True)
    if out.read_bytes() != Path(capture).read_bytes():
        sys.exit(f"encoder did not reproduce {capture} byte-for-byte")
PY
done

echo "[oracle] decoder and encoder round-trip all labelled PACCT samples"
