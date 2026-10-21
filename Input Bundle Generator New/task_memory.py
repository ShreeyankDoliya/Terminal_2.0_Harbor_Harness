#!/usr/bin/env python3
"""Task-idea memory for the input bundle generator.

Every bundle the generator scaffolds is recorded as one JSON line in
``memory/ideas.jsonl`` (next to this file). A row stores the idea behind the
task, never its answers: archetype, seed, name, premise, the graded ideas (one
line per check and judge criterion), the input files with their line counts and
hashes, the declared file dependency graph, and later the playground and
Step 10 results plus the delivery status.

The generator consults the ledger before writing a new bundle and refuses:

* the same archetype + seed as an earlier task (same seed = same data),
* input data whose combined hash matches an earlier task,
* a premise that is a near-duplicate (token Jaccard >= 0.9) of an earlier task
  of the same archetype.

Nothing from the ledger is ever written into a bundle.

Environment:
  IBG_MEMORY=off        disable recording and duplicate checks (unit tests)
  IBG_MEMORY_PATH=...   use a different ledger file

CLI:
  python3 task_memory.py list
  python3 task_memory.py show <name>
  python3 task_memory.py set-status <name> <generated|qc-passed|delivered|rejected> [--note TEXT]
  python3 task_memory.py record-step10 <name> --oracle 1,1,1,1,1 --nop 0 --stub 0.02
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DEFAULT_LEDGER = HERE / "memory" / "ideas.jsonl"
STATUSES = ("generated", "qc-passed", "delivered", "rejected")
NEAR_DUPLICATE = 0.9
_WORD = re.compile(r"[a-z0-9]+")
_DESCRIPTION = re.compile(r"@criterion\(description=(\"(?:[^\"\\]|\\.)*\")\)")


def enabled() -> bool:
    return os.environ.get("IBG_MEMORY", "on").strip().lower() not in {"off", "0", "false", "no"}


def ledger_path() -> Path:
    raw = os.environ.get("IBG_MEMORY_PATH")
    return Path(raw).expanduser().resolve() if raw else DEFAULT_LEDGER


def load(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or ledger_path()
    if not path.is_file():
        return []
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"[memory] {path}:{number} is not valid JSON: {exc}")
    return rows


def save(rows: list[dict[str, Any]], path: Path | None = None) -> None:
    path = path or ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows), encoding="utf-8"
    )
    tmp.replace(path)


def _tokens(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _count_lines(path: Path) -> int | None:
    data = path.read_bytes()
    if b"\x00" in data[:4096]:
        return None
    return data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)


def input_files(bundle: Path) -> dict[str, dict[str, Any]]:
    """Every file of every environment/ input directory, keyed '<dir>/<path>'."""
    env = bundle / "environment"
    files: dict[str, dict[str, Any]] = {}
    for path in sorted(p for d in env.iterdir() if d.is_dir() for p in d.rglob("*")):
        if path.is_file():
            files[path.relative_to(env).as_posix()] = {
                "bytes": path.stat().st_size,
                "lines": _count_lines(path),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
    return files


def data_hash(files: dict[str, dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for name, meta in sorted(files.items()):
        digest.update(f"{name}\0{meta['sha256']}\n".encode())
    return digest.hexdigest()


def graded_ideas(bundle: Path) -> dict[str, list[str]]:
    checks: list[str] = []
    tests_py = bundle / "tests" / "test_output.py"
    if tests_py.is_file():
        for literal in _DESCRIPTION.findall(tests_py.read_text(encoding="utf-8")):
            checks.append(json.loads(literal))
    criteria: list[str] = []
    judge = bundle / "tests" / "judge.toml"
    if judge.is_file():
        for item in tomllib.loads(judge.read_text(encoding="utf-8")).get("criterion", []):
            criteria.append(str(item.get("description", item.get("name", ""))))
    return {"test_checks": checks, "judge_criteria": criteria}


def build_row(
    bundle: Path,
    *,
    archetype: str,
    category: str,
    seed: int,
    title: str,
    premise: str,
    premise_is_default: bool,
    dependencies: dict[str, list[str]],
) -> dict[str, Any]:
    files = input_files(bundle)
    return {
        "name": bundle.name,
        "title": title,
        "archetype": archetype,
        "category": category,
        "seed": seed,
        "premise": premise,
        "premise_is_default": premise_is_default,
        "ideas": graded_ideas(bundle),
        "input_files": files,
        "dependency_graph": dependencies,
        "data_hash": data_hash(files),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": "generated",
        "status_note": "",
        "playground": None,
        "step10": None,
    }


def duplicate_reasons(
    rows: list[dict[str, Any]],
    *,
    name: str,
    archetype: str,
    seed: int,
    premise: str,
    premise_is_default: bool,
    data_digest: str | None = None,
) -> list[str]:
    """Reasons a new task would repeat an earlier one. Rows named ``name`` are ignored
    (regenerating the same bundle with --force replaces its own row)."""
    reasons = []
    for row in rows:
        if row.get("name") == name:
            continue
        if row.get("archetype") == archetype and row.get("seed") == seed:
            reasons.append(f"same archetype and seed as '{row['name']}' ({archetype}, seed {seed})")
        if data_digest and row.get("data_hash") == data_digest:
            reasons.append(f"input data is byte-identical to '{row['name']}'")
        if (
            row.get("archetype") == archetype
            and not premise_is_default
            and not row.get("premise_is_default")
        ):
            score = _jaccard(premise, str(row.get("premise", "")))
            if score >= NEAR_DUPLICATE:
                reasons.append(
                    f"premise is a near-duplicate of '{row['name']}' (similarity {score:.2f})"
                )
    return reasons


def upsert(row: dict[str, Any], path: Path | None = None) -> None:
    rows = [r for r in load(path) if r.get("name") != row["name"]]
    rows.append(row)
    save(rows, path)


def update(name: str, path: Path | None = None, **fields: Any) -> dict[str, Any]:
    rows = load(path)
    for row in rows:
        if row.get("name") == name:
            row.update(fields)
            save(rows, path)
            return row
    raise SystemExit(f"[memory] no task named '{name}' in {path or ledger_path()}")


def _floats(raw: str) -> list[float]:
    return [float(part) for part in raw.split(",") if part.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    show = sub.add_parser("show")
    show.add_argument("name")
    status = sub.add_parser("set-status")
    status.add_argument("name")
    status.add_argument("status", choices=STATUSES)
    status.add_argument("--note", default="")
    step10 = sub.add_parser("record-step10")
    step10.add_argument("name")
    step10.add_argument("--oracle", required=True, help="comma-separated rewards of the five oracle runs")
    step10.add_argument("--nop", required=True, type=float)
    step10.add_argument("--stub", required=True, type=float)
    step10.add_argument("--harbor", default="0.24.0")
    args = parser.parse_args(argv)

    if args.cmd == "list":
        for row in load():
            lines = sum(m["lines"] or 0 for m in row.get("input_files", {}).values())
            print(
                f"{row['name']:<40} {row['archetype']:<20} seed={row['seed']:<12} "
                f"files={len(row.get('input_files', {})):<3} lines={lines:<7} {row['status']}"
            )
        return 0
    if args.cmd == "show":
        for row in load():
            if row.get("name") == args.name:
                print(json.dumps(row, indent=2, sort_keys=True))
                return 0
        print(f"[memory] no task named '{args.name}'", file=sys.stderr)
        return 1
    if args.cmd == "set-status":
        update(args.name, status=args.status, status_note=args.note)
        return 0
    oracle = _floats(args.oracle)
    update(
        args.name,
        step10={
            "harbor": args.harbor,
            "oracle": oracle,
            "nop": args.nop,
            "stub": args.stub,
            "passed": len(oracle) == 5 and all(v == 1.0 for v in oracle) and args.nop == 0.0,
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
