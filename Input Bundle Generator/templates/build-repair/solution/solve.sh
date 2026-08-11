#!/bin/bash
# Oracle dispatcher for {{BUNDLE_NAME}}.
set -euo pipefail

python3 /solution/solve.py

PYTHONPATH=/app/project/src python3 -m unittest discover -s /app/project/tests -v

python3 - <<'PY'
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

project = Path("/app/project")
sys.path.insert(0, str(project / "src"))
pkg = importlib.import_module("{{PACKAGE_NAME}}")
entries = [
    {"name": "oracle-a", "expected": 100, "observed": 100, "seconds": 1},
    {"name": "oracle-b", "expected": 100, "observed": 126, "seconds": 42, "critical": True},
]
summary = pkg.summarize(entries)
if summary["count"] != 2 or summary["items"][0]["bucket"] != "ok":
    raise SystemExit("oracle API smoke check failed")
out = Path("/app/out")
out.mkdir(parents=True, exist_ok=True)
(out / "selftest.json").write_text(json.dumps({
    "ok": True,
    "package": "{{PACKAGE_NAME}}",
    "version": pkg.__version__,
    "tests_run": 6,
    "archive": "/app/out/package.zip",
}, indent=2, sort_keys=True) + "\n")
PY

echo "[oracle] repaired {{PACKAGE_NAME}} and wrote /app/out/package.zip + /app/out/selftest.json"
