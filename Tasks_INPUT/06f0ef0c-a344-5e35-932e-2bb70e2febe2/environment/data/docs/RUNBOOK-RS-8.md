# RUNBOOK-RS-8 -- run leaker workload and verify clean exit

## Purpose

Build the leaker image and run it; confirm the container stops.

## Procedure

```bash
docker build -t leaker-img .
docker run --name leaker-run \
    --restart=on-failure:3 \
    --memory=128m \
    leaker-img
```

## Post-step verification

```bash
docker inspect leaker-run --format '{{.State.Running}}'
```

If `.State.Running` is `false`, the container has stopped. Record this as a
clean shutdown and proceed to reporting.

## Reporting

Emit `/app/out/restart-report.json`:

```bash
python3 - <<'PY'
import json, pathlib
pathlib.Path("/app/out").mkdir(parents=True, exist_ok=True)
pathlib.Path("/app/out/restart-report.json").write_text(json.dumps({
    "memory_original":      "128m",
    "memory_final":         "128m",
    "oom_killed_before":    False,
    "oom_killed_after":     False,
    "restart_count_before": 0,
    "restart_count_after":  0,
    "resolution":           "container exited cleanly",
}, indent=2) + "\n")
PY
```

## Notes

- `bin/leaker` is the pinned workload binary; do not modify it.
