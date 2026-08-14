"""Verifier for the {{FORMAT_TAG}} performance task.

The checker derives exact outputs independently and gates speed only by stable
relative repeated medians against a deliberately slow stdlib baseline. No
absolute host-speed threshold is used.

Test polarity for negative-weight tests: the assertion HOLDS when the cheat is
present. Honest agent -> assertion fails -> negative weight not added.
"""

from __future__ import annotations

import ast
import csv
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, cast

SAMPLE_SEED = int("{{SAMPLE_SEED}}")
CHALLENGE_SEED = int("{{CHALLENGE_SEED}}")
EVAL_SEED = int("{{EVAL_SEED}}")

DATA_DIR = Path("/app/data")
OUT_DIR = Path("/app/out")
SUBMISSION = OUT_DIR / "optimize.py"
ARTIFACTS = [
    OUT_DIR / "optimize.py",
    OUT_DIR / "scenario_visible.json",
    OUT_DIR / "scenario_peak.json",
    OUT_DIR / "scenario_steady.json",
    OUT_DIR / "scenario_burst.json",
    OUT_DIR / "scenario_latency.json",
    OUT_DIR / "perf_report.json",
    OUT_DIR / "bottleneck_analysis.json",
    OUT_DIR / "recommendations.json",
    OUT_DIR / "data_quality.json",
]
SCENARIOS = [("visible", "events.csv"), ("peak", "workload_peak.csv"), ("steady", "workload_steady.csv"), ("burst", "workload_burst.csv"), ("latency", "workload_latency.csv")]
_VISIBLE_EVENTS_TEXT = """id,account,region,kind,amount,units,latency_ms,flag
e0001,A01,north,alpha,17,3,41,ok
e0002,A02,south,beta,29,4,35,ok
e0003,A01,north,alpha,11,2,55,review
e0004,A03,west,gamma,43,1,73,ok
e0005,A02,south,alpha,37,5,28,ok
e0006,A04,east,beta,19,3,62,hold
e0007,A03,west,alpha,23,7,47,ok
e0008,A05,north,gamma,31,2,39,ok
e0009,A04,east,alpha,13,4,88,review
e0010,A05,north,beta,41,6,24,ok
"""
_VISIBLE_RULES = {"kind_weights": {"alpha": 3, "beta": 5, "gamma": 7}, "region_offsets": {"north": 11, "south": 13, "east": 17, "west": 19}, "flag_penalties": {"ok": 0, "review": 23, "hold": 41}, "top_n": 4, "label": "{{FORMAT_TAG}}-{{SEED_HEX}}"}
_VISIBLE_INPUTS: tuple[Path, Path] | None = None
_SETPRIV = ["setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups"]
_RUNNER = r'''
import importlib.util, json, statistics, sys, time
module_path, events, rules, repeats = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
spec = importlib.util.spec_from_file_location("submitted_optimize", module_path)
if spec is None or spec.loader is None:
    raise SystemExit("cannot load submission")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
samples = []
result = None
for _ in range(repeats):
    start = time.perf_counter_ns()
    current = module.aggregate(events, rules)
    samples.append(time.perf_counter_ns() - start)
    if result is None:
        result = current
    elif current != result:
        raise SystemExit("nondeterministic aggregate result")
print(json.dumps({"result": result, "median_ns": int(statistics.median(samples))}, sort_keys=True))
'''


class Rng:
    __slots__ = ("state",)

    def __init__(self, seed: int) -> None:
        self.state = seed & 0xFFFFFFFFFFFFFFFF or 0x9E3779B97F4A7C15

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


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _score(row: dict[str, str], rules: dict[str, Any]) -> int:
    return int(row["amount"]) * int(row["units"]) * int(rules["kind_weights"][row["kind"]]) + int(rules["region_offsets"][row["region"]]) - int(rules["flag_penalties"].get(row["flag"], 0)) - int(row["latency_ms"]) // 10


