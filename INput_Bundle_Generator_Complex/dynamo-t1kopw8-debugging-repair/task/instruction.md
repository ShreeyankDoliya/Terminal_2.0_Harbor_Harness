A real scheduling service at `/app/scheduler.py` is broken. It must expose one callable:

```
def next_run(schedule: dict, after_utc_iso: str) -> str
```

`schedule` is a JSON object naming a recurring time. `after_utc_iso` is an ISO-8601 UTC instant ending in `Z` (second precision). The function returns the next UTC instant the schedule fires at, strictly after `after_utc_iso`, formatted `YYYY-MM-DDTHH:MM:SSZ` (no offset, no fractional seconds).

The full contract is at `/app/DESIGN.md`: the six schedule kinds the function must accept (`daily`, `weekly`, `monthly`, `every_n_hours`, `last_business_day_of_month`, `every_business_day_at_hhmm`), the edge-case conventions the verifier grades against (fall-back ambiguity, spring-forward gap, skipped local dates, historical IANA offsets, wall-clock interval semantics, business-day and holiday-calendar lookup), the holiday calendar file format, and the output format. Read it before changing the code.

Three worked examples sit in `/app/examples/` as `ex1.json`, `ex2.json`, `ex3.json`. Each is `{"schedule": ..., "after_utc_iso": ..., "expected_utc_iso": ...}` you can use to probe the current implementation. The shipped code passes all three. Two holiday calendars (`US`, `JP`) ship in the image at `/app/holidays/`. Other regions named by `holiday_calendar` are held out and made available to the verifier under `/tests/holidays/`; the scheduler should search both directories.

You are done when:

1. `/app/scheduler.py` exists and exposes `next_run(schedule, after_utc_iso) -> str`.
2. The function returns an ISO-8601 UTC string at second precision ending in `Z`.
3. For every held-out fixture (the verifier holds forty-five privately), the returned string equals the expected string by exact comparison.
4. The three public examples in `/app/examples/` continue to pass.

No network access is required; the system tzdata is authoritative.

You have 3600 seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
