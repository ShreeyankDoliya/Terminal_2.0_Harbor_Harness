#!/bin/bash
set -euo pipefail

# The reference codec is a single file that dispatches on argument count.
# Install it as both the decoder and the encoder artifact.
install -m 0644 /solution/solve.py /app/decode.py
install -m 0644 /solution/solve.py /app/encode.py

# 1) Decoder must reproduce every labelled answer key exactly.
for capture in /app/data/sample_*.ctl; do
    expected="${capture%.ctl}.json"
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

# 2) Full round trip must be byte-exact on every readable container.
for capture in /app/data/sample_*.ctl /app/data/field_*.ctl; do
    [ -e "$capture" ] || continue
    python3 - "$capture" <<'PY'
import json
import subprocess
import sys
import tempfile
from pathlib import Path

capture = sys.argv[1]
raw = Path(capture).read_bytes()
decoded = subprocess.run(
    ["python3", "/app/decode.py", capture],
    capture_output=True, text=True, check=True,
).stdout
doc = json.loads(decoded)
if "error" in doc:
    sys.exit(0)  # damaged containers are not expected to round-trip
with tempfile.TemporaryDirectory() as td:
    keyfile = Path(td) / "doc.json"
    keyfile.write_text(json.dumps(doc))
    out = Path(td) / "out.ctl"
    subprocess.run(
        ["python3", "/app/encode.py", str(keyfile), str(out)],
        check=True,
    )
    if out.read_bytes() != raw:
        sys.exit(f"round trip is not byte-exact on {capture}")
PY
done

echo "[oracle] decoder matches all labelled CATLG samples and round-trips byte-exactly"
