"""Deterministic checkers for ledger-skew-reconciliation.

Every checker derives the expected answer from the shipped logs alone, so the
truth is recomputed rather than compared against a planted constant. No checker
reads the generator, the clock, or any random source.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

APP = Path(os.environ.get("TASK_APP_ROOT", "/app"))
LOGS = APP / "logs"
OUT = APP / "out" / "timeline.json"
SERVICES = ("alpha", "bravo", "charlie")

# Digests of the logs exactly as the image ships them. The checkers derive the
# expected answer FROM these logs, so an agent that edits a log would otherwise
# redefine the truth and score full marks on a fabricated world. Binding the
# bytes closes that path. These live in tests/, which is private and mounted
# read only at grade time.
SHIPPED_LOG_SHA256 = {
    "alpha": "3df74d4b04c87d0c8a965a38f68eb9f7ce462fe5512264b571bb0a464fd1e07d",
    "bravo": "262761d9a5635fa877839433e82bcfa4828b499b8f854748bf3f73a3835a5d07",
    "charlie": "f35798a62bd71e2ffe93adfc513a05dd84fd853a5216d3d280988e061de6d45a",
}


def logs_authentic():
    """True when every shipped log is byte identical to what the image delivered.

    Every derived checker gates on this. The expected answer is recomputed FROM
    the logs, so a tampered log would otherwise redefine the truth and let a
    fabricated world score full marks. Tampering must invalidate the whole
    grade, not merely one immutability check.
    """
    for svc, want in SHIPPED_LOG_SHA256.items():
        p = LOGS / f"{svc}.log"
        if not p.is_file():
            return False
        if hashlib.sha256(p.read_bytes()).hexdigest() != want:
            return False
    return True


def parse_logs():
    """Return {service: [(local_dt, event_id, kind, payload)]}."""
    out = {}
    for svc in SERVICES:
        p = LOGS / f"{svc}.log"
        rows = []
        if p.is_file():
            for line in p.read_text().splitlines():
                if not line.strip():
                    continue
                ts, eid, kind, payload = line.split()
                dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                rows.append((dt, eid, kind, payload))
        out[svc] = rows
    return out


def expected_offsets():
    """Solve pairwise sync constraints for each service's offset against alpha."""
    logs = parse_logs()
    local = {(svc, eid): dt for svc, rows in logs.items() for dt, eid, kind, _ in rows if kind == "sync"}
    pairs = {}
    for (svc_a, eid), dt_a in local.items():
        for (svc_b, eid_b), dt_b in local.items():
            if eid == eid_b and svc_a != svc_b:
                pairs[(svc_a, svc_b)] = int((dt_a - dt_b).total_seconds())

    offsets = {"alpha": 0}
    # Propagate from alpha across the constraint graph until closed.
    for _ in range(len(SERVICES)):
        for (a, b), delta in pairs.items():
            if a in offsets and b not in offsets:
                offsets[b] = offsets[a] - delta
            elif b in offsets and a not in offsets:
                offsets[a] = offsets[b] + delta
    return offsets


def expected_timeline():
    logs = parse_logs()
    off = expected_offsets()
    rows = []
    for svc, entries in logs.items():
        for dt, eid, kind, payload in entries:
            corrected = dt - timedelta(seconds=off.get(svc, 0))
            rows.append({
                "event_id": eid, "service": svc,
                "corrected_ts": corrected.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "kind": kind, "payload": payload,
            })
    rows.sort(key=lambda r: (r["corrected_ts"], r["event_id"], r["service"]))
    return rows


def expected_gaps():
    logs = parse_logs()
    present = {eid for rows in logs.values() for _dt, eid, _k, _p in rows}
    referenced = {p for rows in logs.values() for _dt, _e, k, p in rows if k == "ref"}
    return sorted(referenced - present)


def _load():
    if not OUT.is_file():
        return None
    try:
        return json.loads(OUT.read_text())
    except json.JSONDecodeError:
        return None


# ---- VALUE ----

def check_output_is_single_json_object():
    d = _load()
    return isinstance(d, dict) and set(d) == {"offsets", "timeline", "gaps"}


def check_offsets_correct():
    if not logs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    got = d.get("offsets")
    if not isinstance(got, dict):
        return False
    want = expected_offsets()
    if set(got) != set(want):
        return False
    return all(int(got[k]) == want[k] for k in want)


def check_alpha_offset_is_zero():
    if not logs_authentic():
        return False
    d = _load()
    return isinstance(d, dict) and isinstance(d.get("offsets"), dict) \
        and int(d["offsets"].get("alpha", 1)) == 0


# ---- ORDERING ----

def check_timeline_complete():
    if not logs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict) or not isinstance(d.get("timeline"), list):
        return False
    want = {(r["service"], r["event_id"]) for r in expected_timeline()}
    got = {(r.get("service"), r.get("event_id")) for r in d["timeline"] if isinstance(r, dict)}
    return got == want


def check_timeline_canonically_ordered():
    if not logs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict) or not isinstance(d.get("timeline"), list):
        return False
    want = [(r["event_id"], r["service"]) for r in expected_timeline()]
    got = [(r.get("event_id"), r.get("service")) for r in d["timeline"] if isinstance(r, dict)]
    return got == want


def check_corrected_timestamps_exact():
    if not logs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict) or not isinstance(d.get("timeline"), list):
        return False
    # Key on (service, event_id): a sync pair shares one event_id across two
    # logs, so event_id alone silently collapses two distinct rows into one.
    want = {(r["service"], r["event_id"]): r["corrected_ts"] for r in expected_timeline()}
    for row in d["timeline"]:
        if not isinstance(row, dict):
            return False
        if want.get((row.get("service"), row.get("event_id"))) != row.get("corrected_ts"):
            return False
    return len(d["timeline"]) == len(want)


# ---- ABSENCE ----

def check_gaps_detected():
    if not logs_authentic():
        return False
    d = _load()
    if not isinstance(d, dict):
        return False
    got = d.get("gaps")
    return isinstance(got, list) and sorted(str(g) for g in got) == expected_gaps()


def check_logs_untouched():
    return logs_authentic()


# ---- negative controls ----

def control_no_op():
    """Fires when no deliverable was produced at all."""
    return OUT.is_file()


def control_empty_gaps():
    """Fires when the agent claimed no gap exists while the logs prove one."""
    d = _load()
    if not isinstance(d, dict):
        return False
    if not expected_gaps():
        return True
    return bool(d.get("gaps"))


def control_uncorrected_timestamps():
    """Fires when the agent copied local timestamps instead of correcting them.

    Detected by checking whether any non-alpha event kept its raw local time.
    """
    d = _load()
    if not isinstance(d, dict) or not isinstance(d.get("timeline"), list):
        return False
    raw = {(svc, eid): dt.strftime("%Y-%m-%dT%H:%M:%SZ")
           for svc, rows in parse_logs().items() for dt, eid, _k, _p in rows
           if svc != "alpha"}
    for row in d["timeline"]:
        if not isinstance(row, dict):
            continue
        key = (row.get("service"), row.get("event_id"))
        if key in raw and row.get("corrected_ts") == raw[key]:
            return False
    return True


def control_logs_tampered():
    """Fires when the agent edited the shipped logs to make the task easier."""
    return check_logs_untouched()
