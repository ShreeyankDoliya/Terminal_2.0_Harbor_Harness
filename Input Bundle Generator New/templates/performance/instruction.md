The flat data directory `/app/data` defines a deterministic {{CONTAINER_NOUN}}
event workload from {{PRODUCER_SYSTEM}}. It contains 13 task-relevant input files:

- `events.csv`: the visible sample scenario.
- `rules.json`: scoring weights, offsets, penalties, top-N size, and report label.
- `workload_peak.csv`, `workload_steady.csv`, `workload_burst.csv`,
  `workload_latency.csv`: benchmark scenarios using the same CSV schema.
- `baseline_metrics.json`: deliberately slow baseline timings and operation counts.
- `thresholds.json`: data-quality and performance threshold contract.
- `cost_model.json`: simple CPU, memory, and latency cost assumptions.
- `hardware_profile.json`: the benchmark host profile to quote in reports.
- `query_plan.json`: baseline plan stages and their bottleneck hints.
- `index_config.json`: candidate grouping/index recommendations.
- `schema.md`: the human-readable input and output contract.

Write all required artifacts exactly at these paths, in addition to any scratch
files you need:

1. `/app/out/optimize.py`
2. `/app/out/scenario_visible.json`
3. `/app/out/scenario_peak.json`
4. `/app/out/scenario_steady.json`
5. `/app/out/scenario_burst.json`
6. `/app/out/scenario_latency.json`
7. `/app/out/perf_report.json`
8. `/app/out/bottleneck_analysis.json`
9. `/app/out/recommendations.json`
10. `/app/out/data_quality.json`

`/app/out/optimize.py` must expose `aggregate(events_path, rules_path)` and may
also be run as `python3 /app/out/optimize.py EVENTS_CSV RULES_JSON`. The returned
JSON object must contain `label`, `event_count`, `account_totals`,
`region_totals`, `kind_totals`, `flag_counts`, `top_accounts`, and `checksum`.
Values must be exact for fresh CSV/JSON inputs with the same flat schema, not
just for the visible sample. The implementation must use only the Python
standard library, must not read from `/tests`, and must not use the network.

The baseline behaviour intentionally resembles repeatedly scanning all rows for
every grouping key. Your solution should keep the same semantics while using a
more direct deterministic implementation. The verifier grades performance only
as a stable relative improvement against its own stdlib baseline on the same
host, using warmups and repeated medians; there is no absolute host-speed target.
`/app/out/perf_report.json` should summarize the checks you ran and the relative
speedup you observed. Each `scenario_*.json` file should contain the exact
aggregate for its matching scenario plus deterministic summary metrics. The
bottleneck, recommendations, and data-quality artifacts should be derived from
the shipped flat inputs and the schema contract, not from hardcoded prose.

Example output shape:

```json
{"label":"TAG-seed","event_count":2,"account_totals":{"A01":10},"region_totals":{"north":10},"kind_totals":{"alpha":10},"flag_counts":{"ok":2},"top_accounts":[["A01",10]],"checksum":12345}
```

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
