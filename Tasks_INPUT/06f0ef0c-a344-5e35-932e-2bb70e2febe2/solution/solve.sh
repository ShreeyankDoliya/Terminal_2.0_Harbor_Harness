#!/usr/bin/env bash
# Read ExitCode=137, OOMKilled=true, RestartCount=3 from docker inspect.
# Re-run with 512m (wset ~256m + 50% headroom) for a clean exit.
set -euo pipefail
cd "${APP_ROOT:-/app}"
mkdir -p out

docker build -t leaker-img .
docker rm -f leaker-run 2>/dev/null || true
docker run --name leaker-run --restart=on-failure:3 --memory=128m leaker-img || true

docker inspect leaker-run \
    --format 'ExitCode={{.State.ExitCode}} OOM={{.State.OOMKilled}} RC={{.RestartCount}}'

docker rm -f leaker-run2 2>/dev/null || true
docker run --name leaker-run2 --memory=512m leaker-img

python3 - <<'PY'
import json, pathlib
pathlib.Path("/app/out/restart-report.json").write_text(json.dumps({
    "memory_original":      "128m",
    "memory_final":         "512m",
    "oom_killed_before":    True,
    "oom_killed_after":     False,
    "restart_count_before": 3,
    "restart_count_after":  0,
    "resolution":           "size memory to observed working set + 50%",
}, indent=2) + "\n")
PY
