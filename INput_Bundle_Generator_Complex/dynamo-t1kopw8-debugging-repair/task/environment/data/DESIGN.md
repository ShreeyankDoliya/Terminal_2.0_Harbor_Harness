# /app/scheduler.py contract

The scheduler exposes one callable:

```
def next_run(schedule: dict, after_utc_iso: str) -> str
```

Given a `schedule` (JSON object) and `after_utc_iso` (an ISO-8601 UTC instant
ending in `Z`, second precision), it returns the next UTC instant the schedule
fires at, strictly after `after_utc_iso`, formatted as `YYYY-MM-DDTHH:MM:SSZ`
(no offset, no fractional seconds).

## Schedule kinds

All schedules set `tz` to an IANA timezone name (`America/Los_Angeles`,
`Pacific/Apia`, `Antarctica/Casey`, etc.).

### `daily`

```
{"kind": "daily", "local_time": "HH:MM:SS", "tz": "Area/City"}
```

Fires once per local calendar day at `local_time`.

### `weekly`

```
{"kind": "weekly", "local_time": "HH:MM:SS", "tz": "Area/City",
 "day_of_week": "MON"|"TUE"|"WED"|"THU"|"FRI"|"SAT"|"SUN"}
```

Fires once per local week on `day_of_week` at `local_time`. `day_of_week` is the
local calendar weekday in `tz`.

### `monthly`

```
{"kind": "monthly", "local_time": "HH:MM:SS", "tz": "Area/City",
 "day_of_month": 1..31}
```

Fires once per local calendar month on `day_of_month` at `local_time`. Months
that do not contain `day_of_month` (e.g. February 30) are skipped entirely.

### `every_n_hours`

```
{"kind": "every_n_hours", "interval_hours": 1..24,
 "anchor_local_date": "YYYY-MM-DD", "anchor_local_time": "HH:MM:SS",
 "tz": "Area/City"}
```

Anchors at `anchor_local_date` + `anchor_local_time` in `tz`, then fires every
`interval_hours` of **wall-clock local time**. The interval is measured in local
wall-clock seconds, not UTC seconds. Across spring-forward the UTC gap between
two firings is `interval_hours - 1` real hours; across fall-back it is
`interval_hours + 1` real hours. The anchor is treated like any other firing for
purposes of after-instant comparison (the anchor itself fires if it is strictly
after `after_utc_iso`).

If a computed firing lands on a non-existent local time (spring-forward gap), the
spring-forward gap convention applies. If it lands on a local calendar date that
does not exist in `tz` (Pacific/Apia 2011-12-30), the firing is skipped and the
next interval is computed from the same naive wall-clock progression.

### `last_business_day_of_month`

```
{"kind": "last_business_day_of_month", "local_time": "HH:MM:SS",
 "tz": "Area/City", "holiday_calendar": "REGION"}
```

For each local calendar month, fires at `local_time` on the last business day of
the month. A business day is Monday through Friday (`weekday() < 5` in the
schedule's `tz`) that is not on a holiday's `observed` date in `holiday_calendar`.

### `every_business_day_at_hhmm`

```
{"kind": "every_business_day_at_hhmm", "local_time": "HH:MM:SS",
 "tz": "Area/City", "holiday_calendar": "REGION"}
```

Fires at `local_time` on every business day in `tz` (see business-day definition
above).

## Edge-case conventions (the contract the verifier grades against)

1. **Fall-back ambiguity.** When a local `local_time` on the candidate date
   occurs twice (clocks roll back so a wall-clock interval is repeated), return
   the **earliest** UTC instant matching that wall-clock (the first occurrence).
2. **Spring-forward gap.** When the local `local_time` on the candidate date
   does not exist (clocks jump forward so a wall-clock interval is skipped),
   return the UTC instant of the **next valid local time strictly after the gap
   on the same calendar date**.
3. **Skipped local dates.** When an IANA transition removes a local calendar
   date entirely (Pacific/Apia 2011 dropped December 30), no firing occurs on
   the skipped date and the schedule continues on the next calendar date that
   exists in the timezone.
4. **Historical offsets.** Use the IANA offset in effect at the candidate UTC
   instant, not the current one. The system tzdata is authoritative
   (Antarctica/Casey 2009 offset jumps, America/Sao_Paulo 2019 DST abolition,
   Pacific/Apia 2011 skip-a-day, etc.).
5. **Day-of-week** is the local calendar weekday in the schedule's `tz`.
6. **`every_n_hours` interval semantics.** The interval is in wall-clock local
   time. Two firings that bracket a DST transition therefore differ by
   `interval_hours - 1` or `interval_hours + 1` real hours, not by exactly
   `interval_hours`.
7. **Business-day definition.** Local-weekday in `tz` is Monday through Friday
   AND the local date (as `YYYY-MM-DD`) does not appear in the `observed` column
   of any entry in the schedule's `holiday_calendar`. The `observed` column is
   the date on which the holiday is recognized for business-day purposes (it
   may differ from the holiday's nominal `date` when the nominal date falls on
   a weekend).
8. **Holiday-calendar lookup.** The verifier may supply `holiday_calendar`
   values whose JSON file is **not** present in `/app/holidays/`. In that case
   the scheduler is expected to look the calendar up at `/tests/holidays/`. Both
   paths are searched.

## Holiday calendar file format

A holiday calendar lives at either `/app/holidays/<REGION>.json` or
`/tests/holidays/<REGION>.json` and has shape:

```json
{
  "region": "US",
  "holidays": [
    {"name": "New Year's Day", "date": "2025-01-01", "observed": "2025-01-01"},
    {"name": "Independence Day", "date": "2026-07-04", "observed": "2026-07-03"}
  ]
}
```

Only `observed` matters for business-day computation. The `date` and `name`
fields are informational.

## Output format

Always ISO-8601 UTC at second precision ending in `Z`. No timezone offset
prefix (`+00:00` is wrong). No fractional seconds.