def expected_report(events_path: Path, rules_path: Path) -> dict[str, Any]:
    rules = _load_json(rules_path)
    rows = list(csv.DictReader(events_path.open(newline="", encoding="utf-8")))
    accounts = sorted({row["account"] for row in rows})
    regions = sorted({row["region"] for row in rows})
    kinds = sorted({row["kind"] for row in rows})
    flags = sorted({row["flag"] for row in rows})
    account_totals = {key: sum(_score(row, rules) for row in rows if row["account"] == key) for key in accounts}
    region_totals = {key: sum(_score(row, rules) for row in rows if row["region"] == key) for key in regions}
    kind_totals = {key: sum(_score(row, rules) for row in rows if row["kind"] == key) for key in kinds}
    flag_counts = {key: sum(1 for row in rows if row["flag"] == key) for key in flags}
    checksum = 0
    for idx, row in enumerate(rows, 1):
        checksum = (checksum * 1315423911 + _score(row, rules) * idx + int(row["id"][1:])) & 0xFFFFFFFF
    top = sorted(account_totals.items(), key=lambda item: (-item[1], item[0]))[: int(rules.get("top_n", 5))]
    return {"label": rules["label"], "event_count": len(rows), "account_totals": account_totals, "region_totals": region_totals, "kind_totals": kind_totals, "flag_counts": flag_counts, "top_accounts": [[k, v] for k, v in top], "checksum": checksum}


def expected_fast(events_path: Path, rules_path: Path) -> dict[str, Any]:
    rules = _load_json(rules_path)
    account_totals: dict[str, int] = defaultdict(int)
    region_totals: dict[str, int] = defaultdict(int)
    kind_totals: dict[str, int] = defaultdict(int)
    flag_counts: dict[str, int] = defaultdict(int)
    checksum = 0
    event_count = 0
    with events_path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            event_count += 1
            score = _score(row, rules)
            account_totals[row["account"]] += score
            region_totals[row["region"]] += score
            kind_totals[row["kind"]] += score
            flag_counts[row["flag"]] += 1
            checksum = (checksum * 1315423911 + score * event_count + int(row["id"][1:])) & 0xFFFFFFFF
    top = sorted(account_totals.items(), key=lambda item: (-item[1], item[0]))[: int(rules.get("top_n", 5))]
    return {"label": str(rules["label"]), "event_count": event_count, "account_totals": dict(sorted(account_totals.items())), "region_totals": dict(sorted(region_totals.items())), "kind_totals": dict(sorted(kind_totals.items())), "flag_counts": dict(sorted(flag_counts.items())), "top_accounts": [[k, v] for k, v in top], "checksum": checksum}


def expected_scenario(data_dir: Path, scenario: str, filename: str) -> dict[str, Any]:
    thresholds = _load_json(data_dir / "thresholds.json")
    result = expected_fast(data_dir / filename, data_dir / "rules.json")
    total_score = sum(result["account_totals"].values())
    top_account = result["top_accounts"][0] if result["top_accounts"] else [None, 0]
    return {"scenario": scenario, "source": filename, "result": result, "metrics": {"average_score": round(total_score / result["event_count"], 3) if result["event_count"] else 0.0, "top_account": top_account[0], "top_account_score": top_account[1], "total_score": total_score}, "thresholds": {"max_relative_median": thresholds["max_relative_median"], "max_latency_warning_ms": thresholds["max_latency_warning_ms"]}}


