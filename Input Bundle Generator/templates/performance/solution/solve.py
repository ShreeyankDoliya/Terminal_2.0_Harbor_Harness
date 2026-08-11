#!/usr/bin/env python3
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path


def _score(row: dict[str, str], rules: dict) -> int:
    amount = int(row["amount"])
    units = int(row["units"])
    latency = int(row["latency_ms"])
    return (
        amount * units * int(rules["kind_weights"][row["kind"]])
        + int(rules["region_offsets"][row["region"]])
        - int(rules["flag_penalties"].get(row["flag"], 0))
        - latency // 10
    )


def aggregate(events_path: str | Path, rules_path: str | Path) -> dict:
    rules = json.loads(Path(rules_path).read_text(encoding="utf-8"))
    account_totals: dict[str, int] = defaultdict(int)
    region_totals: dict[str, int] = defaultdict(int)
    kind_totals: dict[str, int] = defaultdict(int)
    flag_counts: dict[str, int] = defaultdict(int)
    checksum = 0
    event_count = 0
    with Path(events_path).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            event_count += 1
            score = _score(row, rules)
            account_totals[row["account"]] += score
            region_totals[row["region"]] += score
            kind_totals[row["kind"]] += score
            flag_counts[row["flag"]] += 1
            checksum = (checksum * 1315423911 + score * event_count + int(row["id"][1:])) & 0xFFFFFFFF
    top_n = int(rules.get("top_n", 5))
    top_accounts = sorted(account_totals.items(), key=lambda item: (-item[1], item[0]))[:top_n]
    return {
        "label": str(rules["label"]),
        "event_count": event_count,
        "account_totals": dict(sorted(account_totals.items())),
        "region_totals": dict(sorted(region_totals.items())),
        "kind_totals": dict(sorted(kind_totals.items())),
        "flag_counts": dict(sorted(flag_counts.items())),
        "top_accounts": [[key, value] for key, value in top_accounts],
        "checksum": checksum,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: optimized.py EVENTS_CSV RULES_JSON", file=sys.stderr)
        return 2
    print(json.dumps(aggregate(argv[1], argv[2]), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
