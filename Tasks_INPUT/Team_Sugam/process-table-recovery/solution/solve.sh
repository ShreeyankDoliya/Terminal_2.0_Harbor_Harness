#!/bin/bash
set -euo pipefail

# The single reference implementation is installed as BOTH the decoder and
# the encoder; it dispatches on argc internally.
install -m 0644 /solution/solve.py /app/decode.py
install -m 0644 /solution/solve.py /app/encode.py

# 1. Every labelled sample must decode to exactly its answer key.
for capture in /app/data/sample_*.psnp; do
    expected="${capture%.psnp}.json"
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

# 2. Every capture (labelled + unlabelled + damaged) must survive a
#    decode -> encode -> byte-identical round trip when it decodes cleanly.
#    Damaged captures decode to an error object and are skipped here.
for capture in /app/data/sample_*.psnp /app/data/field_*.psnp; do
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
    sys.exit(0)  # damaged capture; nothing to round-trip
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as jf:
    jf.write(decoded)
    doc_path = jf.name
out_path = capture + ".roundtrip"
subprocess.run(
    ["python3", "/app/encode.py", doc_path, out_path],
    check=True,
)
if open(out_path, "rb").read() != open(capture, "rb").read():
    sys.exit(f"round trip is not byte-identical for {capture}")
PY
done

echo "[oracle] decoder matches all labelled PROCT samples and round-trips every capture"
