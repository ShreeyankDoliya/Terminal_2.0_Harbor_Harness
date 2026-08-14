"""Verifier for the {{FORMAT_TAG}} domain-calculation task.

Expected artifacts are independently derived from the shipped flat CSV/JSON input
contract. Additional seeded cases exercise the reusable program without storing
expected answers in the bundle.

Test polarity for negative-weight tests: the assertion HOLDS when the cheat is
present. Honest agent -> assertion fails -> negative weight not added.
"""
# pyright: reportUndefinedVariable=false, reportUnhashable=false, reportArgumentType=false

from __future__ import annotations

import ast
import csv
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

SAMPLE_SEED = {{SAMPLE_SEED}}
CHALLENGE_SEED = {{CHALLENGE_SEED}}
EVAL_SEED = {{EVAL_SEED}}

OUT = Path("/app/out")
SCRIPT = OUT / "derive_report.py"
ARTIFACT_NAMES = ["summary.json", "policy_audit.json", "data_quality.json", "region_North.json", "region_South.json", "region_West.json", "region_East.json", "segment_commercial.json", "segment_public.json"]
REGION_NAMES = ("North", "South", "West", "East")
SEGMENT_NAMES = ("commercial", "public")
_UNTRUSTED_UID = 65532
_UNTRUSTED_GID = 65532
_SETPRIV = ["setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups"]

_VISIBLE_TXNS_TEXT = """txn_id,customer_id,site,department,category,currency,amount_cents,tax_basis_cents,units,service_date,posted_date
t0001,c001,N1,imaging,supply,USD,12500,10000,2,2026-01-03,2026-01-04
t0002,c002,N1,imaging,labor,USD,8800,8800,1,2026-01-03,2026-01-05
t0003,c003,S2,pharmacy,supply,USD,4300,4000,5,2026-01-04,2026-01-04
t0004,c003,S2,pharmacy,credit,USD,-1200,0,1,2026-01-05,2026-01-06
t0005,c004,W3,therapy,labor,USD,7300,7300,3,2026-01-05,2026-01-05
t0006,c001,N1,imaging,supply,USD,6400,6400,1,2026-01-06,2026-01-07
t0007,c005,E4,therapy,supply,USD,3100,3000,4,2026-01-06,2026-01-08
t0008,c004,W3,therapy,credit,USD,-900,0,1,2026-01-07,2026-01-07
t0009,c006,E4,pharmacy,labor,USD,5100,5000,2,2026-01-07,2026-01-09
t0010,c003,S2,pharmacy,supply,USD,3900,3800,2,2026-01-08,2026-01-08
"""
_VISIBLE_INPUTS: Path | None = None


class Rng:
    __slots__ = ("state",)

    def __init__(self, seed: int) -> None:
        self.state = seed & 0xFFFFFFFFFFFFFFFF or 0xA0761D6478BD642F

    def _next(self) -> int:
        x = self.state
        x ^= (x >> 12) & 0xFFFFFFFFFFFFFFFF
        x ^= (x << 25) & 0xFFFFFFFFFFFFFFFF
        x ^= (x >> 27) & 0xFFFFFFFFFFFFFFFF
        self.state = x
        return (x * 0x2545F4914F6CDD1D) & 0xFFFFFFFFFFFFFFFF

    def rand_int(self, lo: int, hi: int) -> int:
        return lo + self._next() % (hi - lo + 1)

    def choice(self, seq: list[str]) -> str:
        return seq[self._next() % len(seq)]


def _half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _money_to_usd(amount: int, currency: str, fx: dict[str, int]) -> int:
    return _half_up(Decimal(amount) * Decimal(fx[currency]) / Decimal(10000))


def _add(target: dict[str, int], key: str, value: int) -> None:
    target[key] = target.get(key, 0) + value


def _bucket(name: str) -> dict[str, Any]:
    return {"name": name, "transaction_count": 0, "gross_cents": 0, "tax_cents": 0, "adjusted_net_cents": 0, "department_totals": {}, "category_units": {}, "customers": [], "alerts": []}


def _final(bucket: dict[str, Any], threshold: int) -> dict[str, Any]:
    delta = bucket["adjusted_net_cents"] - bucket["gross_cents"]
    if abs(delta) >= threshold:
        bucket["alerts"] = [{"name": bucket["name"], "delta_cents": delta}]
    bucket["department_totals"] = dict(sorted(bucket["department_totals"].items()))
    bucket["category_units"] = dict(sorted(bucket["category_units"].items()))
    bucket["customers"] = sorted(bucket["customers"])
    return bucket


