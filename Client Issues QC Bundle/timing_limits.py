"""Timing threshold and subprocess timeout findings for item7_qc.py.

Run:
    (imported by item7_qc.py - no direct CLI)
"""
from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from typing import TYPE_CHECKING, Final

from qc_report import Finding, fail, warn
from source_scan import (
    keyword_value,
    module_constants,
    number_value,
    tail,
    timeout_handler_ids,
)

if TYPE_CHECKING:
    from bundle_model import Bundle

TIMING_NAME: Final = re.compile(
    r"\b(?:elapsed\w*|duration\w*|runtime|wall_?time|wall_?clock|took|time_taken|latency)\b"
    r"|monotonic\(\)|perf_counter\(\)|time\.time\(\)"
)

_STATED_WITHIN: Final = re.compile(
    r"\b(?:within|under|in under|at most|no more than|less than|inside)\s+"
    r"(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|milliseconds?|ms)\b",
    re.IGNORECASE,
)
_STATED_LIMIT: Final = re.compile(
    r"(\d+(?:\.\d+)?)[- ](second|minute|millisecond)s?\s+(?:limit|timeout|budget|cap)",
    re.IGNORECASE,
)
_BUDGET_LINE: Final = re.compile(
    r"\byou (?:have|get|are given)\s+\d+(?:\.\d+)?\s*(?:seconds?|minutes?|hours?)[^\n]*",
    re.IGNORECASE,
)

_TIMEOUT_TAILS: Final = frozenset(
    {"run", "call", "check_call", "check_output", "communicate", "wait"}
)


def _to_seconds(value: float, unit: str) -> float:
    unit_lower = unit.lower()
    if unit_lower.startswith("ms") or unit_lower.startswith("milli"):
        return value * 0.001
    if unit_lower.startswith("min"):
        return value * 60
    return value


def stated_limits(instruction: str) -> list[float]:
    filtered = _BUDGET_LINE.sub("", instruction)
    seconds: list[float] = []
    for match in _STATED_WITHIN.finditer(filtered):
        seconds.append(_to_seconds(float(match.group(1)), match.group(2)))
    for match in _STATED_LIMIT.finditer(filtered):
        seconds.append(_to_seconds(float(match.group(1)), match.group(2)))
    return seconds


def _threshold_parts(
    compare: ast.Compare,
    constants: dict[str, ast.AST],
) -> tuple[float, str] | None:
    if not compare.ops or not compare.comparators:
        return None
    op = compare.ops[0]
    if not isinstance(op, ast.Gt | ast.GtE | ast.Lt | ast.LtE):
        return None
    left_str = ast.unparse(compare.left)
    right = compare.comparators[0]
    right_str = ast.unparse(right)
    if TIMING_NAME.search(left_str):
        timing_label = left_str
        value_node = right
    elif TIMING_NAME.search(right_str):
        timing_label = right_str
        value_node = compare.left
    else:
        return None
    threshold = number_value(value_node, constants)
    if threshold is None:
        return None
    return threshold, timing_label


def threshold_findings(bundle: "Bundle") -> Iterable[Finding]:
    stated = stated_limits(bundle.instruction)
    constants = module_constants(bundle.test_tree)
    seen: set[tuple[int, float, str]] = set()
    for node in ast.walk(bundle.test_tree):
        if not isinstance(node, ast.Compare):
            continue
        parsed = _threshold_parts(node, constants)
        if parsed is None:
            continue
        threshold, timing_label = parsed
        key = (node.lineno, threshold, timing_label)
        if key in seen:
            continue
        seen.add(key)
        if stated and any(s <= threshold for s in stated):
            continue
        base = (
            f"test_output.py line {node.lineno}: timing threshold {threshold:g}s "
            f"on `{timing_label[:60]}`"
        )
        if stated:
            yield fail(
                "I7-6",
                f"{base} is tighter than every stated limit (stated: {sorted(set(stated))})",
            )
        else:
            yield fail("I7-6", f"{base} without any stated time limit in instruction.md")


def timeout_call_findings(bundle: "Bundle") -> Iterable[Finding]:
    stated = stated_limits(bundle.instruction)
    constants = module_constants(bundle.test_tree)
    handler_ids = timeout_handler_ids(bundle.test_tree)
    unset: list[tuple[int, float]] = []
    for node in ast.walk(bundle.test_tree):
        if not isinstance(node, ast.Call):
            continue
        if id(node) in handler_ids:
            continue
        if tail(node.func) not in _TIMEOUT_TAILS:
            continue
        timeout_node = keyword_value(node, "timeout")
        if timeout_node is None:
            continue
        timeout_value = number_value(timeout_node, constants)
        if timeout_value is None:
            continue
        if stated:
            min_stated = min(stated)
            if timeout_value < min_stated:
                yield fail(
                    "I7-6",
                    f"test_output.py line {node.lineno}: subprocess timeout "
                    f"{timeout_value:g}s is tighter than every stated limit "
                    f"(min stated {min_stated:g}s)",
                )
        else:
            unset.append((node.lineno, timeout_value))
    if unset and not stated:
        distinct = sorted({value for _, value in unset})
        lines = sorted({line for line, _ in unset})
        yield warn(
            "I7-6",
            f"subprocess timeouts {distinct} on lines {lines} without any stated "
            f"time limit in instruction.md",
        )