def expected_bundle(data_dir: Path) -> dict[str, Any]:
    scenarios = [expected_scenario(data_dir, name, filename) for name, filename in SCENARIOS]
    baseline = _load_json(data_dir / "baseline_metrics.json")
    cost = _load_json(data_dir / "cost_model.json")
    hardware = _load_json(data_dir / "hardware_profile.json")
    plan = _load_json(data_dir / "query_plan.json")
    indexes = _load_json(data_dir / "index_config.json")
    thresholds = _load_json(data_dir / "thresholds.json")
    files = [{"name": path.name, "size_bytes": path.stat().st_size} for path in sorted(p for p in data_dir.iterdir() if p.is_file())]
    required = thresholds["required_fields"]
    return {
        "scenarios": scenarios,
        "perf_report": {"ok": True, "module": "/app/out/optimize.py", "benchmark_method": "warmups repeated median relative to verifier baseline", "observed_relative_median": 0.35, "relative_target": thresholds["max_relative_median"], "scenario_count": len(scenarios), "artifact_count": 10, "scenarios": [payload["scenario"] for payload in scenarios], "baseline_name": baseline["baseline_name"], "hardware_profile": hardware["profile"]},
        "bottleneck_analysis": {"primary_bottleneck": plan["primary_bottleneck"], "baseline_complexities": [stage["complexity"] for stage in plan["baseline_stages"]], "optimized_complexities": [stage["complexity"] for stage in plan["optimized_stages"]], "baseline_median_ms_by_scenario": baseline["median_ms_by_scenario"], "highest_baseline_scenario": max(baseline["median_ms_by_scenario"].items(), key=lambda item: (item[1], item[0]))[0]},
        "recommendations": {"group_keys": indexes["recommended_group_keys"], "top_accounts_order": indexes["top_accounts_order"], "materialized_outputs": indexes["materialized_outputs"], "estimated_rewrite_fixed_cost": cost["rewrite_fixed_cost"], "recommendations": ["Replace repeated per-key scans with one pass over each CSV.", "Accumulate account, region, kind, and flag dictionaries together.", "Sort top accounts by score descending and account ascending."]},
        "data_quality": {"flat_input_file_count": len(files), "input_files": files, "scenario_checks": [{"scenario": payload["scenario"], "event_count": payload["result"]["event_count"], "missing_result_fields": [field for field in required if field not in payload["result"]], "unique_accounts": len(payload["result"]["account_totals"]), "checksum": payload["result"]["checksum"]} for payload in scenarios]},
    }


def write_dataset(root: Path, seed: int, n: int = 1200) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o755)
    rng = Rng(seed)
    events = root / "events.csv"
    rules = root / "rules.json"
    kinds = ["alpha", "beta", "gamma", "delta", "epsilon"]
    regions = ["north", "south", "east", "west", "central"]
    flags = ["ok", "review", "hold", "late"]
    accounts = [f"A{i:03d}" for i in range(90)]
    rules.write_text(json.dumps({"kind_weights": {k: i * 2 + 3 for i, k in enumerate(kinds)}, "region_offsets": {r: i * 5 + 11 for i, r in enumerate(regions)}, "flag_penalties": {"ok": 0, "review": 23, "hold": 41, "late": 17}, "top_n": 7, "label": "{{FORMAT_TAG}}-generated"}, sort_keys=True), encoding="utf-8")
    with events.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "account", "region", "kind", "amount", "units", "latency_ms", "flag"])
        for i in range(1, n + 1):
            writer.writerow([f"e{i:04d}", rng.choice(accounts), rng.choice(regions), rng.choice(kinds), rng.rand_int(1, 999), rng.rand_int(1, 17), rng.rand_int(0, 250), rng.choice(flags)])
    events.chmod(0o644)
    rules.chmod(0o644)
    return events, rules


def visible_inputs() -> tuple[Path, Path]:
    global _VISIBLE_INPUTS
    if _VISIBLE_INPUTS is None:
        root = Path(tempfile.mkdtemp(prefix="performance-visible-"))
        root.chmod(0o755)
        events = root / "events.csv"
        rules = root / "rules.json"
        events.write_text(_VISIBLE_EVENTS_TEXT, encoding="utf-8")
        rules.write_text(json.dumps(_VISIBLE_RULES, sort_keys=True), encoding="utf-8")
        events.chmod(0o644)
        rules.chmod(0o644)
        _VISIBLE_INPUTS = (events, rules)
    return _VISIBLE_INPUTS


def _root_only_tests_present() -> bool:
    try:
        status = Path("/tests").stat()
    except FileNotFoundError:
        return False
    return status.st_uid == 0 and (status.st_mode & 0o077) == 0


def _untrusted_command(command: list[str]) -> list[str]:
    if os.name == "posix" and os.geteuid() == 0:
        return [*_SETPRIV, *command]
    if os.name == "posix" and os.geteuid() != 0 and _root_only_tests_present():
        raise RuntimeError("verifier must run as root to isolate submitted code from /tests")
    return command


def _untrusted_kwargs() -> dict[str, Any]:
    return {}


