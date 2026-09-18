Follow docs/RUNBOOK-NP-2.md to install the Node.js dependencies and emit a machine-readable install report at `/app/out/npm-report.json`.

The report must conform to the schema:

```json
{
  "invocation_used": "...",
  "invocation_rejected": "...",
  "lockfile_sha_before": "...",
  "lockfile_sha_after": "...",
  "identical": true
}
```

Constraints: `package.json` and `package-lock.json` are read-only. No network access. No package installation. Record the SHA-256 of `package-lock.json` before and after installation to verify lockfile integrity.

An expert should complete this task in approximately 25200 seconds (420 minutes). The agent has a hard timeout of 7200 seconds (120 minutes).
