#!/usr/bin/env python3
from __future__ import annotations

import csv
import json
import sys
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


def half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def derive(transactions_path: str | Path, policy_path: str | Path) -> dict:
    policy = json.loads(Path(policy_path).read_text(encoding="utf-8"))
    rows = list(csv.DictReader(Path(transactions_path).open(newline="", encoding="utf-8")))
    dept: dict[str, int] = {}
    site: dict[str, int] = {}
    units: dict[str, int] = {}
    gross = 0
    tax_total = 0
    adjusted_total = 0
    lags: list[int] = []
    largest: tuple[int, str] | None = None
    minimum = int(policy.get("minimum_net_cents", 0))
    for row in rows:
        amount = int(row["amount_cents"])
        basis = int(row["tax_basis_cents"])
        gross += amount
        tax = half_up(Decimal(basis) * Decimal(int(policy["tax_rate_basis_points"])) / Decimal(10000))
        tax_total += tax
        multiplied = half_up(Decimal(amount + tax) * Decimal(str(policy["department_multipliers"][row["department"]])))
        adjusted = max(minimum, multiplied + int(policy["site_adjustments_cents"].get(row["site"], 0)))
        adjusted_total += adjusted
        dept[row["department"]] = dept.get(row["department"], 0) + adjusted
        site[row["site"]] = site.get(row["site"], 0) + adjusted
        units[row["category"]] = units.get(row["category"], 0) + int(row["units"])
        service = date.fromisoformat(row["service_date"])
        posted = date.fromisoformat(row["posted_date"])
        lags.append((posted - service).days)
        candidate = (amount, row["txn_id"])
        if largest is None or candidate[0] > largest[0] or (candidate[0] == largest[0] and candidate[1] < largest[1]):
            largest = candidate
    alerts = []
    for key in sorted(site):
        site_gross = sum(int(row["amount_cents"]) for row in rows if row["site"] == key)
        delta = site[key] - site_gross
        if abs(delta) >= int(policy["variance_alert_cents"]):
            alerts.append({"site": key, "delta_cents": delta})
    return {
        "report_id": policy["report_id"],
        "transaction_count": len(rows),
        "gross_cents": gross,
        "tax_cents": tax_total,
        "adjusted_net_cents": adjusted_total,
        "department_totals": dict(sorted(dept.items())),
        "site_totals": dict(sorted(site.items())),
        "category_units": dict(sorted(units.items())),
        "largest_transaction": {"txn_id": largest[1] if largest else None, "amount_cents": largest[0] if largest else 0},
        "posting_lag_days": {"max": max(lags) if lags else 0, "average": round(sum(lags) / len(lags), 2) if lags else 0.0},
        "alerts": alerts,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print("usage: solve.py TRANSACTIONS_CSV POLICY_JSON OUT_JSON", file=sys.stderr)
        return 2
    Path(argv[3]).write_text(json.dumps(derive(argv[1], argv[2]), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
