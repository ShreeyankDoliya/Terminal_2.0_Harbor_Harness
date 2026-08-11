#!/bin/bash
# Oracle dispatcher for {{BUNDLE_NAME}}.
set -euo pipefail

cp /solution/solve.py /app/derive_report.py
python3 /app/derive_report.py /app/data/transactions.csv /app/data/policy.json /app/report.json