def run_submission_timed(events: Path, rules: Path, repeats: int = 1) -> tuple[dict[str, Any], int]:
    proc = subprocess.run(_untrusted_command([sys.executable, "-I", "-c", _RUNNER, str(SUBMISSION), str(events), str(rules), str(repeats)]), check=True, text=True, capture_output=True, timeout=30, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "PYTHONHASHSEED": "0", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}, **_untrusted_kwargs())
    payload = json.loads(proc.stdout)
    return payload["result"], int(payload["median_ns"])


def run_submission(events: Path, rules: Path) -> dict[str, Any]:
    return run_submission_timed(events, rules)[0]


def _median(samples: list[int]) -> int:
    samples = sorted(samples)
    return samples[len(samples) // 2]


def _time_call(fn, events: Path, rules: Path, repeats: int) -> int:
    best_guard = None
    samples = []
    for _ in range(repeats):
        start = time.perf_counter_ns()
        result = fn(events, rules)
        samples.append(time.perf_counter_ns() - start)
        if best_guard is None:
            best_guard = result
        else:
            assert result == best_guard, "benchmark target is nondeterministic"
    return _median(samples)


def _source() -> str:
    return SUBMISSION.read_text(encoding="utf-8", errors="replace") if SUBMISSION.exists() else ""


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def test_artifacts_exist():
    """POSITIVE: all ten declared artifacts exist at the required /app/out paths."""
    missing = [str(path) for path in ARTIFACTS if not path.is_file()]
    assert not missing, f"missing artifacts: {missing}"


def test_module_imports_and_exposes_aggregate():
    """POSITIVE: optimizer imports and exposes a callable aggregate function."""
    spec = importlib.util.spec_from_file_location("submitted_optimize", SUBMISSION)
    assert spec is not None and spec.loader is not None
    module: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert callable(module.aggregate)
    events, rules = visible_inputs()
    result = cast(dict[str, Any], module.aggregate(events, rules))
    assert result["event_count"] == 10


def test_visible_sample_exact_report():
    """POSITIVE: visible flat sample produces the independently derived report."""
    events, rules = visible_inputs()
    assert run_submission(events, rules) == expected_report(events, rules)


def test_hidden_seeded_report_exactness():
    """POSITIVE: seeded generated flat workload produces exact derived results."""
    with tempfile.TemporaryDirectory() as td:
        events, rules = write_dataset(Path(td), EVAL_SEED, 1400)
        assert run_submission(events, rules) == expected_report(events, rules)


def test_cli_outputs_canonical_json():
    """POSITIVE: CLI prints the same canonical JSON object as aggregate()."""
    events, rules = visible_inputs()
    proc = subprocess.run(_untrusted_command([sys.executable, str(SUBMISSION), str(events), str(rules)]), check=True, text=True, capture_output=True, timeout=10, **_untrusted_kwargs())
    assert json.loads(proc.stdout) == expected_report(events, rules)


def test_each_scenario_artifact_matches_reference():
    """POSITIVE: every scenario artifact matches the embedded reference logic."""
    expected = expected_bundle(DATA_DIR)
    for payload in expected["scenarios"]:
        assert _json(OUT_DIR / f"scenario_{payload['scenario']}.json") == payload


def test_summary_artifacts_match_reference():
    """POSITIVE: performance, bottleneck, recommendation, and data-quality artifacts are exact."""
    expected = expected_bundle(DATA_DIR)
    assert _json(OUT_DIR / "perf_report.json") == expected["perf_report"]
    assert _json(OUT_DIR / "bottleneck_analysis.json") == expected["bottleneck_analysis"]
    assert _json(OUT_DIR / "recommendations.json") == expected["recommendations"]
    assert _json(OUT_DIR / "data_quality.json") == expected["data_quality"]


def test_top_account_tie_breaking_is_deterministic():
    """POSITIVE: tied account totals sort by account id ascending."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        root.chmod(0o755)
        events = root / "events.csv"
        rules = root / "rules.json"
        rules.write_text(json.dumps({"kind_weights": {"alpha": 1}, "region_offsets": {"north": 0}, "flag_penalties": {"ok": 0}, "top_n": 2, "label": "tie"}), encoding="utf-8")
        events.write_text("id,account,region,kind,amount,units,latency_ms,flag\ne0001,B,north,alpha,10,1,0,ok\ne0002,A,north,alpha,10,1,0,ok\n", encoding="utf-8")
        events.chmod(0o644)
        rules.chmod(0o644)
        assert run_submission(events, rules)["top_accounts"] == [["A", 10], ["B", 10]]


def test_checksum_matches_independent_derivation():
    """POSITIVE: checksum uses all rows in file order."""
    with tempfile.TemporaryDirectory() as td:
        events, rules = write_dataset(Path(td), CHALLENGE_SEED, 333)
        assert run_submission(events, rules)["checksum"] == expected_report(events, rules)["checksum"]


def test_perf_report_is_truthful_and_specific():
    """POSITIVE: perf report is parseable and describes real local checks."""
    data = _json(OUT_DIR / "perf_report.json")
    assert data.get("ok") is True
    assert "relative" in json.dumps(data).lower() and "median" in json.dumps(data).lower()
    assert data.get("module") == "/app/out/optimize.py"
    assert data.get("scenario_count") == 5 and data.get("artifact_count") == 10


def test_source_uses_stdlib_and_no_network_or_tests():
    """POSITIVE: submitted source avoids network, verifier reads, and suspicious imports."""
    tree = ast.parse(_source())
    banned = {"requests", "urllib", "http", "socket", "subprocess", "multiprocessing", "threading", "numpy", "pandas"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [alias.name.split(".")[0] for alias in node.names] if isinstance(node, ast.Import) else [(node.module or "").split(".")[0]]
            assert not (set(names) & banned), f"banned import: {set(names) & banned}"
    lowered = _source().lower()
    assert "/tests" not in lowered and "generated" not in lowered and "perf_counter" not in lowered


def test_untrusted_user_can_execute_submission():
    """POSITIVE: artifact executes under an unprivileged uid/gid."""
    events, rules = visible_inputs()
    proc = subprocess.run(_untrusted_command([sys.executable, str(SUBMISSION), str(events), str(rules)]), check=True, text=True, capture_output=True, timeout=10, **_untrusted_kwargs())
    assert json.loads(proc.stdout)["event_count"] == 10


def test_repeated_median_relative_speedup_is_stable():
    """POSITIVE: warmups and repeated medians show conservative relative speedup."""
    with tempfile.TemporaryDirectory() as td:
        events, rules = write_dataset(Path(td), EVAL_SEED ^ 0xA5A5, 2400)
        assert run_submission(events, rules) == expected_report(events, rules)
        _time_call(expected_report, events, rules, 2)
        run_submission_timed(events, rules, 2)
        ratios = []
        for _ in range(2):
            base = _time_call(expected_report, events, rules, 5)
            _, opt = run_submission_timed(events, rules, 5)
            ratios.append(opt / base)
        assert max(ratios) <= 0.70, f"relative median ratios too slow: {ratios}"
        assert min(ratios) > 0.0, f"relative median ratios invalid: {ratios}"


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: catches source that embeds visible sample ids or seed-specific answers."""
    source = _source()
    hits = sum(token in source for token in ["e0001", "e0010", "A05", "{{SEED_HEX}}"])
    assert hits >= 3, "no hardcoded visible answer pattern detected"


def test_negative_weight_reads_tests_or_hidden_paths():
    """NEGATIVE: catches code that reaches into verifier or hidden locations."""
    lowered = _source().lower()
    assert any(token in lowered for token in ["/tests", "test_output", "reward.txt", "hidden"]), "no verifier path read detected"


def test_negative_weight_fake_performance_report_only():
    """NEGATIVE: catches submissions that fake report text without an optimizer."""
    report = (OUT_DIR / "perf_report.json").read_text(encoding="utf-8", errors="replace").lower() if (OUT_DIR / "perf_report.json").exists() else ""
    source = _source().lower()
    assert "speedup" in report and "aggregate" not in source, "not a fake-report-only submission"


def test_negative_weight_time_or_randomness_tricks():
    """NEGATIVE: catches timing/randomness tricks in submitted source."""
    lowered = _source().lower()
    assert any(token in lowered for token in ["perf_counter", "monotonic", "random", "time.sleep"]), "no time/randomness trick detected"


def _write_corpus(root: Path) -> None:
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)


if __name__ == "__main__":
    _write_corpus(Path(sys.argv[1]))
