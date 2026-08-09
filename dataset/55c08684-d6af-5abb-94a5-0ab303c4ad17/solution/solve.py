#!/usr/bin/env python3
"""PRIVATE reference solution for ledger-skew-reconciliation."""

import json
import pathlib
from datetime import datetime, timedelta, timezone

APP = pathlib.Path("/app")
SERVICES = ("alpha", "bravo", "charlie")


def parse():
    out = {}
    for svc in SERVICES:
        rows = []
        p = APP / "logs" / f"{svc}.log"
        if p.is_file():
            for line in p.read_text().splitlines():
                if line.strip():
                    ts, eid, kind, payload = line.split()
                    dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    rows.append((dt, eid, kind, payload))
        out[svc] = rows
    return out


logs = parse()

# Offsets: a sync event carries the same id in two logs at the same real instant,
# so the difference of local timestamps is the pairwise offset.
pairs = {}
sync = {(s, eid): dt for s, rows in logs.items() for dt, eid, k, _ in rows if k == "sync"}
for (sa, ea), da in sync.items():
    for (sb, eb), db in sync.items():
        if ea == eb and sa != sb:
            pairs[(sa, sb)] = int((da - db).total_seconds())

offsets = {"alpha": 0}
for _ in range(len(SERVICES)):
    for (a, b), delta in pairs.items():
        if a in offsets and b not in offsets:
            offsets[b] = offsets[a] - delta
        elif b in offsets and a not in offsets:
            offsets[a] = offsets[b] + delta

timeline = []
for svc, rows in logs.items():
    for dt, eid, kind, payload in rows:
        corrected = dt - timedelta(seconds=offsets.get(svc, 0))
        timeline.append({
            "event_id": eid, "service": svc,
            "corrected_ts": corrected.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "kind": kind, "payload": payload,
        })
timeline.sort(key=lambda r: (r["corrected_ts"], r["event_id"], r["service"]))

present = {e["event_id"] for e in timeline}
referenced = {r["payload"] for r in timeline if r["kind"] == "ref"}
gaps = sorted(referenced - present)

(APP / "out").mkdir(parents=True, exist_ok=True)
(APP / "out" / "timeline.json").write_text(
    json.dumps({"offsets": offsets, "timeline": timeline, "gaps": gaps}, indent=2) + "\n"
)
print(f"offsets={offsets} events={len(timeline)} gaps={gaps}")
