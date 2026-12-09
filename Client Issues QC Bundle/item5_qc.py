#!/usr/bin/env python3
"""Client Item 5 - graded tests require incidental reference choices.

Run: python3 item5_qc.py <bundle-path>
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from typing import Final

from bundle_model import Bundle
from grading_terms import ASCII_ESCAPE, EXACT
from item5_literals import CHECKS as _LITERAL_CHECKS
from qc_report import Finding, fail, run_checker, warn
from source_scan import except_classes, function_owners, tail

_EXIT_CODE_TEMPLATE: Final = r"\b(?:exit|exits|exiting|status|code)\b[^.\n]{0,40}\b{n}\b"
_READ_TAILS: Final = frozenset({"read_bytes", "read_text", "hexdigest"})
_RAISES_TAILS: Final = frozenset({"raises", "assertRaises", "assertRaisesRegex"})
_SKIP_EXC: Final = frozenset({"Exception", "BaseException"})
_RETURNCODE: Final = "returncode"
_BYTE_CONTEXT_ATTRS: Final = frozenset({"read_bytes", "read_text", "hexdigest", "digest"})
_BYTE_CONTEXT_MODULES: Final = frozenset({"hashlib", "zlib", "hmac", "binascii"})


def _raises_class(call: ast.Call) -> str | None:
    func = call.func
    if not isinstance(func, ast.Attribute) or func.attr not in _RAISES_TAILS:
        return None
    if not call.args:
        return None
    first = call.args[0]
    if isinstance(first, ast.Name):
        return first.id
    if isinstance(first, ast.Attribute):
        return tail(first)
    return None


def _is_class_name_attr(attr: ast.Attribute) -> bool:
    if attr.attr != "__name__":
        return False
    value = attr.value
    if isinstance(value, ast.Call):
        func = value.func
        if isinstance(func, ast.Name) and func.id == "type":
            return True
    if isinstance(value, ast.Attribute):
        return value.attr == "__class__"
    return False


def _fstring_node_ids(tree: ast.Module) -> frozenset[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            for descendant in ast.walk(node):
                ids.add(id(descendant))
    return frozenset(ids)


def _exception_findings(bundle: Bundle) -> Iterable[Finding]:
    tree = bundle.test_tree
    fstring_ids = _fstring_node_ids(tree)
    owners = function_owners(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            cls_name = _raises_class(node)
            if cls_name and cls_name not in _SKIP_EXC and not bundle.in_corpus(cls_name):
                yield fail(
                    "I5-3",
                    f"tests/test_output.py:{getattr(node, 'lineno', 0)} asserts "
                    f"{cls_name!r} is raised but instruction.md does not name that "
                    "exception class (see 5e503abd).",
                )
        if isinstance(node, ast.Attribute) and _is_class_name_attr(node):
            if id(node) in fstring_ids:
                continue
            owner = owners.get(id(node))
            if owner is None:
                continue
            classes = except_classes(owner)
            missing = [cls for cls in classes if not bundle.in_corpus(cls)]
            if not classes or not missing:
                continue
            yield fail(
                "I5-3",
                f"tests/test_output.py:{getattr(node, 'lineno', 0)} records a raw "
                f"exception class name in {owner.name!r} whose except handler catches "
                f"{missing!r} that instruction.md does not name (see 5e503abd).",
            )


def _is_returncode_side(side: ast.AST) -> bool:
    if isinstance(side, ast.Attribute) and side.attr == _RETURNCODE:
        return True
    return isinstance(side, ast.Name) and side.id == _RETURNCODE


def _int_values(side: ast.AST) -> Iterable[int]:
    if isinstance(side, ast.Constant) and isinstance(side.value, int) and not isinstance(side.value, bool):
        yield side.value
    if isinstance(side, ast.List | ast.Tuple | ast.Set):
        for elt in side.elts:
            yield from _int_values(elt)


def _exit_code_findings(bundle: Bundle) -> Iterable[Finding]:
    corpus = bundle.corpus
    for node in ast.walk(bundle.test_tree):
        if not isinstance(node, ast.Compare):
            continue
        if not any(isinstance(op, ast.Eq | ast.NotEq | ast.In | ast.NotIn) for op in node.ops):
            continue
        sides = [node.left, *node.comparators]
        code_side = next((s for s in sides if _is_returncode_side(s)), None)
        if code_side is None:
            continue
        for other in (s for s in sides if s is not code_side):
            for value in _int_values(other):
                if value == 0:
                    continue
                pattern = re.compile(_EXIT_CODE_TEMPLATE.format(n=value), re.IGNORECASE)
                if pattern.search(corpus):
                    continue
                yield fail(
                    "I5-4",
                    f"tests/test_output.py:{getattr(node, 'lineno', 0)} asserts "
                    f"returncode is {value} which instruction.md and shipped inputs "
                    "never name as an exit status (CL-14).",
                )


def _reads_exact(call: ast.Call) -> bool:
    func = call.func
    if not isinstance(func, ast.Attribute):
        return False
    if func.attr in _READ_TAILS:
        return True
    if func.attr != "read":
        return False
    inner = func.value
    if not isinstance(inner, ast.Call):
        return False
    inner_func = inner.func
    return isinstance(inner_func, ast.Name) and inner_func.id == "open"


def _names_from_exact(tree: ast.Module) -> frozenset[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
            continue
        if not _reads_exact(node.value):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                names.add(target.id)
    return frozenset(names)


def _is_exact_side(node: ast.AST, exact_names: frozenset[str]) -> bool:
    if isinstance(node, ast.Call) and _reads_exact(node):
        return True
    return isinstance(node, ast.Name) and node.id in exact_names


def _exact_hits(tree: ast.Module, exact_names: frozenset[str]) -> list[int]:
    hits: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and any(isinstance(op, ast.Eq) for op in node.ops):
            if any(_is_exact_side(s, exact_names) for s in [node.left, *node.comparators]):
                hits.append(getattr(node, "lineno", 0))
                continue
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "all":
            for arg in node.args:
                for child in ast.walk(arg):
                    if not isinstance(child, ast.Compare):
                        continue
                    if not any(isinstance(op, ast.Eq) for op in child.ops):
                        continue
                    if any(_is_exact_side(s, exact_names) for s in [child.left, *child.comparators]):
                        hits.append(getattr(node, "lineno", 0))
                        break
                else:
                    continue
                break
    return hits


def _exact_findings(bundle: Bundle) -> Iterable[Finding]:
    if EXACT.search(bundle.instruction_norm):
        return
    tree = bundle.test_tree
    exact_names = _names_from_exact(tree)
    hits = sorted(set(_exact_hits(tree, exact_names)))
    if not hits:
        return
    preview = ", ".join(str(h) for h in hits[:6])
    more = "" if len(hits) <= 6 else f" (+{len(hits) - 6} more)"
    yield fail(
        "I5-5",
        f"tests/test_output.py compares whole-file reads for byte equality at lines "
        f"{preview}{more} but instruction.md and shipped inputs do not state "
        "exactness (see CL-5, CL-14).",
    )


def _is_json_dumps(call: ast.Call) -> bool:
    # json.dumps(...) or module-aliased alternatives are flagged by matching the
    # terminal attribute; naked dumps() without json. prefix is ignored because
    # it is routinely overridden with a bespoke serializer that does the right
    # thing for the local project.
    func = call.func
    if isinstance(func, ast.Attribute):
        if func.attr != "dumps":
            return False
        base = func.value
        if isinstance(base, ast.Name) and base.id == "json":
            return True
        if isinstance(base, ast.Attribute) and base.attr == "json":
            return True
    return False


def _ensure_ascii_kw(call: ast.Call) -> ast.keyword | None:
    for kw in call.keywords:
        if kw.arg == "ensure_ascii":
            return kw
    return None


def _kw_is_false(kw: ast.keyword) -> bool:
    return isinstance(kw.value, ast.Constant) and kw.value.value is False


def _function_hits_bytes(func: ast.AST) -> bool:
    # A dumps() result inside a function that also compares bytes, calls a hash
    # digest, or opens files in binary mode is the b625f36e failure mode: the
    # dumped string with ascii escapes never matches the raw UTF-8 bytes the
    # agent legitimately wrote. Looser call-site matches issue WARN not FAIL.
    for node in ast.walk(func):
        if isinstance(node, ast.Attribute) and node.attr in _BYTE_CONTEXT_ATTRS:
            return True
        if isinstance(node, ast.Call):
            callee = node.func
            if isinstance(callee, ast.Attribute):
                base = callee.value
                if isinstance(base, ast.Name) and base.id in _BYTE_CONTEXT_MODULES:
                    return True
    return False


def _ascii_escape_findings(bundle: Bundle) -> Iterable[Finding]:
    # Skip when the instruction or shipped docs explicitly ask for ASCII-only
    # output, backslash-u escapes, or byte-for-byte equality against a reference
    # that itself was produced with ensure_ascii=True.
    if ASCII_ESCAPE.search(bundle.corpus) or EXACT.search(bundle.instruction_norm):
        return
    tree = bundle.test_tree
    owners = function_owners(tree)
    seen: set[tuple[int, int]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _is_json_dumps(node):
            continue
        key = (getattr(node, "lineno", 0), getattr(node, "col_offset", 0))
        if key in seen:
            continue
        seen.add(key)
        kw = _ensure_ascii_kw(node)
        if kw is not None and _kw_is_false(kw):
            continue
        owner = owners.get(id(node))
        hits_bytes = bool(owner and _function_hits_bytes(owner))
        where = f"tests/test_output.py:{getattr(node, 'lineno', 0)}"
        owner_name = owner.name if owner else "<module>"
        if hits_bytes:
            yield fail(
                "I5-7",
                f"{where} calls json.dumps without ensure_ascii=False inside "
                f"{owner_name!r} which compares byte-level output; non-ASCII "
                "UTF-8 the agent emits correctly will be rejected (see b625f36e).",
            )
        else:
            yield warn(
                "I5-7",
                f"{where} calls json.dumps without ensure_ascii=False; confirm "
                "the comparison does not reject valid UTF-8 the agent may emit "
                "as raw bytes (see b625f36e).",
            )


CHECKS = _LITERAL_CHECKS + (
    _exception_findings,
    _exit_code_findings,
    _exact_findings,
    _ascii_escape_findings,
)


if __name__ == "__main__":
    raise SystemExit(run_checker("item5_qc", CHECKS))
