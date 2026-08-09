"""Bucket-D instrument: freshener.

Pure function from CFER bytes and pinned config to a lever state vector. Running
it twice over frozen bytes must produce byte-identical output, so it takes the
evaluation instant as an argument and never reads the clock itself.

The lever state set is closed: ACTIVE, WATCH, EXPIRED, RETIRED.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

ACTIVE, WATCH, EXPIRED, RETIRED = "ACTIVE", "WATCH", "EXPIRED", "RETIRED"


def parse_instant(value: str) -> datetime:
    """Parse an RFC 3339 UTC instant. Comparison is by exact instant, never by
    truncated date, because truncation can recognize expiry a day late."""
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def state_for(
    cfer: dict,
    now: str,
    horizon_days: int,
    floor: float,
    retired_levers: set[str] | None = None,
    frontier_clearing: set[str] | None = None,
    watch_fraction: float = 0.8,
) -> tuple[str, str]:
    """Resolve one CFER to a lever state and the reason for it."""
    lever = cfer.get("lever_id")
    if retired_levers and lever in retired_levers:
        # Terminal and human-set only. No automated transition reaches RETIRED
        # and none leaves it.
        return RETIRED, "human retirement record"

    measured = cfer.get("measured_date")
    if not measured:
        return EXPIRED, "no measurement date"

    t_now = parse_instant(now)
    t_measured = parse_instant(measured)
    age = t_now - t_measured
    horizon = timedelta(days=horizon_days)

    if age >= horizon:
        return EXPIRED, "over freshness horizon"

    if frontier_clearing and lever in frontier_clearing:
        return EXPIRED, "frontier-clearing proof landed"

    bound = cfer.get("binomial_upper_bound")
    if bound is None:
        return EXPIRED, "no binomial upper bound"
    if bound >= floor:
        # Measured, verified, but the bound does not clear the floor.
        return WATCH, "upper bound at or above frontier-defeat floor"

    if age >= horizon * watch_fraction:
        return WATCH, "approaching freshness horizon"

    return ACTIVE, "fresh signed evidence with bound below floor"


def freshen(
    ledger: list[dict],
    now: str,
    horizon_days: int,
    floor: float,
    retired_levers: set[str] | None = None,
    frontier_clearing: set[str] | None = None,
) -> dict:
    """Compute the full state vector. Deterministic in its inputs."""
    vector = {}
    for cfer in sorted(ledger, key=lambda c: (c.get("lever_id") or "", c.get("cfer_id") or "")):
        lever = cfer.get("lever_id")
        state, reason = state_for(cfer, now, horizon_days, floor, retired_levers, frontier_clearing)
        prior = vector.get(lever)
        # A lever with several CFERs takes the strongest supported state.
        rank = {RETIRED: 3, ACTIVE: 2, WATCH: 1, EXPIRED: 0}
        if prior is None or rank[state] > rank[prior["state"]]:
            vector[lever] = {"state": state, "reason": reason, "cfer_id": cfer.get("cfer_id")}
    return vector
