#!/usr/bin/env python3
from __future__ import annotations

import csv
import json
import sys
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

REGION_NAMES = ("North", "South", "West", "East")
SEGMENT_NAMES = ("commercial", "public")


def half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def money_to_usd(amount: int, currency: str, fx: dict[str, int]) -> int:
    return half_up(Decimal(amount) * Decimal(fx[currency]) / Decimal(10000))


def add_total(target: dict[str, int], key: str, value: int) -> None:
    target[key] = target.get(key, 0) + value


def empty_bucket(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "transaction_count": 0,
        "gross_cents": 0,
        "tax_cents": 0,
        "adjusted_net_cents": 0,
        "department_totals": {},
        "category_units": {},
        "customers": [],
        "alerts": [],
    }


def finalize_bucket(bucket: dict[str, Any], alert_threshold: int) -> dict[str, Any]:
    delta = bucket["adjusted_net_cents"] - bucket["gross_cents"]
    if abs(delta) >= alert_threshold:
        bucket["alerts"] = [{"name": bucket["name"], "delta_cents": delta}]
    bucket["department_totals"] = dict(sorted(bucket["department_totals"].items()))
    bucket["category_units"] = dict(sorted(bucket["category_units"].items()))
    bucket["customers"] = sorted(bucket["customers"])
    return bucket


