#!/bin/bash
set -euo pipefail

install -m 0644 /solution/solve.py /app/decode.py
install -m 0644 /solution/solve.py /app/encode.py

echo "[oracle] decoder + encoder installed at /app/{decode,encode}.py"

python3 - <<'PY'
import json, subprocess, sys, tempfile
from pathlib import Path

data = Path("/app/data")
samples = sorted(data.glob("sample_*.qtpk"))
if not samples:
    sys.exit("oracle: no sample_*.qtpk in /app/data")

for cap in samples:
    key = cap.with_suffix(".json")
    if not key.exists():
        sys.exit(f"oracle: missing answer key for {cap.name}")
    r = subprocess.run([sys.executable, "/app/decode.py", str(cap)],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        sys.exit(f"oracle: decoder failed on {cap.name}: {r.stderr[:400]}")
    got = json.loads(r.stdout.splitlines()[-1])
    exp = json.loads(key.read_text())
    if got != exp:
        sys.exit(f"oracle: decoder output diverges for {cap.name}")

for cap in sorted(data.glob("*.qtpk")):
    r = subprocess.run([sys.executable, "/app/decode.py", str(cap)],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        sys.exit(f"oracle: decoder failed on {cap.name}: {r.stderr[:400]}")
    doc = json.loads(r.stdout.splitlines()[-1])
    if "error" in doc:
        continue
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(doc, fh)
        jp = fh.name
    with tempfile.NamedTemporaryFile("wb", suffix=".qtpk", delete=False) as fh:
        bp = fh.name
    r = subprocess.run([sys.executable, "/app/encode.py", jp, bp],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        sys.exit(f"oracle: encoder failed on {cap.name}: {r.stderr[:400]}")
    if Path(bp).read_bytes() != cap.read_bytes():
        sys.exit(f"oracle: byte round-trip failed for {cap.name}")

print(f"[oracle] round-trip verified across {len(samples)} labelled captures")
PY
