#!/bin/bash
set -euo pipefail

install -m 0644 /solution/solve.py /app/decode.py
install -m 0644 /solution/solve.py /app/encode.py

for capture in /app/data/sample_*.lrec; do
    expected="${capture%.lrec}.json"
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

python3 - <<'PY'
import glob
import json
import pathlib
import subprocess
import sys
import tempfile

checked = 0
for capture in sorted(glob.glob("/app/data/*.lrec")):
    document = json.loads(
        subprocess.run(
            ["python3", "/app/decode.py", capture],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    if "error" in document:
        continue
    with tempfile.TemporaryDirectory() as tmp:
        source = pathlib.Path(tmp) / "document.json"
        rebuilt = pathlib.Path(tmp) / "rebuilt.lrec"
        source.write_text(json.dumps(document))
        subprocess.run(
            ["python3", "/app/encode.py", str(source), str(rebuilt)], check=True
        )
        if rebuilt.read_bytes() != pathlib.Path(capture).read_bytes():
            sys.exit(f"round trip did not reproduce {capture}")
    checked += 1
print(f"[oracle] decoder + encoder round-trip {checked} captures byte-identical")
PY

echo "[oracle] decoder matches all labelled MOUNT samples"
