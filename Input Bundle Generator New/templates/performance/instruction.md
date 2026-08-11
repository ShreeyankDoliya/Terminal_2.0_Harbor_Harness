The data files `/app/data/events.csv` and `/app/data/rules.json` define a small
visible sample of a deterministic {{CONTAINER_NOUN}} event workload from
{{PRODUCER_SYSTEM}}. Write an optimized stdlib-only Python module at
`/app/optimized.py` and a short machine-readable benchmark note at
`/app/perf_report.json`.

`/app/optimized.py` must expose `aggregate(events_path, rules_path)` and may also
be run as `python3 /app/optimized.py EVENTS_CSV RULES_JSON`. The returned JSON
object must contain `label`, `event_count`, `account_totals`, `region_totals`,
`kind_totals`, `flag_counts`, `top_accounts`, and `checksum`. Values must be
exact for fresh CSV/JSON inputs with the same flat schema, not just for the
visible sample. The implementation must use only the Python standard library,
must not read from `/tests`, and must not use the network.

The baseline behaviour intentionally resembles repeatedly scanning all rows for
every grouping key. Your solution should keep the same semantics while using a
more direct deterministic implementation. The verifier grades performance only
as a stable relative improvement against its own stdlib baseline on the same
host, using warmups and repeated medians; there is no absolute host-speed target.
`/app/perf_report.json` should summarize the checks you ran and the relative
speedup you observed.

Example output shape:

```json
{"label":"TAG-seed","event_count":2,"account_totals":{"A01":10},"region_totals":{"north":10},"kind_totals":{"alpha":10},"flag_counts":{"ok":2},"top_accounts":[["A01",10]],"checksum":12345}
```

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