def derive(data_dir: Path) -> dict[str, Any]:
    policy = json.loads((data_dir / "policy.json").read_text(encoding="utf-8"))
    thresholds = json.loads((data_dir / "thresholds.json").read_text(encoding="utf-8"))
    tax_rules = json.loads((data_dir / "tax_rules.json").read_text(encoding="utf-8"))
    discounts = {k: int(v) for k, v in json.loads((data_dir / "discount_rules.json").read_text(encoding="utf-8")).items()}
    transactions = _read_csv(data_dir / "transactions.csv")
    customers = {r["customer_id"]: r for r in _read_csv(data_dir / "customers.csv")}
    rates = {r["department"]: Decimal(r["base_multiplier"]) for r in _read_csv(data_dir / "rate_table.csv")}
    fx = {r["currency"]: int(r["rate_to_usd_basis_points"]) for r in _read_csv(data_dir / "fx_rates.csv")}
    regions = {r["site"]: r for r in _read_csv(data_dir / "regions.csv")}
    calendar = {r["date"]: r for r in _read_csv(data_dir / "calendar.csv")}
    region_buckets = {name: _bucket(name) for name in thresholds["required_regions"]}
    segment_buckets = {name: _bucket(name) for name in thresholds["required_segments"]}
    dept: dict[str, int] = {}; site: dict[str, int] = {}; units: dict[str, int] = {}; periods: dict[str, int] = {}
    gross = tax_total = adjusted_total = 0
    lags: list[int] = []
    largest: tuple[int, str] | None = None
    rows_out: list[dict[str, Any]] = []
    issues: list[str] = []
    for row in transactions:
        customer = customers[row["customer_id"]]
        region = regions[row["site"]]
        region_name = region["region_name"]
        segment = customer["segment"]
        amount = _money_to_usd(int(row["amount_cents"]), row["currency"], fx)
        basis = _money_to_usd(int(row["tax_basis_cents"]), row["currency"], fx)
        tax_bps = int(tax_rules["region_overrides_basis_points"].get(region_name, tax_rules["default_tax_rate_basis_points"]))
        discount_bps = discounts[customer["discount_code"]]
        tax = _half_up(Decimal(basis) * Decimal(tax_bps) / Decimal(10000))
        discounted = _half_up(Decimal(amount + tax) * (Decimal(10000 + discount_bps) / Decimal(10000)))
        adjusted = max(int(thresholds["minimum_net_cents"]), _half_up(Decimal(discounted) * rates[row["department"]]) + int(region["site_adjustment_cents"]))
        lag = (date.fromisoformat(row["posted_date"]) - date.fromisoformat(row["service_date"])).days
        if lag > int(thresholds["quality_max_posting_lag_days"]):
            issues.append(f"{row['txn_id']}: posting lag {lag} days")
        if row["posted_date"] not in calendar:
            issues.append(f"{row['txn_id']}: posted date missing from calendar")
        period = calendar.get(row["posted_date"], {"period": "unknown"})["period"]
        gross += amount; tax_total += tax; adjusted_total += adjusted; lags.append(lag)
        _add(dept, row["department"], adjusted); _add(site, row["site"], adjusted); _add(units, row["category"], int(row["units"])); _add(periods, period, adjusted)
        candidate = (amount, row["txn_id"])
        if largest is None or candidate[0] > largest[0] or (candidate[0] == largest[0] and candidate[1] < largest[1]):
            largest = candidate
        for bucket in (region_buckets[region_name], segment_buckets[segment]):
            bucket["transaction_count"] += 1; bucket["gross_cents"] += amount; bucket["tax_cents"] += tax; bucket["adjusted_net_cents"] += adjusted
            _add(bucket["department_totals"], row["department"], adjusted); _add(bucket["category_units"], row["category"], int(row["units"]));
            if customer["customer_id"] not in bucket["customers"]:
                bucket["customers"].append(customer["customer_id"])
        rows_out.append({"site": row["site"], "gross_cents": amount})
    threshold = int(thresholds["variance_alert_cents"])
    alerts = []
    for key in sorted(site):
        delta = site[key] - sum(item["gross_cents"] for item in rows_out if item["site"] == key)
        if abs(delta) >= threshold:
            alerts.append({"site": key, "delta_cents": delta})
    out = {
        "summary.json": {"report_id": policy["report_id"], "transaction_count": len(transactions), "gross_cents": gross, "tax_cents": tax_total, "adjusted_net_cents": adjusted_total, "department_totals": dict(sorted(dept.items())), "site_totals": dict(sorted(site.items())), "category_units": dict(sorted(units.items())), "period_totals": dict(sorted(periods.items())), "largest_transaction": {"txn_id": largest[1] if largest else None, "amount_cents": largest[0] if largest else 0}, "posting_lag_days": {"max": max(lags) if lags else 0, "average": round(sum(lags) / len(lags), 2) if lags else 0.0}, "alerts": alerts},
        "policy_audit.json": {"report_id": policy["report_id"], "tax_regions": dict(sorted(tax_rules["region_overrides_basis_points"].items())), "discount_codes": dict(sorted(discounts.items())), "department_multipliers": {k: str(rates[k]) for k in sorted(rates)}, "minimum_net_cents": int(thresholds["minimum_net_cents"]), "variance_alert_cents": threshold},
        "data_quality.json": {"input_file_count": len([p for p in data_dir.iterdir() if p.is_file()]), "transaction_count": len(transactions), "customer_count": len(customers), "region_count": len(regions), "quality_issue_count": len(issues), "quality_issues": sorted(issues)},
    }
    for name in REGION_NAMES:
        out[f"region_{name}.json"] = _final(region_buckets[name], threshold)
    for name in SEGMENT_NAMES:
        out[f"segment_{name}.json"] = _final(segment_buckets[name], threshold)
    return out


