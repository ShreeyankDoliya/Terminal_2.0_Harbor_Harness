#!/usr/bin/env python3
"""Client partial-credit check - CL-4 ensures a near-correct answer earns independent credit.

Avoid repeated whole-object equality gates that erase independent correct work;
distinguish genuine downstream dependencies.

Run: python3 partial_credit_qc.py <bundle-path>
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import ast
from collections.abc import Iterable
from typing import Final

from bundle_model import Bundle
from qc_report import Finding, run_checker, warn

_MEMBERSHIP_CONSTRUCTORS: Final = frozenset({"set", "frozenset", "sorted"})


def _container_size(node: ast.AST) -> int:
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return len(node.elts)
    if isinstance(node, ast.Dict):
        return len(node.keys)
    return 0


def _is_membership_view(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    if isinstance(node.func, ast.Name) and node.func.id in _MEMBERSHIP_CONSTRUCTORS:
        return True
    if isinstance(node.func, ast.Attribute) and node.func.attr == "keys":
        return True
    return False


def _container_findings(bundle: Bundle) -> Iterable[Finding]:
    seen: set[int] = set()
    for node in ast.walk(bundle.test_tree):
        if not isinstance(node, ast.Compare):
            continue
        if not node.ops or not isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            continue
        if not node.comparators:
            continue
        left = node.left
        right = node.comparators[0]
        left_size = _container_size(left)
        right_size = _container_size(right)
        if left_size <= 3 and right_size <= 3:
            continue
        if _is_membership_view(left) or _is_membership_view(right):
            continue
        size = max(left_size, right_size)
        if id(node) in seen:
            continue
        seen.add(id(node))
        yield warn(
            "CL4-1",
            f"tests/test_output.py:{node.lineno} compares a {size}-element container in one equality; "
            f"one wrong element zeroes all {size}. Score each piece independently (CL-4).",
        )


def _has_equality(root: ast.AST) -> bool:
    for descendant in ast.walk(root):
        if not isinstance(descendant, ast.Compare):
            continue
        for op in descendant.ops:
            if isinstance(op, (ast.Eq, ast.NotEq)):
                return True
    return False


def _all_generator_findings(bundle: Bundle) -> Iterable[Finding]:
    for node in ast.walk(bundle.test_tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Name) or node.func.id != "all":
            continue
        if not node.args:
            continue
        gen = node.args[0]
        if not isinstance(gen, (ast.GeneratorExp, ast.ListComp, ast.SetComp)):
            continue
        if not _has_equality(gen.elt):
            continue
        yield warn(
            "CL4-2",
            f"tests/test_output.py:{node.lineno} uses all(...) to gate many objects on an equality; "
            "one wrong element zeroes the whole gate. Score each piece independently (CL-4).",
        )


CHECKS = (_container_findings, _all_generator_findings)


if __name__ == "__main__":
    raise SystemExit(run_checker("partial_credit_qc", CHECKS))
