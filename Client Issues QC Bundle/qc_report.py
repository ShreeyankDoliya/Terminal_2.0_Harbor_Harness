"""Shared reporter for the client-issue QC checkers.

Run: imported by every item<N>_qc.py and partial_credit_qc.py; not run directly.
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bundle_model import Bundle


class Level(StrEnum):
    PASS = "pass"
    WARN = "WARN"
    FAIL = "FAIL"


@dataclass(frozen=True, slots=True)
class Finding:
    level: Level
    check: str
    message: str

    def line(self) -> str:
        return f"{self.level} [{self.check}] {self.message}"


def ok(check: str, message: str) -> Finding:
    return Finding(Level.PASS, check, message)


def warn(check: str, message: str) -> Finding:
    return Finding(Level.WARN, check, message)


def fail(check: str, message: str) -> Finding:
    return Finding(Level.FAIL, check, message)


Check = Callable[["Bundle"], Iterable[Finding]]


def _usage(script: str) -> int:
    print(f"usage: {script} <bundle-path>", file=sys.stderr)
    return 2


def run_checker(title: str, checks: Sequence[Check]) -> int:
    from bundle_model import Bundle

    script = Path(sys.argv[0]).name
    if len(sys.argv) != 2:
        return _usage(script)
    bundle_path = Path(sys.argv[1])
    if not bundle_path.is_dir():
        return _usage(script)

    bundle = Bundle(bundle_path.resolve())
    findings: list[Finding] = []
    for check in checks:
        findings.extend(check(bundle))

    print(f"{title}: {bundle.name}")
    print("=" * 60)
    for level in Level:
        for finding in findings:
            if finding.level is level:
                print(finding.line())
    print("=" * 60)

    counts = {level: sum(1 for f in findings if f.level is level) for level in Level}
    print(
        f"SUMMARY: {counts[Level.PASS]} pass, "
        f"{counts[Level.WARN]} warn, {counts[Level.FAIL]} fail"
    )
    if counts[Level.FAIL]:
        print("VERDICT: FAIL")
        return 1
    if counts[Level.WARN]:
        print("VERDICT: WARN - tasker approval needed")
        return 0
    print("VERDICT: PASS")
    return 0
