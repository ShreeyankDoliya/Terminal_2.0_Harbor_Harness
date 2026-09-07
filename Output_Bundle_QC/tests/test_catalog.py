"""Keeps the catalogue and the code in sync by reading the source, not by trust.

The catalogue is what lets the gate answer "what was actually checked?" instead
of only "what failed?". That answer is worth nothing if it drifts, and it drifts
silently: adding a check emits findings whether or not it is catalogued, and
deleting one leaves a catalogue row that quietly reports PASS forever.

So the test parses output_qc.py and compares the check IDs it actually emits
against the CATALOG, in both directions.
"""

from __future__ import annotations

import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "output_qc.py"

REPORT_METHODS = {"add", "ran", "skip"}


def emitted_check_ids() -> set[str]:
    tree = ast.parse(SOURCE.read_text())
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr not in REPORT_METHODS:
            continue
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                if is_check_id(arg.value):
                    found.add(arg.value)
    return found


def is_check_id(value: str) -> bool:
    return (
        2 <= len(value) <= 3
        and value[0].isalpha()
        and value[0].isupper()
        and value[1:].isdigit()
    )


def test_every_emitted_check_is_catalogued(qc):
    emitted = emitted_check_ids()
    catalogued = {spec.check for spec in qc.CATALOG}
    missing = sorted(emitted - catalogued)
    assert not missing, (
        f"these check IDs are emitted by output_qc.py but absent from CATALOG: "
        f"{missing}. An uncatalogued check cannot appear in --sheet, so a "
        f"reviewer cannot tell whether it ran."
    )


def test_every_catalogued_check_is_emitted(qc):
    emitted = emitted_check_ids()
    catalogued = {spec.check for spec in qc.CATALOG}
    orphans = sorted(catalogued - emitted)
    assert not orphans, (
        f"these CATALOG rows have no emitting code: {orphans}. They would "
        f"report PASS forever without ever verifying anything."
    )


def test_catalog_has_no_duplicate_ids(qc):
    ids = [spec.check for spec in qc.CATALOG]
    assert len(ids) == len(set(ids))


def test_every_catalog_statement_is_a_positive_claim(qc):
    """A catalogue entry has to say what passing MEANS, because that string is
    what a reviewer reads next to the word PASS. 'Checks the rubric' tells them
    nothing; 'every graded criterion matches tests/rubric.json' tells them
    exactly what they are now entitled to assume."""
    for spec in qc.CATALOG:
        assert spec.statement, f"{spec.check} has no statement"
        assert not spec.statement.lower().startswith(
            ("check", "verify", "ensure", "validate")
        ), (
            f"{spec.check} statement '{spec.statement}' describes the check, not "
            f"what passing means. State the guarantee, not the activity."
        )


def test_catalog_scopes_are_known(qc):
    for spec in qc.CATALOG:
        assert spec.scope in {"bundle", "arm", "run"}, (
            f"{spec.check} has unknown scope {spec.scope!r}"
        )
