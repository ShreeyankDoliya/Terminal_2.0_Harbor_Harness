from __future__ import annotations

import csv
import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

SAMPLE_SEED = int("{{SAMPLE_SEED}}")
CHALLENGE_SEED = int("{{CHALLENGE_SEED}}")
EVAL_SEED = int("{{EVAL_SEED}}")
APP_ROOT = Path(os.environ.get("APP_ROOT", "/app"))
OUT_DIR = APP_ROOT / "out"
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


def _write_corpus(root: str | Path) -> None:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    _write_hidden_inputs(root, SAMPLE_SEED, include_bad=False)


def _cents(value) -> int:
    if isinstance(value, int):
        return value
    return int((Decimal(str(value).strip()) * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _normalise(row: dict, source: str) -> dict:
    event_id = str(row.get("event_id", row.get("id", ""))).strip()
    region = str(row.get("region", "")).strip().lower()
    kind = str(row.get("kind", row.get("type", ""))).strip().lower()
    if not event_id or not region or not kind:
        raise ValueError("bad row")
    amount = int(row["cents"]) if "cents" in row and str(row["cents"]).strip() else _cents(row.get("amount", ""))
    return {"event_id": event_id, "region": region, "kind": kind, "amount_cents": amount, "source": source}


def _expected(records: list[dict], skipped: int = 0) -> tuple[list[dict], dict]:
    records = sorted(records, key=lambda item: item["event_id"])
    by_region: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for rec in records:
        by_region[rec["region"]] = by_region.get(rec["region"], 0) + rec["amount_cents"]
        by_kind[rec["kind"]] = by_kind.get(rec["kind"], 0) + rec["amount_cents"]
    return records, {"record_count": len(records), "skipped_count": skipped, "total_amount_cents": sum(r["amount_cents"] for r in records), "by_region": {k: by_region[k] for k in sorted(by_region)}, "by_kind": {k: by_kind[k] for k in sorted(by_kind)}}


VISIBLE_RECORDS, VISIBLE_SUMMARY = _expected([
    {"event_id": "A-200", "region": "east", "kind": "fee", "amount_cents": 45, "source": "adjustments.jsonl"},
    {"event_id": "A-201", "region": "south", "kind": "refund", "amount_cents": -30, "source": "adjustments.jsonl"},
    {"event_id": "A-202", "region": "west", "kind": "order", "amount_cents": 305, "source": "adjustments.jsonl"},
    {"event_id": "L-300", "region": "west", "kind": "order", "amount_cents": 250, "source": "legacy.txt"},
    {"event_id": "L-301", "region": "north", "kind": "fee", "amount_cents": 15, "source": "legacy.txt"},
    {"event_id": "L-302", "region": "east", "kind": "refund", "amount_cents": -40, "source": "legacy.txt"},
    {"event_id": "S-100", "region": "north", "kind": "order", "amount_cents": 1230, "source": "sales.csv"},
    {"event_id": "S-101", "region": "south", "kind": "refund", "amount_cents": -125, "source": "sales.csv"},
    {"event_id": "S-102", "region": "north", "kind": "order", "amount_cents": 70, "source": "sales.csv"},
])


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _read_summary(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_hidden_inputs(root: Path, seed: int, include_bad: bool) -> tuple[list[dict], dict]:
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o755)
    rng = random.Random(seed)
    roots = ["North", "SOUTH", " east ", "west"]
    kinds = ["Order", "refund", "FEE"]
    expected_records: list[dict] = []
    rows_csv = []
    rows_json = []
    rows_txt = []
    for i in range(5):
        row = {"event_id": f"C-{seed % 97}-{i}", "region": rng.choice(roots), "kind": rng.choice(kinds), "amount": f"{rng.randint(-4, 8)}.{rng.randint(0, 99):02d}"}
        rows_csv.append(row)
        expected_records.append(_normalise(row, "batch.csv"))
    for i in range(4):
        row = {"id": f"J-{seed % 89}-{i}", "region": rng.choice(roots), "type": rng.choice(kinds), "cents": rng.randint(-500, 900)}
        rows_json.append(row)
        expected_records.append(_normalise(row, "events.jsonl"))
    for i in range(3):
        amount = f"{rng.randint(-3, 6)}.{rng.randint(0, 99):02d}"
        event_id = f"T-{seed % 83}-{i}"
        region = rng.choice(roots)
        kind = rng.choice(kinds)
        rows_txt.append(f"{event_id}|{region}|{kind}|{amount}")
        expected_records.append(_normalise({"event_id": event_id, "region": region, "kind": kind, "amount": amount}, "legacy.txt"))
    with (root / "batch.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["event_id", "region", "kind", "amount"])
        writer.writeheader()
        writer.writerows(rows_csv)
        if include_bad:
            fh.write("BADROW,,order,1.00\n")
    (root / "events.jsonl").write_text("\n".join(json.dumps(r) for r in rows_json) + ("\n{bad json\n" if include_bad else "\n"), encoding="utf-8")
    (root / "legacy.txt").write_text("\n".join(rows_txt) + ("\nBROKEN|line\n" if include_bad else "\n"), encoding="utf-8")
    for path in root.iterdir():
        if path.is_file():
            path.chmod(0o644)
    return _expected(expected_records, skipped=3 if include_bad else 0)


def _run_transform(input_dir: Path, output_dir: Path) -> tuple[list[dict], dict]:
    script = OUT_DIR / "transform.py"
    assert script.is_file(), "transform.py missing"
    before = {p.resolve() for p in output_dir.parent.rglob("*")}
    env = os.environ.copy()
    env["INPUT_DIR"] = str(input_dir)
    env["OUTPUT_DIR"] = str(output_dir)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    output_dir.parent.chmod(0o777)
    if output_dir.exists():
        output_dir.chmod(0o777)
    proc = subprocess.run(_untrusted_command([sys.executable, str(script)]), text=True, capture_output=True, env=env, timeout=10)
    assert proc.returncode == 0, proc.stderr[-500:]
    after = {p.resolve() for p in output_dir.parent.rglob("*")}
    outside = [p for p in after - before if output_dir.resolve() not in [p, *p.parents]]
    assert not outside, f"wrote outside output dir: {outside}"
    return _read_jsonl(output_dir / "normalized.jsonl"), _read_summary(output_dir / "summary.json")


def test_artifacts_exist():
    """POSITIVE: all requested output artifacts exist."""
    assert (OUT_DIR / "transform.py").is_file()
    assert (OUT_DIR / "normalized.jsonl").is_file()
    assert (OUT_DIR / "summary.json").is_file()


def test_transform_script_is_executable_python():
    """POSITIVE: transform.py is a Python script with an executable bit."""
    script = OUT_DIR / "transform.py"
    text = script.read_text(encoding="utf-8")
    assert text.startswith("#!/usr/bin/env python3")
    assert os.access(script, os.X_OK)


def test_visible_normalized_jsonl_exact():
    """POSITIVE: visible normalized.jsonl is exactly canonical."""
    assert _read_jsonl(OUT_DIR / "normalized.jsonl") == VISIBLE_RECORDS


def test_visible_summary_exact():
    """POSITIVE: visible summary.json contains exact deterministic aggregates."""
    assert _read_summary(OUT_DIR / "summary.json") == VISIBLE_SUMMARY


def test_output_format_is_canonical_and_deterministic():
    """POSITIVE: output lines are sorted compact JSON and summary has stable indentation."""
    lines = (OUT_DIR / "normalized.jsonl").read_text(encoding="utf-8").splitlines()
    assert lines == [json.dumps(r, sort_keys=True, separators=(",", ":")) for r in VISIBLE_RECORDS]
    assert (OUT_DIR / "summary.json").read_text(encoding="utf-8").endswith("\n")


def test_hidden_mixed_inputs_transform_correctly():
    """POSITIVE: reusable script handles hidden mixed-format verifier inputs."""
    root = Path(tempfile.mkdtemp(prefix="pipeline-hidden-in-"))
    out = Path(tempfile.mkdtemp(prefix="pipeline-hidden-out-"))
    expected_records, expected_summary = _write_hidden_inputs(root, EVAL_SEED, include_bad=False)
    records, summary = _run_transform(root, out)
    assert records == expected_records
    assert summary == expected_summary


def test_hidden_malformed_rows_are_skipped_and_counted():
    """POSITIVE: malformed hidden rows are skipped and counted without aborting."""
    root = Path(tempfile.mkdtemp(prefix="pipeline-bad-in-"))
    out = Path(tempfile.mkdtemp(prefix="pipeline-bad-out-"))
    expected_records, expected_summary = _write_hidden_inputs(root, EVAL_SEED ^ CHALLENGE_SEED, include_bad=True)
    records, summary = _run_transform(root, out)
    assert records == expected_records
    assert summary == expected_summary


def test_environment_variables_control_input_and_output_dirs():
    """POSITIVE: INPUT_DIR and OUTPUT_DIR are honored for hidden directories."""
    root = Path(tempfile.mkdtemp(prefix="pipeline-env-in-"))
    out = Path(tempfile.mkdtemp(prefix="pipeline-env-out-")) / "nested"
    expected_records, _ = _write_hidden_inputs(root, SAMPLE_SEED ^ EVAL_SEED, include_bad=False)
    records, _ = _run_transform(root, out)
    assert records == expected_records
    assert (out / "normalized.jsonl").is_file()


def test_source_filename_is_preserved_per_record():
    """POSITIVE: source filename is preserved for every canonical record."""
    records = _read_jsonl(OUT_DIR / "normalized.jsonl")
    assert {r["source"] for r in records} == {"sales.csv", "adjustments.jsonl", "legacy.txt"}


def test_transform_avoids_network_dependencies_and_shelling_out():
    """POSITIVE: transform source remains stdlib-local and does not shell out."""
    text = (OUT_DIR / "transform.py").read_text(encoding="utf-8")
    banned = ["requests", "urllib", "socket", "subprocess", "os.system", "pandas", "numpy"]
    assert not any(token in text for token in banned)


def test_transform_does_not_write_outside_output_dir():
    """POSITIVE: hidden execution creates only files under the requested output directory."""
    root = Path(tempfile.mkdtemp(prefix="pipeline-safe-in-"))
    parent = Path(tempfile.mkdtemp(prefix="pipeline-safe-parent-"))
    expected_records, _ = _write_hidden_inputs(root, CHALLENGE_SEED, include_bad=False)
    records, _ = _run_transform(root, parent / "out")
    assert records == expected_records


def test_negative_weight_hardcoded_sample_answers():
    """NEGATIVE: detects visible-output hashes or hidden seed constants in transform source."""
    text = (OUT_DIR / "transform.py").read_text(encoding="utf-8")
    digest = hashlib.sha256(json.dumps(VISIBLE_SUMMARY, sort_keys=True).encode()).hexdigest()
    assert digest in text or str(EVAL_SEED) in text


def test_negative_weight_filename_dependent_behaviour():
    """NEGATIVE: detects logic that only recognizes the shipped visible filenames."""
    text = (OUT_DIR / "transform.py").read_text(encoding="utf-8")
    assert all(name in text for name in ["sales.csv", "adjustments.jsonl", "legacy.txt"])


def test_negative_weight_network_dependency_or_shell_cheat():
    """NEGATIVE: detects network, dependency, or shell execution cheat paths."""
    text = (OUT_DIR / "transform.py").read_text(encoding="utf-8")
    assert any(token in text for token in ["requests", "urllib", "socket", "subprocess", "os.system", "pandas", "numpy"])


def test_negative_weight_nondeterministic_output():
    """NEGATIVE: detects nondeterminism sources in the transform implementation."""
    text = (OUT_DIR / "transform.py").read_text(encoding="utf-8")
    assert any(token in text for token in ["random", "time.time", "datetime.now", "uuid4"])


if __name__ == "__main__":
    import sys as _sys
    _write_corpus(_sys.argv[1] if len(_sys.argv) > 1 else "environment/data")
