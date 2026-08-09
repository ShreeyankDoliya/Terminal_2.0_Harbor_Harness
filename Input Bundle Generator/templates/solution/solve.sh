#!/bin/bash
# Oracle dispatcher for {{BUNDLE_NAME}}.
#
# solve.py IS the reference decoder+encoder — installing it as /app/decode.py
# AND /app/encode.py IS the "solution". After install, verify that decode
# reproduces every labelled JSON key and that decode/encode round-trips every
# non-damaged capture byte-identically.
set -euo pipefail

install -m 0644 /solution/solve.py /app/decode.py
install -m 0644 /solution/solve.py /app/encode.py

# Phase 1 — decoder matches every labelled answer key.
sample_count=0
for capture in /app/data/sample_*.{{FORMAT_EXT}}; do
    expected="${capture%.{{FORMAT_EXT}}}.json"
    python3 - "$capture" "$expected" <<'PY'
import json, subprocess, sys
capture, expected = sys.argv[1], sys.argv[2]
produced = subprocess.run(
    ["python3", "/app/decode.py", capture],
    capture_output=True, text=True, check=True,
).stdout
got = json.loads(produced)
want = json.loads(open(expected).read())
if got != want:
    sys.exit(f"decoder disagrees with the answer key on {capture}")
PY
    sample_count=$((sample_count + 1))
done
echo "[oracle] Phase 1 OK — ${sample_count} labelled samples decoded"

# Phase 2 — encoder rebuilds every non-damaged capture byte-identically.
round_count=0
for capture in /app/data/sample_*.{{FORMAT_EXT}} /app/data/field_*.{{FORMAT_EXT}}; do
    python3 - "$capture" <<'PY'
import json, subprocess, sys, tempfile, os
capture = sys.argv[1]
decoded = subprocess.run(
    ["python3", "/app/decode.py", capture],
    capture_output=True, text=True, check=True,
).stdout
doc = json.loads(decoded)
# Damaged captures decode to an error dict; skip round-trip on those.
if isinstance(doc, dict) and "error" in doc:
    sys.exit(0)
with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as fh:
    json.dump(doc, fh)
    doc_path = fh.name
with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as fh:
    out_path = fh.name
try:
    subprocess.run(
        ["python3", "/app/encode.py", doc_path, out_path],
        check=True,
    )
    rebuilt = open(out_path, "rb").read()
    original = open(capture, "rb").read()
    if rebuilt != original:
        sys.exit(f"encoder round-trip diverged on {capture}: "
                 f"{len(original)} → {len(rebuilt)} bytes")
finally:
    os.unlink(doc_path)
    os.unlink(out_path)
PY
    round_count=$((round_count + 1))
done
echo "[oracle] Phase 2 OK — ${round_count} captures round-tripped byte-identically"
