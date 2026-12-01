"""Item 6 scoring surface: descriptions, returns, grader normalisation.

Imported by item6_qc.py; not a standalone checker.
"""
from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from typing import Final

from bundle_model import Bundle
from grading_terms import STRICT_WS
from qc_report import Finding, fail, warn
from source_scan import criterion_call, criterion_description

_PLACEHOLDER: Final = re.compile(r"\{\{|\}\}|\{[^{}]*\}")
_READ_CALL: Final = re.compile(
    r"\.(?:read_text|read_bytes|open)\(|\bopen\(|json\.loads?\(|subprocess\."
)
_GUARD: Final = re.compile(
    r"\.exists\(\)|\.is_dir\(\)|\.is_file\(\)"
    r"|os\.path\.(?:exists|isdir|isfile)|os\.environ|environ\.get"
    r"|\btry\b|\bwith\b"
)
_NORM_WS: Final = re.compile(
    r"\.(?:strip|lstrip|rstrip)\(\)"
    r"|\.(?:lower|upper|casefold)\(\)"
    r"|\bconfigparser\b"
)


def _brace_findings(bundle: Bundle) -> Iterable[Finding]:
    for name, func in bundle.checks.items():
        decorator = criterion_call(func)
        if decorator is None:
            continue
        description = criterion_description(decorator)
        stripped = _PLACEHOLDER.sub("", description)
        if "{" in stripped or "}" in stripped:
            yield fail(
                "I6-2",
                f"tests/test_output.py @criterion for {name!r} description contains a"
                f" stray '{{' or '}}' which rewardkit's str.format will raise on; no reward"
                " will be written.",
            )


def _return_literal(stmt: ast.Return) -> str:
    value = stmt.value
    if value is None:
        return "bare"
    if isinstance(value, ast.Constant):
        if isinstance(value.value, bool):
            return "bool"
        if value.value is None:
            return "none"
        if isinstance(value.value, (int, float)):
            return "num"
        if isinstance(value.value, str):
            return "str"
    return "expr"


def _return_findings(bundle: Bundle) -> Iterable[Finding]:
    for name, func in bundle.checks.items():
        returns = [
            node for node in ast.walk(func) if isinstance(node, ast.Return)
        ]
        if not returns:
            yield warn(
                "I6-3",
                f"tests/test_output.py @criterion for {name!r} has no return;"
                " rewardkit treats missing return as failure.",
            )
            continue
        for stmt in returns:
            label = _return_literal(stmt)
            if label in ("bare", "none", "str"):
                yield fail(
                    "I6-3",
                    f"tests/test_output.py:{stmt.lineno} @criterion for {name!r} returns"
                    f" a {label!r} literal; rewardkit requires a bool/number return.",
                )


def _check_body_uses_reads(func: ast.FunctionDef) -> list[int]:
    hits: list[int] = []
    for stmt in func.body:
        if isinstance(stmt, (ast.Try, ast.With, ast.If)):
            continue
        text = ast.unparse(stmt)
        if _READ_CALL.search(text) and not _GUARD.search(text):
            hits.append(stmt.lineno)
    return hits


def _read_findings(bundle: Bundle) -> Iterable[Finding]:
    hits: list[tuple[str, int]] = []
    for name, func in bundle.checks.items():
        for lineno in _check_body_uses_reads(func):
            hits.append((name, lineno))
    if not hits:
        return
    sample = ", ".join(f"{name}@{lineno}" for name, lineno in hits[:5])
    yield warn(
        "I6-4",
        f"tests/test_output.py @criterion bodies read workspace files directly without"
        f" try/with/exists at {len(hits)} line(s); examples: {sample}."
        " An exception aborts rewardkit and no reward is written.",
    )


def _normaliser_findings(bundle: Bundle) -> Iterable[Finding]:
    if not STRICT_WS.search(bundle.instruction_norm):
        return
    lines = bundle.test_source.splitlines()
    hits: list[int] = []
    for index, text in enumerate(lines, start=1):
        if _NORM_WS.search(text):
            hits.append(index)
    if not hits:
        return
    sample = ", ".join(str(index) for index in hits[:5])
    yield warn(
        "I6-10",
        f"instruction or shipped corpus names strict whitespace/case rules while"
        f" tests apply strip/lower/configparser at {len(hits)} line(s); examples: {sample}."
        " 4ee62df1 shows this mis-grades compliant submissions.",
    )


CHECKS = (
    _brace_findings,
    _return_findings,
    _read_findings,
    _normaliser_findings,
)