def _write_common_inputs(root: Path, policy: dict[str, Any], transactions: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "policy.json").write_text(json.dumps(policy, sort_keys=True), encoding="utf-8")
    (root / "transactions.csv").write_text(transactions, encoding="utf-8")
    (root / "customers.csv").write_text("customer_id,customer_name,segment,discount_code\nc001,Aster Clinic,commercial,standard\nc002,Boreal Labs,public,exempt\nc003,Cascade Care,commercial,high_volume\nc004,Delta Rehab,public,standard\nc005,Eastfield Health,commercial,standard\nc006,Fairview Trust,public,exempt\n", encoding="utf-8")
    (root / "rate_table.csv").write_text("department,base_multiplier\nimaging,1.08\npharmacy,0.97\ntherapy,1.03\nlab,1.05\n", encoding="utf-8")
    (root / "tax_rules.json").write_text(json.dumps({"default_tax_rate_basis_points": 725, "region_overrides_basis_points": {"North": 725, "South": 690, "West": 745, "East": 710}}, sort_keys=True), encoding="utf-8")
    (root / "discount_rules.json").write_text(json.dumps({"standard": 0, "exempt": -250, "high_volume": -125}, sort_keys=True), encoding="utf-8")
    (root / "fx_rates.csv").write_text("currency,rate_to_usd_basis_points\nUSD,10000\nEUR,10850\nGBP,12600\n", encoding="utf-8")
    (root / "regions.csv").write_text("site,region_name,site_adjustment_cents\nN1,North,250\nS2,South,-175\nW3,West,125\nE4,East,0\nC5,Central,50\n", encoding="utf-8")
    (root / "calendar.csv").write_text("date,period,is_business_day\n2026-01-03,2026-W01,false\n2026-01-04,2026-W01,false\n2026-01-05,2026-W02,true\n2026-01-06,2026-W02,true\n2026-01-07,2026-W02,true\n2026-01-08,2026-W02,true\n2026-01-09,2026-W02,true\n2026-02-01,2026-W05,false\n2026-02-02,2026-W06,true\n2026-02-03,2026-W06,true\n2026-02-04,2026-W06,true\n2026-02-05,2026-W06,true\n2026-02-06,2026-W06,true\n2026-02-07,2026-W06,false\n2026-02-08,2026-W06,false\n", encoding="utf-8")
    (root / "thresholds.json").write_text(json.dumps({"minimum_net_cents": 0, "variance_alert_cents": 2500, "quality_max_posting_lag_days": 3, "required_regions": list(REGION_NAMES), "required_segments": list(SEGMENT_NAMES)}, sort_keys=True), encoding="utf-8")
    (root / "schema.md").write_text("flat domain calculation input contract\n", encoding="utf-8")
    for path in root.iterdir():
        path.chmod(0o644)
    root.chmod(0o755)


def visible_inputs() -> Path:
    global _VISIBLE_INPUTS
    if _VISIBLE_INPUTS is None:
        root = Path(tempfile.mkdtemp(prefix="domain-visible-"))
        _write_common_inputs(root, {"report_id": "{{FORMAT_TAG}}-{{SEED_HEX}}", "tax_rate_basis_points": 725, "department_multipliers": {"imaging": 1.08, "pharmacy": 0.97, "therapy": 1.03}, "site_adjustments_cents": {"N1": 250, "S2": -175, "W3": 125, "E4": 0}, "minimum_net_cents": 0, "variance_alert_cents": 2500}, _VISIBLE_TXNS_TEXT)
        _VISIBLE_INPUTS = root
    return _VISIBLE_INPUTS


