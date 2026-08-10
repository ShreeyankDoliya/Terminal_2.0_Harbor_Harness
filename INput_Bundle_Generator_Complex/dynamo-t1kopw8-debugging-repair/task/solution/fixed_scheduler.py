"""Correct next_run scheduler for the Dynamo runtime-bug-repair task.

Handles six schedule kinds: daily, weekly, monthly, every_n_hours,
last_business_day_of_month, every_business_day_at_hhmm. The contract and
edge-case conventions are documented at /app/DESIGN.md.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

_DOW = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}


def _parse_after(after_utc_iso: str) -> datetime:
    if after_utc_iso.endswith("Z"):
        after_utc_iso = after_utc_iso[:-1] + "+00:00"
    return datetime.fromisoformat(after_utc_iso).astimezone(timezone.utc)


def _to_utc_iso(dt_utc: datetime) -> str:
    return dt_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(local_time: str) -> time:
    h, m, s = local_time.split(":")
    return time(int(h), int(m), int(s))


def _local_anchor_utc(d: date, t: time, tz: ZoneInfo):
    """Resolve local (d, t) in tz to its UTC instant per the conventions.

    Returns the UTC datetime, or None if the local date does not exist in tz
    (skipped-date case like Pacific/Apia 2011-12-30). Fall-back ambiguity returns
    the earliest UTC instant (fold=0). Spring-forward gap returns the UTC of the
    next valid local time strictly after the gap on the same calendar date.
    """
    naive = datetime.combine(d, t)
    candidate = naive.replace(tzinfo=tz, fold=0)
    candidate_utc = candidate.astimezone(timezone.utc)
    roundtrip = candidate_utc.astimezone(tz)
    if roundtrip.date() == d and roundtrip.time().replace(microsecond=0) == t:
        return candidate_utc
    if roundtrip.date() != d:
        return None
    for minutes in range(1, 24 * 60):
        trial_naive = naive + timedelta(minutes=minutes)
        if trial_naive.date() != d:
            return None
        trial = trial_naive.replace(tzinfo=tz, fold=0)
        trial_utc = trial.astimezone(timezone.utc)
        trial_rt = trial_utc.astimezone(tz)
        if (
            trial_rt.date() == trial_naive.date()
            and trial_rt.time().replace(microsecond=0)
            == trial_naive.time().replace(microsecond=0)
        ):
            return trial_utc
    return None


_HOLIDAY_CACHE: "dict[str, set[str]]" = {}


def _load_holidays(region: str) -> "set[str]":
    """Return the set of observed-date strings (YYYY-MM-DD) for the region.

    Looks up /app/holidays/<REGION>.json first, then /tests/holidays/<REGION>.json.
    Caches per region so distinct regions in the same process do not collide.
    """
    if region in _HOLIDAY_CACHE:
        return _HOLIDAY_CACHE[region]
    for base in (Path("/app/holidays"), Path("/tests/holidays")):
        p = base / f"{region}.json"
        if p.exists():
            data = json.loads(p.read_text())
            observed = {h["observed"] for h in data["holidays"]}
            _HOLIDAY_CACHE[region] = observed
            return observed
    raise FileNotFoundError(
        f"holiday calendar for region {region!r} not found at /app/holidays or /tests/holidays"
    )


def _is_business_day(d: date, region: str) -> bool:
    if d.weekday() >= 5:
        return False
    if d.isoformat() in _load_holidays(region):
        return False
    return True


def _last_business_day_of(year: int, month: int, region: str) -> date:
    if month == 12:
        next_first = date(year + 1, 1, 1)
    else:
        next_first = date(year, month + 1, 1)
    cur = next_first - timedelta(days=1)
    while not _is_business_day(cur, region):
        cur = cur - timedelta(days=1)
    return cur


def _next_run_daily(schedule: dict, after_utc: datetime, tz: ZoneInfo) -> str:
    t = _parse_time(schedule["local_time"])
    d = after_utc.astimezone(tz).date()
    for _ in range(366 * 3):
        candidate_utc = _local_anchor_utc(d, t, tz)
        if candidate_utc is not None and candidate_utc > after_utc:
            return _to_utc_iso(candidate_utc)
        d = d + timedelta(days=1)
    raise ValueError("no daily candidate")


def _next_run_weekly(schedule: dict, after_utc: datetime, tz: ZoneInfo) -> str:
    target_dow = _DOW[schedule["day_of_week"]]
    t = _parse_time(schedule["local_time"])
    d = after_utc.astimezone(tz).date()
    days_ahead = (target_dow - d.weekday()) % 7
    d = d + timedelta(days=days_ahead)
    for _ in range(366 * 3):
        if d.weekday() == target_dow:
            candidate_utc = _local_anchor_utc(d, t, tz)
            if candidate_utc is not None and candidate_utc > after_utc:
                return _to_utc_iso(candidate_utc)
        d = d + timedelta(days=1)
    raise ValueError("no weekly candidate")


def _next_run_monthly(schedule: dict, after_utc: datetime, tz: ZoneInfo) -> str:
    dom = schedule["day_of_month"]
    t = _parse_time(schedule["local_time"])
    d = after_utc.astimezone(tz).date()
    year, month = d.year, d.month
    for _ in range(48):
        try:
            target_d = date(year, month, dom)
        except ValueError:
            month += 1
            if month > 12:
                month = 1
                year += 1
            continue
        if target_d >= d:
            candidate_utc = _local_anchor_utc(target_d, t, tz)
            if candidate_utc is not None and candidate_utc > after_utc:
                return _to_utc_iso(candidate_utc)
        month += 1
        if month > 12:
            month = 1
            year += 1
    raise ValueError("no monthly candidate")


def _next_run_every_n_hours(schedule: dict, after_utc: datetime, tz: ZoneInfo) -> str:
    """Fire every interval_hours of WALL-CLOCK local time from the anchor.

    The interval is measured in local wall-clock seconds, not UTC seconds. Across a
    spring-forward transition the UTC gap between firings shrinks by the gap size;
    across a fall-back transition it grows. If a firing lands on a non-existent
    local time, the convention is to advance to the next valid local time strictly
    after the gap on the same calendar date (handled by _local_anchor_utc). If a
    firing lands on a local date that does not exist in the timezone, skip that
    firing and advance to the next interval.
    """
    interval = schedule["interval_hours"]
    anchor_t = _parse_time(schedule["anchor_local_time"])
    anchor_d = date.fromisoformat(schedule["anchor_local_date"])
    naive = datetime.combine(anchor_d, anchor_t)
    # 3 years of slots provides ample headroom for any after_utc within typical use.
    slots = max(1, (366 * 24 * 3) // max(1, interval) + 10)
    for _ in range(slots):
        d = naive.date()
        t = naive.time()
        candidate_utc = _local_anchor_utc(d, t, tz)
        if candidate_utc is not None and candidate_utc > after_utc:
            return _to_utc_iso(candidate_utc)
        naive = naive + timedelta(hours=interval)
    raise ValueError("no every_n_hours candidate")


def _next_run_last_business_day_of_month(
    schedule: dict, after_utc: datetime, tz: ZoneInfo
) -> str:
    t = _parse_time(schedule["local_time"])
    region = schedule["holiday_calendar"]
    d = after_utc.astimezone(tz).date()
    year, month = d.year, d.month
    for _ in range(48):
        last_bd = _last_business_day_of(year, month, region)
        if last_bd >= d:
            candidate_utc = _local_anchor_utc(last_bd, t, tz)
            if candidate_utc is not None and candidate_utc > after_utc:
                return _to_utc_iso(candidate_utc)
        month += 1
        if month > 12:
            month = 1
            year += 1
    raise ValueError("no last_business_day_of_month candidate")


def _next_run_every_business_day_at_hhmm(
    schedule: dict, after_utc: datetime, tz: ZoneInfo
) -> str:
    t = _parse_time(schedule["local_time"])
    region = schedule["holiday_calendar"]
    d = after_utc.astimezone(tz).date()
    for _ in range(366 * 3):
        if _is_business_day(d, region):
            candidate_utc = _local_anchor_utc(d, t, tz)
            if candidate_utc is not None and candidate_utc > after_utc:
                return _to_utc_iso(candidate_utc)
        d = d + timedelta(days=1)
    raise ValueError("no every_business_day_at_hhmm candidate")


def next_run(schedule: dict, after_utc_iso: str) -> str:
    """Return the next UTC instant the schedule fires at, strictly after after_utc_iso."""
    tz = ZoneInfo(schedule["tz"])
    after_utc = _parse_after(after_utc_iso)
    kind = schedule["kind"]
    if kind == "daily":
        return _next_run_daily(schedule, after_utc, tz)
    if kind == "weekly":
        return _next_run_weekly(schedule, after_utc, tz)
    if kind == "monthly":
        return _next_run_monthly(schedule, after_utc, tz)
    if kind == "every_n_hours":
        return _next_run_every_n_hours(schedule, after_utc, tz)
    if kind == "last_business_day_of_month":
        return _next_run_last_business_day_of_month(schedule, after_utc, tz)
    if kind == "every_business_day_at_hhmm":
        return _next_run_every_business_day_at_hhmm(schedule, after_utc, tz)
    raise ValueError(f"unknown kind {kind!r}")
