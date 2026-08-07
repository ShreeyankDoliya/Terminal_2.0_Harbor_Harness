#!/bin/bash
set -euo pipefail

# The reference program dispatches on argument count, so the same file serves
# as both the decoder and the encoder required by task.toml artifacts.
install -m 0644 /solution/solve.py /app/decode.py
install -m 0644 /solution/solve.py /app/encode.py

# 1. Every labelled sample must decode to its shipped answer key.
for capture in /app/data/sample_*.jseg; do
    expected="${capture%.jseg}.json"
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

# 2. Every clean capture must survive a decode -> encode round trip byte-exact.
for capture in /app/data/sample_*.jseg /app/data/field_*.jseg; do
    python3 - "$capture" <<'PY'
import json
import subprocess
import sys
import tempfile

capture = sys.argv[1]
decoded = subprocess.run(
    ["python3", "/app/decode.py", capture],
    capture_output=True,
    text=True,
    check=True,
).stdout
doc = json.loads(decoded)
if "error" in doc:
    # Deliberately damaged captures decode to an error object; skip round trip.
    sys.exit(0)
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as jf:
    json.dump(doc, jf)
    doc_path = jf.name
with tempfile.NamedTemporaryFile(suffix=".jseg", delete=False) as bf:
    out_path = bf.name
subprocess.run(["python3", "/app/encode.py", doc_path, out_path], check=True)
if open(out_path, "rb").read() != open(capture, "rb").read():
    sys.exit(f"encoder is not byte-exact on {capture}")
PY
done

echo "[oracle] decoder matches all labelled JRNSEG samples and encoder round-trips byte-exact"