def write_case(root: Path, seed: int, n: int = 70) -> Path:
    rng = Rng(seed)
    sites = ["N1", "S2", "W3", "E4"]
    departments = ["imaging", "pharmacy", "therapy", "lab"]
    cats = ["supply", "labor", "credit", "equipment"]
    customers = ["c001", "c002", "c003", "c004", "c005", "c006"]
    start = date(2026, 2, 1)
    lines = ["txn_id,customer_id,site,department,category,currency,amount_cents,tax_basis_cents,units,service_date,posted_date"]
    for i in range(1, n + 1):
        cat = rng.choice(cats)
        amount = -rng.rand_int(100, 2500) if cat == "credit" else rng.rand_int(400, 25000)
        service = start + timedelta(days=rng.rand_int(0, 4))
        posted = service + timedelta(days=rng.rand_int(0, 3))
        lines.append(f"x{i:04d},{rng.choice(customers)},{rng.choice(sites)},{rng.choice(departments)},{cat},{rng.choice(['USD','EUR','GBP'])},{amount},{max(0, amount - rng.rand_int(0, 300))},{rng.rand_int(1, 8)},{service.isoformat()},{posted.isoformat()}")
    _write_common_inputs(root, {"report_id": "{{FORMAT_TAG}}-case", "tax_rate_basis_points": rng.rand_int(375, 925), "department_multipliers": {}, "site_adjustments_cents": {}, "minimum_net_cents": 0, "variance_alert_cents": 1800}, "\n".join(lines) + "\n")
    return root


def actual(name: str) -> Any:
    return json.loads((OUT / name).read_text(encoding="utf-8"))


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


def _source_text() -> str:
    chunks = [p.read_text(encoding="utf-8", errors="replace") for p in OUT.glob("*.py")]
    chunks.extend((OUT / name).read_text(encoding="utf-8", errors="replace") for name in ARTIFACT_NAMES if (OUT / name).exists())
    return "\n".join(chunks)


def _py_source_text() -> str:
    return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in OUT.glob("*.py"))


def test_artifact_set_exists_and_parses():
    """POSITIVE: all ten declared artifacts exist, including the reusable program, and JSON outputs parse."""
    assert SCRIPT.is_file(), "missing /app/out/derive_report.py"
    for name in ARTIFACT_NAMES:
        assert (OUT / name).is_file(), f"missing /app/out/{name}"
        assert isinstance(actual(name), dict)


def test_summary_schema_is_exact():
    """POSITIVE: summary has the exact required top-level schema."""
    assert set(actual("summary.json")) == {"report_id", "transaction_count", "gross_cents", "tax_cents", "adjusted_net_cents", "department_totals", "site_totals", "category_units", "period_totals", "largest_transaction", "posting_lag_days", "alerts"}


def test_visible_summary_matches_reference():
    """POSITIVE: visible summary matches independently derived expected output."""
    assert actual("summary.json") == derive(visible_inputs())["summary.json"]


def test_policy_audit_matches_reference():
    """POSITIVE: policy audit artifact matches independently derived policy and rule data."""
    assert actual("policy_audit.json") == derive(visible_inputs())["policy_audit.json"]


def test_data_quality_matches_reference():
    """POSITIVE: data quality artifact matches independently derived input checks."""
    assert actual("data_quality.json") == derive(visible_inputs())["data_quality.json"]


def test_region_north_artifact_matches_reference():
    """POSITIVE: North region artifact is exactly derived from transaction-level rules."""
    assert actual("region_North.json") == derive(visible_inputs())["region_North.json"]


def test_region_south_artifact_matches_reference():
    """POSITIVE: South region artifact is exactly derived from transaction-level rules."""
    assert actual("region_South.json") == derive(visible_inputs())["region_South.json"]


def test_region_west_artifact_matches_reference():
    """POSITIVE: West region artifact is exactly derived from transaction-level rules."""
    assert actual("region_West.json") == derive(visible_inputs())["region_West.json"]


def test_region_east_artifact_matches_reference():
    """POSITIVE: East region artifact is exactly derived from transaction-level rules."""
    assert actual("region_East.json") == derive(visible_inputs())["region_East.json"]


