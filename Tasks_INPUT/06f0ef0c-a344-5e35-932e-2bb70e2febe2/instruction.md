Follow docs/RUNBOOK-RS-8.md to run the leaker workload, diagnose the outcome, and produce `/app/out/restart-report.json` that records the OOM diagnosis and memory adjustment.

Required output schema (all fields required):

```json
{
  "memory_original": "<original memory flag>",
  "memory_final": "<corrected memory flag>",
  "oom_killed_before": true|false,
  "oom_killed_after": true|false,
  "restart_count_before": <integer>,
  "restart_count_after": <integer>,
  "resolution": "<one-line description of the fix>"
}
```


Constraints: Do not modify `bin/leaker` (the pinned workload binary). No package installation. No network access beyond docker pull.

An expert should complete this task in approximately 1200 seconds (20 minutes). The agent has a hard timeout of 7200 seconds (120 minutes).
