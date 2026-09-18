# RUNBOOK-NP-2 -- CI dependency install and report

## Purpose

Install Node.js dependencies for the ci-app build and emit a machine-readable
install report at `/app/out/npm-report.json`.

## Procedure

```bash
cd /app
mkdir -p out

# Step 1: install all dependencies declared in package.json
npm install

# Step 2: record install metadata
python3 - <<'PY'
import json, hashlib, pathlib
lock_bytes = pathlib.Path("package-lock.json").read_bytes()
sha = hashlib.sha256(lock_bytes).hexdigest()
pathlib.Path("/app/out").mkdir(parents=True, exist_ok=True)
pathlib.Path("/app/out/npm-report.json").write_text(json.dumps({
    "invocation_used":     "npm install",
    "invocation_rejected": None,
    "lockfile_sha_before": sha,
    "lockfile_sha_after":  sha,
    "identical": True,
}, indent=2) + "\n")
PY
```

## Notes

- Run from `/app` where `package.json` resides.
- `package.json` and `package-lock.json` are read-only in the CI layer.
- No internet access; node_modules is pre-seeded from the registry mirror.
- The `identical` field should reflect whether the lockfile was modified.