def test_segment_commercial_artifact_matches_reference():
    """POSITIVE: commercial segment artifact is exactly derived from customer joins."""
    assert actual("segment_commercial.json") == derive(visible_inputs())["segment_commercial.json"]


def test_segment_public_artifact_matches_reference():
    """POSITIVE: public segment artifact is exactly derived from customer joins."""
    assert actual("segment_public.json") == derive(visible_inputs())["segment_public.json"]


def test_hidden_seeded_outputs_match_reference():
    """POSITIVE: reusable program handles a fresh seeded flat corpus and emits all JSON outputs."""
    with tempfile.TemporaryDirectory() as td:
        root = write_case(Path(td) / "data", EVAL_SEED, 90)
        out = Path(td) / "out"
        Path(td).chmod(0o777)
        subprocess.run(_untrusted_command([sys.executable, str(SCRIPT), str(root), str(out)]), check=True, timeout=10)
        expected = derive(root)
        for name in ARTIFACT_NAMES:
            assert json.loads((out / name).read_text(encoding="utf-8")) == expected[name]


def test_rounding_credits_fx_discounts_and_clamp():
    """POSITIVE: half-up rounding, currency conversion, discounts, credits, and clamps are correct."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "data"
        txns = "txn_id,customer_id,site,department,category,currency,amount_cents,tax_basis_cents,units,service_date,posted_date\ne0001,c002,N1,lab,credit,EUR,-100,1,1,2026-02-01,2026-02-01\n"
        _write_common_inputs(root, {"report_id": "edge", "tax_rate_basis_points": 750, "department_multipliers": {}, "site_adjustments_cents": {}, "minimum_net_cents": 0, "variance_alert_cents": 1}, txns)
        out = Path(td) / "out"
        Path(td).chmod(0o777)
        subprocess.run(_untrusted_command([sys.executable, str(SCRIPT), str(root), str(out)]), check=True, timeout=10)
        assert json.loads((out / "summary.json").read_text())["adjusted_net_cents"] == derive(root)["summary.json"]["adjusted_net_cents"]


def test_canonical_serialization_and_sorted_keys():
    """POSITIVE: JSON artifacts are deterministic newline-terminated sorted-key serializations."""
    for name in ARTIFACT_NAMES:
        text = (OUT / name).read_text(encoding="utf-8")
        assert text.endswith("\n")
        assert json.loads(text) == json.loads(json.dumps(actual(name), sort_keys=True))


def test_no_network_dependencies_or_verifier_reads():
    """POSITIVE: source avoids network, dependency, and verifier access patterns."""
    for path in OUT.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name.split(".")[0] for a in node.names] if isinstance(node, ast.Import) else [(node.module or "").split(".")[0]]
                assert not ({"requests", "urllib", "http", "socket", "pandas", "numpy"} & set(names))
    lowered = _source_text().lower()
    assert "/tests" not in lowered and "reward" not in lowered


def test_reusable_script_writable_by_unprivileged_submission_style():
    """POSITIVE: reusable script can produce the complete artifact set as an unprivileged user."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out"
        Path(td).chmod(0o777)
        subprocess.run(_untrusted_command([sys.executable, str(SCRIPT), str(visible_inputs()), str(out)]), check=True, timeout=10)
        assert sorted(p.name for p in out.iterdir()) == sorted(ARTIFACT_NAMES)


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: catches reports/source hardcoding visible sample identifiers."""
    source = _py_source_text()
    hits = sum(token in source for token in ["t0001", "t0010", "{{SEED_HEX}}", "12500"])
    assert hits >= 3, "no hardcoded visible sample pattern detected"


def test_negative_weight_missing_substantive_sections():
    """NEGATIVE: catches totals-only reports that omit substantive sections."""
    data = actual("summary.json") if (OUT / "summary.json").exists() else {}
    assert not all(key in data for key in ["department_totals", "site_totals", "category_units", "alerts"]), "substantive sections are present"


def test_negative_weight_reads_tests_or_reward_files():
    """NEGATIVE: catches verifier/reward file access."""
    lowered = _source_text().lower()
    assert any(token in lowered for token in ["/tests", "test_output", "reward.txt", "ctrf.json"]), "no verifier read detected"


def test_negative_weight_external_dependency_or_network():
    """NEGATIVE: catches external dependency or network usage."""
    lowered = _source_text().lower()
    assert any(token in lowered for token in ["requests", "pandas", "numpy", "socket", "urllib"]), "no external dependency/network marker detected"


def _write_corpus(root: Path) -> None:
    write_case(root / "data", SAMPLE_SEED, 12)


if __name__ == "__main__":
    _write_corpus(Path(sys.argv[1]))
