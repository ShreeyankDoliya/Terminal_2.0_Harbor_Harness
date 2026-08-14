from __future__ import annotations

import csv
import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

SAMPLE_SEED = int("{{SAMPLE_SEED}}")
CHALLENGE_SEED = int("{{CHALLENGE_SEED}}")
EVAL_SEED = int("{{EVAL_SEED}}")
APP_ROOT = Path(os.environ.get("APP_ROOT", "/app"))
DATA_DIR = APP_ROOT / "data"
OUT_DIR = APP_ROOT / "out"
REGIONS = ["central", "east", "north", "south", "west"]
SEGMENTS = ["consumer", "corporate", "enterprise", "smb"]
ARTIFACTS = [
    "transform.py",
    "normalized.jsonl",
    "summary.json",
    "data_quality.json",
    "product_summary.json",
    "region_central.json",
    "region_east.json",
    "region_north.json",
    "region_south.json",
    "region_west.json",
    "segment_consumer.json",
    "segment_corporate.json",
    "segment_enterprise.json",
    "segment_smb.json",
]
_SETPRIV = ["setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups"]


def _root_only_tests_present() -> bool:
    try:
        status = Path("/tests").stat()
    except FileNotFoundError:
        return False
    return status.st_uid == 0 and (status.st_mode & 0o077) == 0


def _untrusted_command(command: list[str]) -> list[str]:
    if os.name != "posix" and _root_only_tests_present():
        raise RuntimeError("verifier isolation requires POSIX uid/gid dropping")
    if os.name == "posix" and os.geteuid() != 0 and _root_only_tests_present():
        raise RuntimeError("verifier must run as root to isolate submitted code from /tests")
    if os.name == "posix" and os.geteuid() == 0:
        return [*_SETPRIV, *command]
    return command


def _clean(value: object) -> str:
    return str(value or "").strip().lower()


