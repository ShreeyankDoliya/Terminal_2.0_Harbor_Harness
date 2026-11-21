#!/usr/bin/env python3
"""Run the five authoritative static input-bundle QC checks."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final


QC_ROOT: Final = Path(__file__).resolve().parent
QC_SCRIPTS: Final = (
    "structure_qc.py",
    "instruction_qc.py",
    "tests_qc.py",
    "judge_qc.py",
    "traceability_qc.py",
)
_BINARY_SKIP: Final = re.compile(
    r"WARN \[X1\] (?P<count>\d+) file\(s\) named like text but "
    r"(?:read as binary, re-check by hand|skipped as binary, re-check any that are text): "
    r"(?P<names>.+)"
)


@dataclass(frozen=True, slots=True)
class QCResult:
    script: str
    failures: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    expected_warnings: tuple[str, ...] = ()


def _expected_zip_warning(script: str, line: str) -> bool:
    """Only exempt the structure check's X1 warning when every skip is a ZIP."""
    match = _BINARY_SKIP.fullmatch(line) if script == "structure_qc.py" else None
    if match is None:
        return False
    names = match["names"].split(", ")
    # structure_qc can truncate the list; do not exempt unseen skips.
    return len(names) == int(match["count"]) and all(
        name.endswith(".zip") for name in names
    )


def run_qc(bundle: Path) -> tuple[QCResult, ...]:
    """Collect every script's findings, including after a checker fails."""
    return tuple(_run_script(script, bundle.resolve()) for script in QC_SCRIPTS)


def _run_script(script: str, bundle: Path) -> QCResult:
    path = QC_ROOT / script
    if not path.is_file():
        return QCResult(script, (f"checker not found: {path}",))
    try:
        proc = subprocess.run(
            [sys.executable, str(path), str(bundle)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return QCResult(script, (f"checker could not complete: {exc}",))

    lines = (*proc.stdout.splitlines(), *proc.stderr.splitlines())
    failures = tuple(line for line in lines if line.startswith("FAIL"))
    if proc.returncode and not failures:
        detail = proc.stderr.strip() or proc.stdout.strip()
        failures = (f"exit {proc.returncode}" + (f": {detail}" if detail else ""),)
    warnings = tuple(line for line in lines if line.startswith("WARN"))
    expected = tuple(line for line in warnings if _expected_zip_warning(script, line))
    return QCResult(script, failures, tuple(line for line in warnings if line not in expected), expected)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    results = run_qc(args.bundle)
    for result in results:
        for line in result.warnings:
            print(f"WARN [{result.script}] {line}")
        for line in result.failures:
            print(f"FAIL [{result.script}] {line}")
        if not result.failures:
            print(f"PASS [{result.script}] static check completed")
    return int(any(result.failures for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
