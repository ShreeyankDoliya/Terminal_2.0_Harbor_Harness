#!/usr/bin/env python3
"""Prove a masked bundle names no task.

    python3 verify_mask.py <masked-bundle> --slug <original-name>
    python3 verify_mask.py <delivery-root> --manifest <mapping.json>
    python3 verify_mask.py <masked-bundle> --slug <name> --qc ../Input_Bundle_QC

Exits non-zero on the first failure. Every file is read as bytes, so a leak
hiding in a SQLite page or a spreadsheet is caught as surely as one in the TOML.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import uuid
from pathlib import Path

import mask_lib

QC_SCRIPTS = ("structure_qc.py", "instruction_qc.py", "tests_qc.py", "judge_qc.py")


class Checker:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.warnings: list[str] = []

    def ok(self, check: str, detail: str) -> None:
        print(f"pass [{check}] {detail}")

    def warn(self, check: str, detail: str) -> None:
        print(f"warn [{check}] {detail}")
        self.warnings.append(f"[{check}] {detail}")

    def fail(self, check: str, detail: str) -> None:
        print(f"FAIL [{check}] {detail}")
        self.failures.append(f"[{check}] {detail}")


def check_identifier(bundle: Path, slug: str, namespace: uuid.UUID, checker: Checker) -> str:
    name = bundle.name
    if not mask_lib.is_masked_name(name):
        checker.fail("M1", f"directory {name!r} is not a canonical v5 UUID")
        return name
    checker.ok("M1", f"directory name is a canonical v5 UUID: {name}")

    expected = mask_lib.derive_uuid(slug, namespace)
    if name != expected:
        checker.fail(
            "M2",
            f"{name} is not what {slug!r} derives to under namespace {namespace} "
            f"(expected {expected}); the mapping is not reproducible",
        )
    else:
        checker.ok("M2", f"{slug!r} re-derives to {name} under namespace {namespace}")
    return name


def check_task_name(bundle: Path, identifier: str, checker: Checker) -> None:
    """[task] name must be terminal-bench/<directory>, which structure_qc T13 enforces."""
    toml_path = bundle / "task.toml"
    if not toml_path.exists():
        checker.fail("M3", "task.toml is missing")
        return
    text = toml_path.read_text(encoding="utf-8")
    want = f'name = "terminal-bench/{identifier}"'
    if want in text:
        checker.ok("M3", f"[task] name is terminal-bench/{identifier}")
    else:
        checker.fail("M3", f"task.toml does not carry {want!r}; structure_qc T13 will fail")


def check_no_leaks(
    bundle: Path, slug: str, identifier: str, extra: tuple[str, ...], checker: Checker
) -> None:
    needles = {
        "slug": slug,
        "underscored": slug.replace("-", "_"),
        "spaced": slug.replace("-", " "),
        "title-case": slug.replace("-", " ").title(),
        "truncated": slug[: mask_lib.TRIAL_NAME_LIMIT],
    }
    for term in extra:
        needles[f"extra:{term}"] = term
    needles = {
        label: value
        for label, value in needles.items()
        if value and value != identifier and value != identifier[: len(value)]
    }

    hits: list[str] = []
    for path in mask_lib.iter_payload_files(bundle):
        raw = path.read_bytes()
        relative = path.relative_to(bundle).as_posix()
        for label, needle in needles.items():
            count = raw.count(needle.encode("utf-8"))
            if count:
                hits.append(f"{relative}: {label} {needle!r} x{count}")
    for path in sorted(bundle.rglob("*")):
        relative = path.relative_to(bundle).as_posix()
        for label, needle in needles.items():
            if needle in relative:
                hits.append(f"path {relative}: {label} {needle!r}")

    if hits:
        for hit in hits:
            checker.fail("M4", hit)
    else:
        checker.ok(
            "M4",
            f"no occurrence of {slug!r} or its {len(needles)} spelling(s) in any "
            f"file content or path",
        )


def check_host_paths(bundle: Path, checker: Checker) -> None:
    """No delivered file may quote an authoring machine home or temp path."""
    hits: list[str] = []
    for path in mask_lib.iter_payload_files(bundle):
        text = mask_lib.read_text(path)
        if text is None:
            continue
        found = {match.group(0) for match in mask_lib.HOST_PATH_RE.finditer(text)}
        for entry in sorted(found):
            hits.append(f"{path.relative_to(bundle).as_posix()}: {entry}")
    if hits:
        for hit in hits:
            checker.fail("M9", hit)
    else:
        checker.ok("M9", "no authoring-machine home or temp paths in any delivered file")


def check_run_metadata(bundle: Path, identifier: str, checker: Checker) -> None:
    """Trajectory metadata must carry one absolute path, int weights, no placeholder version."""
    pending = mask_lib.normalize_trajectory_metadata(bundle, identifier, apply=False)
    if pending:
        for relative in sorted(pending):
            checker.fail("M10", f"{relative}: {pending[relative]} field(s) not normalized")
        return
    runs = list(mask_lib.trajectory_runs(bundle))
    if not runs:
        checker.warn("M10", "no trajectory run directories to check")
        return
    checker.ok(
        "M10",
        f"{len(runs)} run(s) carry the canonical delivery path, integer weights "
        "and no placeholder tool version",
    )


def check_root_entries(bundle: Path, checker: Checker) -> None:
    entries = sorted(p.name for p in bundle.iterdir())
    missing = [e for e in mask_lib.REQUIRED_ROOT_ENTRIES if e not in entries]
    if missing:
        checker.fail("M5", f"missing required root entries: {missing}")
    else:
        checker.ok("M5", f"all five required root entries present: {entries}")

    forbidden = [
        str(p.relative_to(bundle))
        for p in bundle.rglob("*")
        if p.name in mask_lib.SKIP_NAMES or p.suffix in mask_lib.SKIP_SUFFIXES
    ]
    if forbidden:
        checker.fail("M6", f"local spill survived the copy: {forbidden}")
    else:
        checker.ok("M6", "no .DS_Store, __pycache__ or editor spill in the delivery")


def check_provenance(bundle: Path, identifier: str, slug: str, checker: Checker) -> None:
    truth = bundle / "solution" / "TRUTH.md"
    if not truth.exists():
        checker.fail("M7", "solution/TRUTH.md is missing")
        return
    text = truth.read_text(encoding="utf-8")
    stale = [
        line.strip()
        for line in text.splitlines()
        if line.strip().startswith(("uuid:", "instance_id:", "task_name:"))
        and identifier not in line
    ]
    if stale:
        checker.fail("M7", f"provenance still carries unmasked identity: {stale}")
    else:
        checker.ok("M7", "provenance block carries only the masked identity")


def run_qc(bundle: Path, qc_dir: Path, checker: Checker) -> None:
    for script in QC_SCRIPTS:
        path = qc_dir / script
        if not path.exists():
            checker.warn("M8", f"{script} not found in {qc_dir}")
            continue
        result = subprocess.run(
            [sys.executable, str(path), str(bundle)],
            capture_output=True,
            text=True,
        )
        tail = [
            line
            for line in result.stdout.splitlines()
            if line.startswith("FAIL") or "VERDICT" in line
        ]
        summary = "; ".join(tail[-3:]) or f"exit {result.returncode}"
        if result.returncode == 0:
            checker.ok("M8", f"{script} exit 0 ({summary})")
        else:
            checker.fail("M8", f"{script} exit {result.returncode}: {summary}")


def load_manifest(path: Path) -> dict[str, dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {entry["identifier"]: entry for entry in payload["mappings"]}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify that a masked bundle leaks no task name.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("target", type=Path, help="masked bundle, or a delivery root")
    parser.add_argument("--slug", help="original bundle name (required without --manifest)")
    parser.add_argument(
        "--manifest", type=Path, help="mapping written by the masker, to verify a whole root"
    )
    parser.add_argument(
        "--namespace",
        type=uuid.UUID,
        default=mask_lib.MASK_NAMESPACE,
        help=f"UUIDv5 namespace (default {mask_lib.MASK_NAMESPACE})",
    )
    parser.add_argument(
        "--extra-term", action="append", default=[], metavar="TEXT", help="additional literal"
    )
    parser.add_argument(
        "--keep-host-paths",
        action="store_true",
        help="skip M9, for a delivery masked with --keep-host-paths",
    )
    parser.add_argument(
        "--qc",
        type=Path,
        help="Input_Bundle_QC directory; also run the four QC scripts on the masked bundle",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    target = args.target.resolve()

    jobs: list[tuple[Path, str, tuple[str, ...]]] = []
    if args.manifest:
        entries = load_manifest(args.manifest)
        bundles = mask_lib.find_bundles(target)
        if not bundles:
            print(f"[verify] no bundle found under {target}", file=sys.stderr)
            return 2
        for bundle in bundles:
            entry = entries.get(bundle.name)
            if entry is None:
                print(f"[verify] {bundle.name} is absent from the manifest", file=sys.stderr)
                return 2
            jobs.append((bundle, entry["slug"], tuple(args.extra_term)))
    else:
        if not args.slug:
            print("[verify] --slug or --manifest is required", file=sys.stderr)
            return 2
        jobs.append((target, args.slug, tuple(args.extra_term)))

    overall = 0
    for bundle, slug, extra in jobs:
        print(f"\n=== {bundle}")
        checker = Checker()
        identifier = check_identifier(bundle, slug, args.namespace, checker)
        check_task_name(bundle, identifier, checker)
        check_root_entries(bundle, checker)
        check_provenance(bundle, identifier, slug, checker)
        check_no_leaks(bundle, slug, identifier, extra, checker)
        check_run_metadata(bundle, identifier, checker)
        if not args.keep_host_paths:
            check_host_paths(bundle, checker)
        if args.qc:
            run_qc(bundle, args.qc.resolve(), checker)

        verdict = "FAIL" if checker.failures else ("WARN" if checker.warnings else "PASS")
        print(
            f"VERDICT: {verdict} "
            f"({len(checker.failures)} fail, {len(checker.warnings)} warn)"
        )
        if checker.failures:
            overall = 1
    return overall


if __name__ == "__main__":
    sys.exit(main())