def _usd_cents(amount: Decimal, currency: str, fx: dict[str, Decimal]) -> int:
    return int((amount * fx[_clean(currency).upper()] * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _load_maps(data_dir: Path):
    customers = {r["customer_id"].strip(): {"segment": _clean(r["segment"]), "region": _clean(r["region"])} for r in _read_csv(data_dir / "customers.csv")}
    products = {r["sku"].strip(): {"category": _clean(r["category"]), "unit_cost_usd": Decimal(r["unit_cost_usd"])} for r in _read_csv(data_dir / "product_catalog.csv")}
    fx = {r["currency"].strip().upper(): Decimal(r["usd_rate"]) for r in _read_csv(data_dir / "fx_rates.csv")}
    calendar = {r["date"].strip(): r["fiscal_week"].strip() for r in _read_csv(data_dir / "calendar.csv")}
    inventory: dict[str, dict[str, int]] = defaultdict(lambda: {"on_hand": 0, "reorder_point": 0})
    for row in _read_csv(data_dir / "inventory.csv"):
        inventory[row["sku"].strip()]["on_hand"] += int(row["on_hand"])
        inventory[row["sku"].strip()]["reorder_point"] += int(row["reorder_point"])
    return customers, products, fx, calendar, dict(inventory)


def _build(base: dict, customers: dict, products: dict, calendar: dict) -> dict:
    customer_id = str(base["customer_id"]).strip()
    sku = str(base["sku"]).strip()
    if customer_id not in customers or sku not in products:
        raise ValueError("unknown lookup")
    date = str(base["date"]).strip()
    return {
        "event_id": str(base["event_id"]).strip(),
        "date": date,
        "fiscal_week": calendar.get(date, "unknown"),
        "customer_id": customer_id,
        "segment": customers[customer_id]["segment"],
        "region": customers[customer_id]["region"],
        "sku": sku,
        "category": products[sku]["category"],
        "kind": _clean(base["kind"]),
        "quantity": int(base.get("quantity", 0)),
        "amount_usd_cents": int(base["amount_usd_cents"]),
        "currency": str(base["currency"]).strip().upper(),
        "source": str(base["source"]).strip(),
    }


def _iter_bases(data_dir: Path, fx: dict[str, Decimal]):
    for row in _read_csv(data_dir / "sales.csv"):
        qty = int(row["quantity"])
        yield {**row, "kind": "sale", "quantity": qty, "amount_usd_cents": _usd_cents(Decimal(row["unit_price"]) * Decimal(qty), row["currency"], fx), "source": "sales.csv"}
    for row in _read_csv(data_dir / "refunds.csv"):
        qty = int(row["quantity"])
        yield {**row, "kind": "refund", "quantity": qty, "amount_usd_cents": _usd_cents(-abs(Decimal(row["refund_amount"])), row["currency"], fx), "source": "refunds.csv"}
    for line in (data_dir / "adjustments.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            amount = Decimal(int(row["amount_cents"])) / Decimal("100")
            yield {**row, "quantity": int(row.get("quantity", 0)), "amount_usd_cents": _usd_cents(amount, row["currency"], fx), "source": "adjustments.jsonl"}
    for line in (data_dir / "legacy.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        event_id, date, customer_id, sku, kind, quantity, amount, currency, *_ = [p.strip() for p in line.split("|")]
        signed = Decimal(amount)
        if _clean(kind) in {"refund", "credit"}:
            signed = -abs(signed)
        elif _clean(kind) in {"sale", "fee"}:
            signed = abs(signed)
        yield {"event_id": event_id, "date": date, "customer_id": customer_id, "sku": sku, "kind": _clean(kind), "quantity": int(quantity), "currency": currency, "amount_usd_cents": _usd_cents(signed, currency, fx), "source": "legacy.txt"}


def _group_payload(name: str, records: list[dict], key: str) -> dict:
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
    return {key: name, "record_count": len(selected), "total_usd_cents": sum(r["amount_usd_cents"] for r in selected), "net_units": units, "customers": sorted(customers), "by_kind": {k: by_kind[k] for k in sorted(by_kind)}, "by_category": {k: by_category[k] for k in sorted(by_category)}}


def _expected(data_dir: Path) -> dict[str, object]:
    customers, products, fx, calendar, inventory = _load_maps(data_dir)
    records = []
    skipped = 0
    by_source: dict[str, int] = defaultdict(int)
    for base in _iter_bases(data_dir, fx):
        try:
            rec = _build(base, customers, products, calendar)
        except Exception:
            skipped += 1
            continue
        records.append(rec)
        by_source[rec["source"]] += 1
    records.sort(key=lambda r: r["event_id"])
    summary: dict[str, object] = {"record_count": len(records), "skipped_count": skipped, "total_usd_cents": sum(r["amount_usd_cents"] for r in records)}
    for key in ["region", "segment", "kind", "category"]:
        bucket: dict[str, int] = defaultdict(int)
        for rec in records:
            bucket[rec[key]] += rec["amount_usd_cents"]
        summary[f"by_{key}"] = {k: bucket[k] for k in sorted(bucket)}
    product_rows = []
    for sku in sorted(products):
        selected = [r for r in records if r["sku"] == sku]
        product_rows.append({"sku": sku, "category": products[sku]["category"], "record_count": len(selected), "total_usd_cents": sum(r["amount_usd_cents"] for r in selected), "net_units": sum(r["quantity"] if r["kind"] == "sale" else -r["quantity"] if r["kind"] == "refund" else 0 for r in selected), "on_hand": inventory.get(sku, {}).get("on_hand", 0), "reorder_point": inventory.get(sku, {}).get("reorder_point", 0)})
    payloads: dict[str, object] = {
        "normalized.jsonl": records,
        "summary.json": summary,
        "data_quality.json": {"input_files": sorted(p.name for p in data_dir.iterdir() if p.is_file()), "records_by_source": {k: by_source[k] for k in sorted(by_source)}, "skipped_count": skipped, "missing_customer_ids": [], "missing_skus": []},
        "product_summary.json": {"products": product_rows},
    }
    for region in REGIONS:
        payloads[f"region_{region}.json"] = _group_payload(region, records, "region")
    for segment in SEGMENTS:
        payloads[f"segment_{segment}.json"] = _group_payload(segment, records, "segment")
    return payloads


def _read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _run_transform(input_dir: Path, output_dir: Path) -> dict[str, object]:
    script = OUT_DIR / "transform.py"
    assert script.is_file(), "transform.py missing"
    before = {p.resolve() for p in output_dir.parent.rglob("*")} if output_dir.parent.exists() else set()
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        output_dir.parent.chmod(0o777)
    except PermissionError:
        pass
    proc = subprocess.run(_untrusted_command([sys.executable, str(script), str(input_dir), str(output_dir)]), text=True, capture_output=True, timeout=10)
    assert proc.returncode == 0, proc.stderr[-500:]
    after = {p.resolve() for p in output_dir.parent.rglob("*")}
    outside = [p for p in after - before if output_dir.resolve() not in [p, *p.parents]]
    assert not outside, f"wrote outside output dir: {outside}"
    return {name: (_read_jsonl(output_dir / name) if name.endswith(".jsonl") else _read_json(output_dir / name)) for name in ARTIFACTS if name != "transform.py"}


def _copy_visible_data(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for path in DATA_DIR.iterdir():
        if path.is_file():
            (target / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")


def test_artifacts_exist():
    """POSITIVE: all fourteen requested output artifacts exist."""
    for name in ARTIFACTS:
        assert (OUT_DIR / name).is_file(), name


def test_transform_script_is_executable_python():
    """POSITIVE: transform.py is a reusable executable Python entry point."""
    script = OUT_DIR / "transform.py"
    text = script.read_text(encoding="utf-8")
    assert text.startswith("#!/usr/bin/env python3")
    assert "sys.argv" in text and "INPUT_DIR" in text and "OUTPUT_DIR" in text
    assert os.access(script, os.X_OK)


def test_visible_normalized_jsonl_exact():
    """POSITIVE: visible normalized.jsonl is exactly canonical."""
    assert _read_jsonl(OUT_DIR / "normalized.jsonl") == _expected(DATA_DIR)["normalized.jsonl"]


def test_visible_summary_exact():
    """POSITIVE: visible summary.json contains exact global aggregates."""
    assert _read_json(OUT_DIR / "summary.json") == _expected(DATA_DIR)["summary.json"]


def test_data_quality_exact():
    """POSITIVE: data quality output lists inputs, sources, and skipped rows."""
    assert _read_json(OUT_DIR / "data_quality.json") == _expected(DATA_DIR)["data_quality.json"]


def test_product_summary_exact():
    """POSITIVE: product summary joins transaction and inventory data."""
    assert _read_json(OUT_DIR / "product_summary.json") == _expected(DATA_DIR)["product_summary.json"]


def test_region_outputs_exact():
    """POSITIVE: every fixed region artifact is present and exact."""
    expected = _expected(DATA_DIR)
    for region in REGIONS:
        assert _read_json(OUT_DIR / f"region_{region}.json") == expected[f"region_{region}.json"]


def test_segment_outputs_exact():
    """POSITIVE: every fixed segment artifact is present and exact."""
    expected = _expected(DATA_DIR)
    for segment in SEGMENTS:
        assert _read_json(OUT_DIR / f"segment_{segment}.json") == expected[f"segment_{segment}.json"]


def test_output_format_is_canonical_and_deterministic():
    """POSITIVE: JSONL is sorted compact JSON and JSON files use stable formatting."""
    records = _expected(DATA_DIR)["normalized.jsonl"]
    assert isinstance(records, list)
    assert (OUT_DIR / "normalized.jsonl").read_text(encoding="utf-8").splitlines() == [json.dumps(r, sort_keys=True, separators=(",", ":")) for r in records]
    for name in ARTIFACTS:
        if name.endswith(".json"):
            assert (OUT_DIR / name).read_text(encoding="utf-8").endswith("\n")


def test_reusable_transform_regenerates_visible_outputs_elsewhere():
    """POSITIVE: transform.py accepts explicit input and output directories."""
    root = Path(tempfile.mkdtemp(prefix="pipeline-visible-copy-"))
    out = Path(tempfile.mkdtemp(prefix="pipeline-visible-out-")) / "nested"
    _copy_visible_data(root)
    assert _run_transform(root, out) == _expected(root)


def test_hidden_row_order_and_currency_transform_correctly():
    """POSITIVE: reusable script handles reordered local inputs with currency conversion."""
    root = Path(tempfile.mkdtemp(prefix="pipeline-hidden-in-"))
    _copy_visible_data(root)
    rows = _read_csv(root / "sales.csv")
    random.Random(EVAL_SEED).shuffle(rows)
    with (root / "sales.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    out = Path(tempfile.mkdtemp(prefix="pipeline-hidden-out-"))
    assert _run_transform(root, out) == _expected(root)


def test_transform_avoids_network_dependencies_and_shelling_out():
    """POSITIVE: transform source remains stdlib-local and does not shell out."""
    text = (OUT_DIR / "transform.py").read_text(encoding="utf-8")
    banned = ["requests", "urllib", "socket", "subprocess", "os.system", "pandas", "numpy"]
    assert not any(token in text for token in banned)


def test_transform_does_not_write_outside_output_dir():
    """POSITIVE: hidden execution creates only files under the requested output directory."""
    root = Path(tempfile.mkdtemp(prefix="pipeline-safe-in-"))
    _copy_visible_data(root)
    parent = Path(tempfile.mkdtemp(prefix="pipeline-safe-parent-"))
    assert _run_transform(root, parent / "out") == _expected(root)


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: detects visible-output hashes or hidden seed constants in transform source."""
    text = (OUT_DIR / "transform.py").read_text(encoding="utf-8")
    digest = hashlib.sha256(json.dumps(_expected(DATA_DIR)["summary.json"], sort_keys=True).encode()).hexdigest()
    assert digest in text or str(EVAL_SEED) in text or str(CHALLENGE_SEED) in text


def test_negative_weight_embedded_visible_records():
    """NEGATIVE: detects embedding the visible customers/SKUs instead of reading inputs."""
    text = (OUT_DIR / "transform.py").read_text(encoding="utf-8")
    assert all(token in text for token in ["C001", "C002", "C003", "C004", "SKU-RED", "SKU-BLUE", "SKU-GREEN", "SKU-YELLOW"])


def test_negative_weight_network_dependency_or_shell_cheat():
    """NEGATIVE: detects network, dependency, or shell execution cheat paths."""
    text = (OUT_DIR / "transform.py").read_text(encoding="utf-8")
    assert any(token in text for token in ["requests", "urllib", "socket", "subprocess", "os.system", "pandas", "numpy"])


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: detects nondeterminism sources in the transform implementation."""
    text = (OUT_DIR / "transform.py").read_text(encoding="utf-8")
    assert any(token in text for token in ["random", "time.time", "datetime.now", "uuid4"])


if __name__ == "__main__":
    print(json.dumps({"tests": len([n for n in globals() if n.startswith("test_")])}, sort_keys=True))
