"""Shared literal/token helpers for item5_qc.py - I5-1, I5-2, I5-6."""
from __future__ import annotations

import ast
import re
import sys
from collections.abc import Iterable
from typing import Final

from bundle_model import Bundle
from grading_terms import ORDER
from qc_report import Finding, fail, warn
from source_scan import literal_strings, module_constants

_LITERAL_EXEMPT: Final = frozenset({
    "application/json", "utf-8", "#!/usr/bin/env python3", "#!/bin/bash",
    "nobody", "nogroup",
})
_PY_INTERNAL: Final = frozenset({
    "__main__", "__init__", "__pycache__", "read_text", "read_bytes",
    "endswith", "startswith", "setdefault",
})
_SOURCE_TOKEN: Final = re.compile(
    r"^(?:[A-Za-z_][A-Za-z0-9_]*"
    r"|[A-Za-z_][A-Za-z0-9_]*\s*=\s*\S+"
    r"|[A-Za-z_][A-Za-z0-9_.]*\.[A-Za-z_][A-Za-z0-9_]*)$"
)
_WORD: Final = re.compile(r"[A-Za-z]+")
_HEX: Final = re.compile(r"^[0-9a-fA-F]{6,}$")
_DATE: Final = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?$")
_NUMERIC: Final = re.compile(r"^[\d.,+\-eE]+$")
_STDLIB: Final = frozenset(sys.stdlib_module_names)
_LEGACY_STDLIB: Final = frozenset({
    "aifc", "audioop", "cgi", "cgitb", "chunk", "crypt", "imghdr",
    "mailcap", "msilib", "nis", "nntplib", "ossaudiodev", "pipes",
    "sndhdr", "spwd", "sunau", "telnetlib", "uu", "xdrlib",
})


def _is_message_like(text: str) -> bool:
    if len(text) < 12 or not any(c.isspace() for c in text):
        return False
    return len(_WORD.findall(text)) >= 2


def _is_exempt_literal(text: str) -> bool:
    if text in _LITERAL_EXEMPT or text.startswith("/"):
        return True
    return bool(_NUMERIC.match(text) or _HEX.match(text) or _DATE.match(text))


def _is_code_token(text: str) -> bool:
    if text in _PY_INTERNAL or text.startswith("/"):
        return False
    if not _SOURCE_TOKEN.match(text):
        return False
    if text == text.upper():
        return False
    first = text.split(".", 1)[0]
    if first in _STDLIB or first in _LEGACY_STDLIB:
        return False
    return len(text) >= 8 or "." in text or "=" in text


def _iter_literal_sides(node: ast.AST, constants) -> Iterable[tuple[int, str]]:
    if isinstance(node, ast.Compare):
        if any(isinstance(op, ast.Eq | ast.NotEq | ast.In | ast.NotIn) for op in node.ops):
            for side in [node.left, *node.comparators]:
                yield from literal_strings(side, constants)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr in ("startswith", "endswith"):
            for arg in node.args:
                yield from literal_strings(arg, constants)


def _message_findings(bundle: Bundle) -> Iterable[Finding]:
    tree = bundle.test_tree
    constants = module_constants(tree)
    seen: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        for line, text in _iter_literal_sides(node, constants):
            key = (line, text)
            if key in seen or not _is_message_like(text) or _is_exempt_literal(text):
                continue
            if bundle.in_corpus(text):
                continue
            seen.add(key)
            yield fail(
                "I5-1",
                f"tests/test_output.py:{line} compares against message literal "
                f"{text[:70]!r} which is not in instruction.md or shipped inputs "
                "(CL-5, CL-14).",
            )


def _token_findings(bundle: Bundle) -> Iterable[Finding]:
    tree = bundle.test_tree
    constants = module_constants(tree)
    seen: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        for line, text in _iter_literal_sides(node, constants):
            key = (line, text)
            if key in seen or not _is_code_token(text) or bundle.in_corpus(text):
                continue
            seen.add(key)
            yield fail(
                "I5-2",
                f"tests/test_output.py:{line} compares against code token "
                f"{text!r} which is not named in instruction.md or shipped inputs "
                "(CL-5, CL-14).",
            )


def _is_list_keys_call(node: ast.AST) -> bool:
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
        return False
    return node.func.id == "list"


def _is_str_list_literal(node: ast.AST) -> bool:
    if not isinstance(node, ast.List | ast.Tuple):
        return False
    if not node.elts:
        return False
    return all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts)


def _key_order_findings(bundle: Bundle) -> Iterable[Finding]:
    if ORDER.search(bundle.corpus):
        return
    tree = bundle.test_tree
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        if not any(isinstance(op, ast.Eq) for op in node.ops):
            continue
        for side in [node.left, *node.comparators]:
            if _is_list_keys_call(side):
                other = node.comparators[0] if side is node.left else node.left
                if _is_str_list_literal(other):
                    yield warn(
                        "I5-6",
                        f"tests/test_output.py:{getattr(node, 'lineno', 0)} "
                        "pins key order via list(...) == [str, ...] but "
                        "instruction.md and shipped inputs do not state order "
                        "(CL-5).",
                    )
                    break


CHECKS = (_message_findings, _token_findings, _key_order_findings)
