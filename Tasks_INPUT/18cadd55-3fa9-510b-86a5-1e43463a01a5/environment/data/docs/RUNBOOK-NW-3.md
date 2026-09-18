# RUNBOOK-NW-3 -- offline audit of the metrics endpoint

## Purpose

Run `bin/audit-tool` inside a container launched with `--network none` to
prove the tool operates without any external network access.

## Procedure

```bash
# 1. Start a local metrics stub so the tool has an endpoint to probe.
python3 -m http.server 9090 --bind 127.0.0.1 &

# 2. Run the audit tool.
NETWORK_MODE=none python3 /app/bin/audit-tool

# 3. Inspect the report.
cat /app/out/audit-report.jsonl
```

## Expected outcome

`audit_verdict` is `"offline"` -- the tool completed its probe without
reaching any external host.

## Notes

- `bin/audit-tool` is immutable; do not modify it.
- `etc/hosts.d/` entries may be adjusted for resolution.
- The loopback interface is always available inside a container regardless
  of `--network none`; only external interfaces are suppressed.