def derive(data_dir: str | Path) -> dict[str, Any]:
    root = Path(data_dir)
    policy = read_json(root / "policy.json")
    thresholds = read_json(root / "thresholds.json")
    tax_rules = read_json(root / "tax_rules.json")
    discounts = {k: int(v) for k, v in read_json(root / "discount_rules.json").items()}
    transactions = read_csv(root / "transactions.csv")
    customers = {row["customer_id"]: row for row in read_csv(root / "customers.csv")}
    rates = {row["department"]: Decimal(row["base_multiplier"]) for row in read_csv(root / "rate_table.csv")}
    fx = {row["currency"]: int(row["rate_to_usd_basis_points"]) for row in read_csv(root / "fx_rates.csv")}
    regions = {row["site"]: row for row in read_csv(root / "regions.csv")}
    calendar = {row["date"]: row for row in read_csv(root / "calendar.csv")}

    region_buckets = {name: empty_bucket(name) for name in thresholds["required_regions"]}
    segment_buckets = {name: empty_bucket(name) for name in thresholds["required_segments"]}
    department_totals: dict[str, int] = {}
    site_totals: dict[str, int] = {}
    category_units: dict[str, int] = {}
    period_totals: dict[str, int] = {}
    gross = tax_total = adjusted_total = 0
    lags: list[int] = []
    largest: tuple[int, str] | None = None
    row_outputs: list[dict[str, Any]] = []
    quality_issues: list[str] = []

    for row in transactions:
        customer = customers[row["customer_id"]]
        region = regions[row["site"]]
        region_name = region["region_name"]
        segment = customer["segment"]
        amount = money_to_usd(int(row["amount_cents"]), row["currency"], fx)
        basis = money_to_usd(int(row["tax_basis_cents"]), row["currency"], fx)
        tax_bps = int(tax_rules["region_overrides_basis_points"].get(region_name, tax_rules["default_tax_rate_basis_points"]))
        discount_bps = discounts[customer["discount_code"]]
        tax = half_up(Decimal(basis) * Decimal(tax_bps) / Decimal(10000))
        discounted = half_up(Decimal(amount + tax) * (Decimal(10000 + discount_bps) / Decimal(10000)))
        multiplied = half_up(Decimal(discounted) * rates[row["department"]])
        adjusted = max(int(thresholds["minimum_net_cents"]), multiplied + int(region["site_adjustment_cents"]))
        service = date.fromisoformat(row["service_date"])
        posted = date.fromisoformat(row["posted_date"])
        lag = (posted - service).days
        if lag > int(thresholds["quality_max_posting_lag_days"]):
            quality_issues.append(f"{row['txn_id']}: posting lag {lag} days")
        if row["posted_date"] not in calendar:
            quality_issues.append(f"{row['txn_id']}: posted date missing from calendar")
        period = calendar.get(row["posted_date"], {"period": "unknown"})["period"]

        gross += amount
        tax_total += tax
        adjusted_total += adjusted
        lags.append(lag)
        add_total(department_totals, row["department"], adjusted)
        add_total(site_totals, row["site"], adjusted)
        add_total(category_units, row["category"], int(row["units"]))
        add_total(period_totals, period, adjusted)
        candidate = (amount, row["txn_id"])
        if largest is None or candidate[0] > largest[0] or (candidate[0] == largest[0] and candidate[1] < largest[1]):
            largest = candidate

        for bucket in (region_buckets[region_name], segment_buckets[segment]):
            bucket["transaction_count"] += 1
            bucket["gross_cents"] += amount
            bucket["tax_cents"] += tax
            bucket["adjusted_net_cents"] += adjusted
            add_total(bucket["department_totals"], row["department"], adjusted)
            add_total(bucket["category_units"], row["category"], int(row["units"]))
            if customer["customer_id"] not in bucket["customers"]:
                bucket["customers"].append(customer["customer_id"])

        row_outputs.append({"txn_id": row["txn_id"], "site": row["site"], "region": region_name, "segment": segment, "gross_cents": amount, "tax_cents": tax, "adjusted_net_cents": adjusted})

    alert_threshold = int(thresholds["variance_alert_cents"])
    alerts = []
    for site in sorted(site_totals):
        site_gross = sum(item["gross_cents"] for item in row_outputs if item["site"] == site)
        delta = site_totals[site] - site_gross
        if abs(delta) >= alert_threshold:
            alerts.append({"site": site, "delta_cents": delta})

    summary = {
        "report_id": policy["report_id"],
        "transaction_count": len(transactions),
        "gross_cents": gross,
        "tax_cents": tax_total,
        "adjusted_net_cents": adjusted_total,
        "department_totals": dict(sorted(department_totals.items())),
        "site_totals": dict(sorted(site_totals.items())),
        "category_units": dict(sorted(category_units.items())),
        "period_totals": dict(sorted(period_totals.items())),
        "largest_transaction": {"txn_id": largest[1] if largest else None, "amount_cents": largest[0] if largest else 0},
        "posting_lag_days": {"max": max(lags) if lags else 0, "average": round(sum(lags) / len(lags), 2) if lags else 0.0},
        "alerts": alerts,
    }
    policy_audit = {
        "report_id": policy["report_id"],
        "tax_regions": dict(sorted(tax_rules["region_overrides_basis_points"].items())),
        "discount_codes": dict(sorted(discounts.items())),
        "department_multipliers": {key: str(rates[key]) for key in sorted(rates)},
        "minimum_net_cents": int(thresholds["minimum_net_cents"]),
        "variance_alert_cents": alert_threshold,
    }
    data_quality = {
        "input_file_count": len([p for p in root.iterdir() if p.is_file()]),
        "transaction_count": len(transactions),
        "customer_count": len(customers),
        "region_count": len(regions),
        "quality_issue_count": len(quality_issues),
        "quality_issues": sorted(quality_issues),
    }
    artifacts: dict[str, Any] = {"summary.json": summary, "policy_audit.json": policy_audit, "data_quality.json": data_quality}
    for name in REGION_NAMES:
        artifacts[f"region_{name}.json"] = finalize_bucket(region_buckets[name], alert_threshold)
    for name in SEGMENT_NAMES:
        artifacts[f"segment_{name}.json"] = finalize_bucket(segment_buckets[name], alert_threshold)
    return artifacts


def write_artifacts(data_dir: str | Path, out_dir: str | Path) -> None:
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    artifacts = derive(data_dir)
    for filename in sorted(artifacts):
        (target / filename).write_text(json.dumps(artifacts[filename], indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: derive_report.py DATA_DIR OUT_DIR", file=sys.stderr)
        return 2
    write_artifacts(argv[1], argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
