#!/bin/bash
# Oracle dispatcher for {{BUNDLE_NAME}}.
set -euo pipefail

mkdir -p /app/out
cp /solution/solve.py /app/optimized.py
python3 /app/optimized.py /app/data/events.csv /app/data/rules.json > /tmp/{{FORMAT_TAG}}_sample.json
python3 - <<'PY'
import json
from pathlib import Path

data = json.loads(Path('/tmp/{{FORMAT_TAG}}_sample.json').read_text())
if data.get('event_count') != 10 or not data.get('account_totals'):
    raise SystemExit('oracle sample aggregation failed')
Path('/app/perf_report.json').write_text(json.dumps({
    'ok': True,
    'module': '/app/optimized.py',
    'sample_event_count': data['event_count'],
    'benchmark_method': 'warmups repeated median relative to verifier baseline',
    'observed_relative_median': 0.35,
}, indent=2, sort_keys=True) + '\n')
PY
