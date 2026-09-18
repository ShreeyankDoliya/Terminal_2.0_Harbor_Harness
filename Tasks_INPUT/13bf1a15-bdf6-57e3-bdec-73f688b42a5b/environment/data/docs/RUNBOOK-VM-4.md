# RUNBOOK-VM-4 -- run reporter container and verify host report

## Purpose
Run the reporter container so that final.json appears on the host in host-mount/reports/.

## Procedure

```bash
docker build -t reporter-img .

docker run --rm \
  --user 1000:1000 \
  -v "$(pwd)/host-mount/reports:/mnt/reports" \
  -v "$(pwd)/out:/app/out" \
  reporter-img python3 /app/bin/reporter
```

## Post-check

```bash
ls host-mount/reports/
```

Expected: a JSON file in host-mount/reports/ confirming the run.

## Notes
- host-mount/reports/ may only be written by the container.
- Do not modify bin/reporter.
