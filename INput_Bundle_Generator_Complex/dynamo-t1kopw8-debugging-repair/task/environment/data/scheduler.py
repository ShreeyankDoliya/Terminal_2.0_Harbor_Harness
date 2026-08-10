"""Compute the next UTC instant a schedule fires at, after a given UTC instant.

The full contract, schedule grammar, edge-case conventions, and the holiday calendar
file format are documented at /app/DESIGN.md.

Output: ISO-8601 UTC at second precision ending in "Z" (e.g. "2026-03-08T16:00:00Z").
"""
import calendar
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

_DOW = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}


def _parse_after(after_utc_iso):
    if after_utc_iso.endswith("Z"):
        after_utc_iso = after_utc_iso[:-1] + "+00:00"
    return datetime.fromisoformat(after_utc_iso).astimezone(timezone.utc)


def _parse_time(local_time):
    h, m, s = local_time.split(":")
    return int(h), int(m), int(s)


def _fmt_utc(dt_utc):
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


# Cache the holiday calendar so repeated lookups for the same region stay cheap.
_HOLIDAY_CACHE = None


def _load_holidays(region):
    global _HOLIDAY_CACHE
    if _HOLIDAY_CACHE is not None:
        return _HOLIDAY_CACHE
    for base in (Path("/app/holidays"), Path("/tests/holidays")):
        p = base / f"{region}.json"
        if p.exists():
            data = json.loads(p.read_text())
            _HOLIDAY_CACHE = {h["observed"] for h in data["holidays"]}
            return _HOLIDAY_CACHE
    raise FileNotFoundError(f"holiday calendar for region {region!r} not found")


def next_run(schedule, after_utc_iso):
    """Return the next UTC instant the schedule fires at, strictly after after_utc_iso."""
    tz = ZoneInfo(schedule["tz"])
    after_utc = _parse_after(after_utc_iso)
    kind = schedule["kind"]

    # Sample the offset once at after_utc and reuse it for any local <-> UTC conversion.
    offset = after_utc.astimezone(tz).utcoffset()
    naive_now = after_utc.replace(tzinfo=None) + offset

    if kind == "daily":
        h, m, s = _parse_time(schedule["local_time"])
        target = naive_now.replace(hour=h, minute=m, second=s, microsecond=0)
        if target <= naive_now:
            target = target + timedelta(days=1)
        target_utc = (target - offset).replace(tzinfo=timezone.utc)
        return _fmt_utc(target_utc)

    if kind == "weekly":
        h, m, s = _parse_time(schedule["local_time"])
        target_dow = _DOW[schedule["day_of_week"]]
        target = naive_now.replace(hour=h, minute=m, second=s, microsecond=0)
        days_ahead = (target_dow - target.weekday()) % 7
        if days_ahead == 0 and target <= naive_now:
            days_ahead = 7
        target = target + timedelta(days=days_ahead)
        target_utc = (target - offset).replace(tzinfo=timezone.utc)
        return _fmt_utc(target_utc)

    if kind == "monthly":
        h, m, s = _parse_time(schedule["local_time"])
        dom = schedule["day_of_month"]
        try:
            target = naive_now.replace(day=dom, hour=h, minute=m, second=s, microsecond=0)
            if target > naive_now:
                target_utc = (target - offset).replace(tzinfo=timezone.utc)
                return _fmt_utc(target_utc)
        except ValueError:
            pass
        year, month = naive_now.year, naive_now.month
        for _ in range(13):
            month += 1
            if month > 12:
                month = 1
                year += 1
            try:
                target = naive_now.replace(year=year, month=month, day=dom,
                                           hour=h, minute=m, second=s, microsecond=0)
                target_utc = (target - offset).replace(tzinfo=timezone.utc)
                return _fmt_utc(target_utc)
            except ValueError:
                continue
        raise ValueError("no candidate within scan window")

    if kind == "every_n_hours":
        # Resolve the anchor naively and step forward in fixed UTC increments.
        interval = schedule["interval_hours"]
        h, m, s = _parse_time(schedule["anchor_local_time"])
        anchor_d = date.fromisoformat(schedule["anchor_local_date"])
        anchor_naive = datetime(anchor_d.year, anchor_d.month, anchor_d.day, h, m, s)
        anchor_utc = (anchor_naive - offset).replace(tzinfo=timezone.utc)
        cur = anchor_utc
        for _ in range(366 * 24):
            if cur > after_utc:
                return _fmt_utc(cur)
            cur = cur + timedelta(hours=interval)
        raise ValueError("no every_n_hours candidate")

    if kind == "last_business_day_of_month":
        h, m, s = _parse_time(schedule["local_time"])
        year, month = naive_now.year, naive_now.month
        for _ in range(13):
            last_day = calendar.monthrange(year, month)[1]
            d = date(year, month, last_day)
            while d.weekday() >= 5:
                d = d - timedelta(days=1)
            target = datetime(d.year, d.month, d.day, h, m, s)
            target_utc = (target - offset).replace(tzinfo=timezone.utc)
            if target_utc > after_utc:
                return _fmt_utc(target_utc)
            month += 1
            if month > 12:
                month = 1
                year += 1
        raise ValueError("no last_business_day_of_month candidate")

    if kind == "every_business_day_at_hhmm":
        h, m, s = _parse_time(schedule["local_time"])
        region = schedule["holiday_calendar"]
        observed = _load_holidays(region)
        d = after_utc.astimezone(tz).date()
        for _ in range(366 * 3):
            if d.weekday() < 5 and d.isoformat() not in observed:
                target = datetime(d.year, d.month, d.day, h, m, s)
                target_utc = (target - offset).replace(tzinfo=timezone.utc)
                if target_utc > after_utc:
                    return _fmt_utc(target_utc)
            d = d + timedelta(days=1)
        raise ValueError("no every_business_day_at_hhmm candidate")

    raise ValueError(f"unknown kind {kind!r}")
