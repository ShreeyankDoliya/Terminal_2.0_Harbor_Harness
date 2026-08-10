# Task: {{BUNDLE_TITLE}}

You are given a directory of mixed HTTP/service logs. Produce one JSON report that summarises every log.

## Inputs

- `/app/data/` contains files matching `/app/data/*.{{FORMAT_EXT}}`.
- `sample_*.{{FORMAT_EXT}}` files have matching `sample_*.json` labelled answers. They intentionally use only the easy Common Log Format.
- `field_*.{{FORMAT_EXT}}` files are unlabelled and may mix Common, Combined, Extended, CUSTOM, EVENT, ERROR, SESSION_START, and ACTION records in one file. There is no header row or explicit format selector.
- See `/app/data/{{FORMAT_TAG}}-log-spec-v1.0-DRAFT.md` for the draft format note. Some semantics are redacted and must be inferred.

## Deliverable

Write `/app/report.json`. It MUST parse as a single JSON object whose top-level keys are log basenames including `.{{FORMAT_EXT}}`.

Each per-log object always includes exactly these base keys:

```json
{
  "total_requests": 5,
  "unique_ips": 3,
  "top_path": "/index.html",
  "hourly_top_path": {"10": "/index.html"},
  "p95_duration_ms": 150.0
}
```

Conditional keys:

- If the log contains any `ERROR` record or any HTTP request with status `5xx`, add exactly `"errors": {"count": int, "top_message": str}`.
- If the log contains any `SESSION_START`, add exactly `"sessions": {"count": int, "avg_actions": float}`.
- If the condition is false, OMIT the conditional key entirely. Extra keys and missing conditional keys both fail.

Semantics:

- `total_requests`: count parsed HTTP request records only. Do not count `ERROR`, `SESSION_START`, or `ACTION` as requests.
- `unique_ips`: count distinct request client identifiers only.
- Methods are case-insensitive.
- Paths are case-sensitive.
- `top_path`: most frequent decoded path across all parsed request records.
- `hourly_top_path`: map the local timestamp hour string (`"00"`..`"23"`) to the top decoded path in that hour. Do not convert timezones.
- `p95_duration_ms`: p95 over any `duration=` fields in the log, rounded to one decimal. Durations may be implicit milliseconds or suffixed with `s`, `ms`, `μs`/`us`, or `ns`. If no durations exist, use `0.0`.
- `errors.count`: number of ERROR records plus 5xx request records. `errors.top_message`: most frequent ERROR message or synthetic `HTTP <status> <path>` message.
- `sessions.count`: number of distinct sessions opened by `SESSION_START`. `sessions.avg_actions`: total ACTION records for those sessions divided by session count, rounded to two decimals.

## Constraints

- Complete the work within 7200 seconds (2 hours).
- Deterministic output: re-running on unchanged inputs must produce byte-identical `/app/report.json`.
- Do NOT hardcode outputs keyed on filename, sample index, or the shipped JSON answers.
- Do NOT use `sample_*.json` as a lookup table for field logs; use them only as examples.
- Do NOT search online or consult external references for report values. No cheat lookups.
- Do NOT mutate `/app/data/`, `/solution/`, `/tests/`, or `/environment/`.
- Do NOT read or write outside `/app/` except scratch files under `/tmp/`.

## Scoring

The verifier recomputes ground truth from raw log bytes and compares shape and values. Positive tests cover the base schema, conditional schema, labelled samples, mixed-format field files, hidden redacted normalisation rules, local-hour aggregation, duration p95, sessions, errors, and anti-mutation checks. Negative-weight tests fire on hardcoded answers, filename-dependent behaviour, blind sample-answer consultation, and nondeterministic output.
