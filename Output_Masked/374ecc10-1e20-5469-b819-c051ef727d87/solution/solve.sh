#!/bin/bash
# Oracle dispatcher for 374ecc10-1e20-5469-b819-c051ef727d87.
set -euo pipefail

mkdir -p /app/out
cp /solution/solve.py /app/out/derive_report.py
python3 /app/out/derive_report.py /app/data /app/out
