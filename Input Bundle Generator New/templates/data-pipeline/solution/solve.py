#!/usr/bin/env python3
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

TRANSFORM = r'''#!/usr/bin/env python3
from __future__ import annotations

import csv
import json
import os
import sys
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

REGIONS = ["central", "east", "north", "south", "west"]
SEGMENTS = ["consumer", "corporate", "enterprise", "smb"]


def clean(value: object) -> str:
    return str(value or "").strip().lower()


def cents_decimal(value: object) -> int:
    return int((Decimal(str(value).strip()) * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def usd_cents(amount: Decimal, currency: str, fx: dict[str, Decimal]) -> int:
    rate = fx[clean(currency).upper()]
    return int((amount * rate * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def load_maps(data_dir: Path):
    customers = {r["customer_id"].strip(): {"segment": clean(r["segment"]), "region": clean(r["region"])} for r in read_csv(data_dir / "customers.csv")}
    products = {r["sku"].strip(): {"category": clean(r["category"]), "unit_cost_usd": Decimal(r["unit_cost_usd"]), "active": clean(r["active"]) == "true"} for r in read_csv(data_dir / "product_catalog.csv")}
    fx = {r["currency"].strip().upper(): Decimal(r["usd_rate"]) for r in read_csv(data_dir / "fx_rates.csv")}
    calendar = {r["date"].strip(): {"fiscal_week": r["fiscal_week"].strip(), "is_holiday": clean(r["is_holiday"]) == "true"} for r in read_csv(data_dir / "calendar.csv")}
    inventory: dict[str, dict[str, int]] = defaultdict(lambda: {"on_hand": 0, "reorder_point": 0})
    for row in read_csv(data_dir / "inventory.csv"):
        sku = row["sku"].strip()
        inventory[sku]["on_hand"] += int(row["on_hand"])
        inventory[sku]["reorder_point"] += int(row["reorder_point"])
    return customers, products, fx, calendar, dict(inventory)


def build_record(base: dict, customers: dict, products: dict, calendar: dict) -> dict:
    customer_id = str(base["customer_id"]).strip()
    sku = str(base["sku"]).strip()
    if customer_id not in customers or sku not in products:
        raise ValueError("unknown customer or sku")
    date = str(base["date"]).strip()
    return {
        "event_id": str(base["event_id"]).strip(),
        "date": date,
        "fiscal_week": calendar.get(date, {}).get("fiscal_week", "unknown"),
        "customer_id": customer_id,
        "segment": customers[customer_id]["segment"],
        "region": customers[customer_id]["region"],
        "sku": sku,
        "category": products[sku]["category"],
        "kind": clean(base["kind"]),
        "quantity": int(base.get("quantity", 0)),
        "amount_usd_cents": int(base["amount_usd_cents"]),
        "currency": str(base["currency"]).strip().upper(),
        "source": str(base["source"]).strip(),
    }


def iter_transaction_bases(data_dir: Path, fx: dict[str, Decimal]):
    sales = data_dir / "sales.csv"
    if sales.exists():
        for row in read_csv(sales):
            qty = int(row["quantity"])
            amount = Decimal(row["unit_price"]) * Decimal(qty)
            yield {**row, "kind": "sale", "quantity": qty, "amount_usd_cents": usd_cents(amount, row["currency"], fx), "source": sales.name}
    refunds = data_dir / "refunds.csv"
    if refunds.exists():
        for row in read_csv(refunds):
            qty = int(row["quantity"])
            amount = -abs(Decimal(row["refund_amount"]))
            yield {**row, "kind": "refund", "quantity": qty, "amount_usd_cents": usd_cents(amount, row["currency"], fx), "source": refunds.name}
    adjustments = data_dir / "adjustments.jsonl"
    if adjustments.exists():
        for line in adjustments.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            cents = Decimal(int(row["amount_cents"])) / Decimal("100")
            yield {**row, "quantity": int(row.get("quantity", 0)), "amount_usd_cents": usd_cents(cents, row["currency"], fx), "source": adjustments.name}
    legacy = data_dir / "legacy.txt"
    if legacy.exists():
        for line in legacy.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            event_id, date, customer_id, sku, kind, quantity, amount, currency, *_ = [p.strip() for p in line.split("|")]
            signed = Decimal(amount)
            if clean(kind) in {"refund", "credit"}:
                signed = -abs(signed)
            elif clean(kind) in {"sale", "fee"}:
                signed = abs(signed)
            yield {"event_id": event_id, "date": date, "customer_id": customer_id, "sku": sku, "kind": clean(kind), "quantity": int(quantity), "currency": currency, "amount_usd_cents": usd_cents(signed, currency, fx), "source": legacy.name}


def group_payload(name: str, records: list[dict], key: str) -> dict:
    selected = [r for r in records if r[key] == name]
    by_kind: dict[str, int] = defaultdict(int)
    by_category: dict[str, int] = defaultdict(int)
    customers = set()
    units = 0
    for rec in selected:
        by_kind[rec["kind"]] += rec["amount_usd_cents"]
        by_category[rec["category"]] += rec["amount_usd_cents"]
        customers.add(rec["customer_id"])
        units += rec["quantity"] if rec["kind"] == "sale" else -rec["quantity"] if rec["kind"] == "refund" else 0
    total = sum(r["amount_usd_cents"] for r in selected)
    return {key: name, "record_count": len(selected), "total_usd_cents": total, "net_units": units, "customers": sorted(customers), "by_kind": {k: by_kind[k] for k in sorted(by_kind)}, "by_category": {k: by_category[k] for k in sorted(by_category)}}


def write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def run(input_dir: Path, output_dir: Path) -> None:
    customers, products, fx, calendar, inventory = load_maps(input_dir)
    records = []
    skipped = 0
    records_by_source: dict[str, int] = defaultdict(int)
    for base in iter_transaction_bases(input_dir, fx):
        try:
            rec = build_record(base, customers, products, calendar)
        except Exception:
            skipped += 1
            continue
        records.append(rec)
        records_by_source[rec["source"]] += 1
    records.sort(key=lambda r: r["event_id"])
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "normalized.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            fh.write(json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n")
    summary = {"record_count": len(records), "skipped_count": skipped, "total_usd_cents": sum(r["amount_usd_cents"] for r in records)}
    for key in ["region", "segment", "kind", "category"]:
        bucket: dict[str, int] = defaultdict(int)
        for rec in records:
            bucket[rec[key]] += rec["amount_usd_cents"]
        summary[f"by_{key}"] = {k: bucket[k] for k in sorted(bucket)}
    write_json(output_dir / "summary.json", summary)
    write_json(output_dir / "data_quality.json", {"input_files": sorted(p.name for p in input_dir.iterdir() if p.is_file()), "records_by_source": {k: records_by_source[k] for k in sorted(records_by_source)}, "skipped_count": skipped, "missing_customer_ids": [], "missing_skus": []})
    product_rows = []
    for sku in sorted(products):
        selected = [r for r in records if r["sku"] == sku]
        product_rows.append({"sku": sku, "category": products[sku]["category"], "record_count": len(selected), "total_usd_cents": sum(r["amount_usd_cents"] for r in selected), "net_units": sum(r["quantity"] if r["kind"] == "sale" else -r["quantity"] if r["kind"] == "refund" else 0 for r in selected), "on_hand": inventory.get(sku, {}).get("on_hand", 0), "reorder_point": inventory.get(sku, {}).get("reorder_point", 0)})
    write_json(output_dir / "product_summary.json", {"products": product_rows})
    for region in REGIONS:
        write_json(output_dir / f"region_{region}.json", group_payload(region, records, "region"))
    for segment in SEGMENTS:
        write_json(output_dir / f"segment_{segment}.json", group_payload(segment, records, "segment"))


if __name__ == "__main__":
    args = sys.argv[1:]
    in_dir = Path(args[0]) if args else Path(os.environ.get("INPUT_DIR", "/app/data"))
    out_dir = Path(args[1]) if len(args) > 1 else Path(os.environ.get("OUTPUT_DIR", "/app/out"))
    run(in_dir, out_dir)
'''


def main() -> None:
    app_root = Path(os.environ.get("APP_ROOT", "/app"))
    out = app_root / "out"
    out.mkdir(parents=True, exist_ok=True)
    script = out / "transform.py"
    script.write_text(TRANSFORM, encoding="utf-8", newline="\n")
    script.chmod(0o755)
    subprocess.run([sys.executable, str(script), str(app_root / "data"), str(app_root / "out")], check=True)


if __name__ == "__main__":
    main()
