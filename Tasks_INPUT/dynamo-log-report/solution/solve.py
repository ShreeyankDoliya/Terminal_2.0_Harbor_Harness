#!/usr/bin/env python3
"""Reference oracle for the ``dynamo/log-report`` task; writes
``/app/report.json`` from every ``*.log`` under ``/app/data/``."""

from __future__ import annotations

import json
import re
from collections import Counter, OrderedDict
from pathlib import Path

DATA_ROOT = Path("/app/data")
REPORT_PATH = Path("/app/report.json")
METHOD_RE = re.compile(r'"(?:GET|POST|PUT|DELETE|HEAD|PATCH) (\S+) ')


def summarize(log_text: str) -> dict[str, object]:
    total = 0
    ips: set[str] = set()
    counts: Counter[str] = Counter()
    first_seen: dict[str, int] = {}
    for line in log_text.splitlines():
        line = line.strip()
        if not line:
            continue
        total += 1
        # unique_ips per spec = distinct first-whitespace tokens (NOT IP-shape validated)
        ips.add(line.split()[0])
        match = METHOD_RE.search(line)
        if match:
            path = match.group(1)
            if path not in first_seen:
                first_seen[path] = total
            counts[path] += 1
    top_path: str | None
    if counts:
        max_count = max(counts.values())
        # tie-break by first-seen order (smallest first_seen index wins)
        top_path = min(
            (p for p, c in counts.items() if c == max_count),
            key=lambda p: first_seen[p],
        )
    else:
        top_path = None
    return {
        "total_requests": total,
        "unique_ips": len(ips),
        "top_path": top_path,
    }


def build_report(data_root: Path) -> dict[str, dict[str, object]]:
    report: "OrderedDict[str, dict[str, object]]" = OrderedDict()
    for log_path in sorted(data_root.glob("*.log")):
        report[log_path.name] = summarize(log_path.read_text())
    return report


def main() -> None:
    report = build_report(DATA_ROOT)
    REPORT_PATH.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"[oracle] wrote {REPORT_PATH} with {len(report)} log entries")


if __name__ == "__main__":
    main()
