#!/usr/bin/env python3
"""Run the client-issue QC checks.

Run: python3 run_qc.py <bundle-path>
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

QC_ROOT: Final = Path(__file__).resolve().parent
QC_SCRIPTS: Final = (
    "item2_qc.py",
    "item3_qc.py",
    "item4_qc.py",
    "item5_qc.py",
    "item6_qc.py",
    "item7_qc.py",
    "item8_qc.py",
    "item9_qc.py",
    "partial_credit_qc.py",
)


@dataclass(frozen=True, slots=True)
class QCResult:
    script: str
    failures: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def _run_script(script: str, bundle: Path) -> QCResult:
    path = QC_ROOT / script
    if not path.is_file():
        return QCResult(script, (f"checker not found: {path}",))
    try:
        completed = subprocess.run(
            [sys.executable, str(path), str(bundle)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return QCResult(script, (f"checker could not complete: {exc}",))
    output_lines = (completed.stdout + completed.stderr).splitlines()
    failures = tuple(line for line in output_lines if line.startswith("FAIL "))
    warnings = tuple(line for line in output_lines if line.startswith("WARN "))
    if completed.returncode not in (0, 1) and not failures:
        detail_lines = completed.stderr.strip().splitlines() or ["no detail"]
        failures = (f"exit {completed.returncode}: {detail_lines[0]}",)
    return QCResult(script, failures, warnings)


def run_qc(bundle: Path) -> tuple[QCResult, ...]:
    """Run every client-issue checker against bundle and return results in order."""
    resolved = bundle.resolve()
    return tuple(_run_script(script, resolved) for script in QC_SCRIPTS)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the client-issue QC checks on an input bundle.")
    parser.add_argument("bundle", type=Path, help="Path to the bundle directory")
    args = parser.parse_args()
    if not args.bundle.is_dir():
        print(
            f"usage: run_qc.py <bundle-path> (not a directory: {args.bundle})",
            file=sys.stderr,
        )
        return 2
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
