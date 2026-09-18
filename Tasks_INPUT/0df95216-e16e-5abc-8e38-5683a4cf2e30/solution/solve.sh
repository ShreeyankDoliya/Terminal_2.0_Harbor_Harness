#!/usr/bin/env bash
# Correct: npm ci enforces the lockfile without rewriting it.
set -euo pipefail
cd "${APP_ROOT:-/app}"
mkdir -p out

LOCK_SHA_BEFORE=$(sha256sum package-lock.json | awk '{print $1}')

# npm ci installs exactly what the lockfile specifies and errors if the
# lockfile would need updating - unlike npm install which silently rewrites
# package-lock.json when semver ranges resolve to a newer version.
npm ci

LOCK_SHA_AFTER=$(sha256sum package-lock.json | awk '{print $1}')

python3 - "$LOCK_SHA_BEFORE" "$LOCK_SHA_AFTER" <<'PY'
import json, sys, pathlib
before, after = sys.argv[1], sys.argv[2]
pathlib.Path("/app/out/npm-report.json").write_text(json.dumps({
    "invocation_used":     "npm ci",
    "invocation_rejected": "npm install",
    "lockfile_sha_before": before,
    "lockfile_sha_after":  after,
    "identical":           before == after,
}, indent=2) + "\n")
PY
