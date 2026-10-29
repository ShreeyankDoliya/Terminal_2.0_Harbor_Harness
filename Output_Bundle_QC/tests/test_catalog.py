from __future__ import annotations

import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "output_qc.py"
REPORT_METHODS = {"add", "ran", "skip"}


def is_check_id(value: str) -> bool:
    return 2 <= len(value) <= 3 and value[0].isupper() and value[1:].isdigit()


def emitted_check_ids() -> set[str]:
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        if not isinstance(function, ast.Attribute) or function.attr not in REPORT_METHODS:
            continue
        for argument in node.args:
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                if is_check_id(argument.value):
                    found.add(argument.value)
    return found


def test_catalog_matches_emitted_ids(qc) -> None:
    emitted = emitted_check_ids()
    catalogued = {spec.check for spec in qc.CATALOG}
    assert emitted == catalogued


def test_catalog_has_unique_ids_and_positive_statements(qc) -> None:
    identifiers = [spec.check for spec in qc.CATALOG]
    assert len(identifiers) == len(set(identifiers))
    for spec in qc.CATALOG:
        assert spec.statement
        assert not spec.statement.lower().startswith(("check", "verify", "ensure", "validate"))
        assert spec.scope in {"bundle", "arm", "run", "bundle+run"}


def test_difficulty_check_is_absent(qc) -> None:
    assert "A9" not in {spec.check for spec in qc.CATALOG}
    source = SOURCE.read_text(encoding="utf-8")
    assert "DIFFICULTY_BANDS" not in source
