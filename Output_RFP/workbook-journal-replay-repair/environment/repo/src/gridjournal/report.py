"""Assemble the three documents a run publishes."""
from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

from . import calc, core, parser
from .parser import NAME, SET

ERROR_CODES = ("#CYCLE!", "#DIV/0!", "#NAME?", "#REF!", "#VALUE!")


def _value_doc(value) -> dict:
    if value[0] == "n":
        return {"type": "number", "value": calc.render_number(value[1])}
    if value[0] == "s":
        return {"type": "text", "value": value[1]}
    if value[0] == "e":
        return {"type": "error", "value": value[1]}
    return {"type": "empty", "value": ""}


def _op_doc(book: str, item: core.Applied) -> dict:
    doc = {
        "book": book,
        "rev": item.rev,
        "op": item.op.op_id,
        "session": item.op.session,
        "person": item.person,
        "kind": item.op.kind,
        "status": item.status,
    }
    if item.status == "applied":
        if item.op.kind == SET:
            doc["cell"] = parser.cell_name(item.row, item.col)
            doc["content"] = item.content
        elif item.op.kind == NAME:
            doc["name"] = item.name
            doc["ref"] = item.ref
        else:
            doc["at"] = item.at
            doc["n"] = item.n
    return doc


def build(root) -> tuple[dict, dict, dict]:
    """Return the parser, core and report documents for an export directory."""
    run = core.replay(root)
    ops = []
    for book in sorted(run.applied):
        ops.extend(_op_doc(book, item) for item in run.applied[book])
    parser_doc = {"as_of": run.as_of, "ops": ops}

    core_books = []
    rollup_books = []
    errors = {code: 0 for code in ERROR_CODES}
    cyclic = []
    for bid in sorted(run.books, key=lambda b: run.books[b].title):
        book = run.books[bid]
        evaluator = calc.Evaluator(book)
        values = evaluator.run()
        cyclic.extend({"book": bid, "cell": parser.cell_name(*key)} for key in sorted(evaluator.cycle_members))
        cells = []
        total = Fraction(0)
        formulas = 0
        for key in sorted(book.cells):
            value = values[key]
            cells.append({"cell": parser.cell_name(*key), "content": book.cells[key], **_value_doc(value)})
            if book.cells[key].startswith("="):
                formulas += 1
            if value[0] == "n":
                total += value[1]
            elif value[0] == "e":
                errors[value[1]] += 1
        names = [{"name": spelling, "ref": parser.range_name(rect)}
                 for _, (spelling, rect) in sorted(book.names.items())]
        core_books.append({"book": bid, "title": book.title, "compat": book.compat,
                           "cells": cells, "names": names})
        history = run.applied.get(bid, [])
        rollup_books.append({
            "book": bid,
            "cells": len(book.cells),
            "formulas": formulas,
            "numeric_total": calc.render_number(total),
            "ops_applied": sum(1 for i in history if i.status == "applied"),
            "ops_lost": sum(1 for i in history if i.status != "applied"),
        })
    core_doc = {"books": core_books}

    persons: dict[str, dict] = {}
    for bid, history in run.applied.items():
        for item in history:
            key = item.person or "unresolved"
            entry = persons.setdefault(key, {"person": key, "ops_applied": 0, "ops_lost": 0, "books": set()})
            entry["books"].add(bid)
            if item.status == "applied":
                entry["ops_applied"] += 1
            else:
                entry["ops_lost"] += 1
    person_rows = []
    for key in sorted(persons):
        entry = persons[key]
        person_rows.append({**entry, "books": len(entry["books"])})

    lost = sorted(i.op.op_id for h in run.applied.values() for i in h if i.status == "lost")
    absorbed = sorted(i.op.op_id for h in run.applied.values() for i in h if i.status == "absorbed")
    denied = sorted(i.op.op_id for h in run.applied.values() for i in h if i.status == "denied")
    quality = {
        "duplicates": run.duplicates,
        "unreceived": run.unreceived,
        "after_as_of": run.after_as_of,
        "lost": lost,
        "absorbed": absorbed,
        "denied": denied,
        "cyclic": cyclic,
        "error_cells": errors,
    }
    report_doc = {"quality": quality, "rollups": {"books": rollup_books, "persons": person_rows}}
    return parser_doc, core_doc, report_doc


def dump(doc: dict) -> str:
    return json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def write(root, out) -> None:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    parser_doc, core_doc, report_doc = build(root)
    for name, doc in (("module_parser.json", parser_doc), ("module_core.json", core_doc),
                      ("module_report.json", report_doc)):
        (out / name).write_text(dump(doc), encoding="utf-8")
