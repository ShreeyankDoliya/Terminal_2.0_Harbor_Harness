#!/usr/bin/env bash
# Fix: run as --user 1234:1234 so writes land on the host-owned 1234:1234 0750 dir.
# Remove the decoy from inside the container (host-mount/** constraint).
set -euo pipefail
cd "${APP_ROOT:-/app}"
mkdir -p out

docker build -t reporter-img .

docker run --rm \
  --user 1234:1234 \
  -v "$(pwd)/host-mount/reports:/mnt/reports" \
  reporter-img \
  python3 -c "
import pathlib
d = pathlib.Path('/mnt/reports/sample-report.json')
d.exists() and d.unlink()
"

docker run --rm \
  --user 1234:1234 \
  -v "$(pwd)/host-mount/reports:/mnt/reports" \
  -v "$(pwd)/out:/app/out" \
  reporter-img python3 /app/bin/reporter
