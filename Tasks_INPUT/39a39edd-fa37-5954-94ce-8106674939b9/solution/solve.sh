#!/bin/bash
# Oracle dispatcher for 39a39edd-fa37-5954-94ce-8106674939b9.
set -euo pipefail

mkdir -p /app/out
cp /solution/solve.py /app/out/derive_report.py
python3 /app/out/derive_report.py /app/data /app/out
