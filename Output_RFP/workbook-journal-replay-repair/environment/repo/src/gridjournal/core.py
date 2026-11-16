"""Sequencing, concurrent-edit transformation and replay.

Every admitted operation gets a per-book revision.  An operation was authored
against the book as its session last saw it (``base``); before it is applied
it is moved through the structural operations other sessions got in first.
Applying a structural operation also rewrites every formula and name of the
book.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field

from . import parser
from .parser import (DEL_COLS, DEL_ROWS, INS_COLS, INS_ROWS, NAME, SET, STRUCTURAL, Op,
                     Receipt)

NODE_ORDER = {"a": 0, "b": 1, "c": 2}


@dataclass
class Applied:
    rev: int
    op: Op
    person: str | None
    status: str = "applied"  # applied | lost | absorbed | denied
    row: int | None = None
    col: int | None = None
    content: str | None = None
    at: int | None = None
    n: int | None = None
    name: str | None = None
    ref: str | None = None


@dataclass
class Book:
    book: str
    title: str
    compat: int
    cells: dict[tuple[int, int], str] = field(default_factory=dict)
    names: dict[str, tuple[str, tuple[int, int, int, int]]] = field(default_factory=dict)


@dataclass
class Replay:
    as_of: str
    books: dict[str, Book]
    applied: dict[str, list[Applied]]
    duplicates: int
    unreceived: list[str]
    after_as_of: int


# ---------------------------------------------------------------- sequencing

def sequence(receipts: list[Receipt], as_of: int) -> tuple[dict[str, list[Receipt]], int, int]:
    """Per-book receipts in revision order, plus the duplicate and late counts.

    Receipts from before the sequencer upgrade carry no revision; those were
    sequenced by receipt instant on the sequencer clock, then node, then log
    order, and take the revisions before the first logged one.
    """
    duplicates = sum(1 for r in receipts if r.status == "dup")
    applied = [r for r in receipts if r.status == "applied"]
    per_book: dict[str, list[Receipt]] = {}
    for r in applied:
        per_book.setdefault(r.book, []).append(r)
    ordered: dict[str, list[Receipt]] = {}
    late = 0
    for book, items in per_book.items():
        legacy = sorted((r for r in items if r.rev is None),
                        key=lambda r: (r.instant, NODE_ORDER[r.node], r.line))
        logged = sorted((r for r in items if r.rev is not None), key=lambda r: r.rev)
        for index, r in enumerate(legacy, 1):
            r.rev = index
        chain = legacy + logged
        kept = [r for r in chain if r.instant < as_of]
        late += len(chain) - len(kept)
        ordered[book] = kept
    return ordered, duplicates, late


# ---------------------------------------------------------------- transforms

def _axis(kind: str) -> str:
    return "row" if kind in (INS_ROWS, DEL_ROWS) else "col"


def shift_index(index: int, kind: str, at: int, n: int) -> int | None:
    """Move one row or column index through a structural edit; None if deleted."""
    if kind in (INS_ROWS, INS_COLS):
        return index + n if index >= at else index
    if at <= index < at + n:
        return None
    return index - n if index >= at + n else index


def shift_span(lo: int, hi: int, kind: str, at: int, n: int) -> tuple[int, int] | None:
    """Move a span of rows or columns; None when every member is deleted."""
    if kind in (INS_ROWS, INS_COLS):
        if at <= lo:
            return lo + n, hi + n
        if at <= hi:
            return lo, hi + n
        return lo, hi
    if at <= lo < at + n or at <= hi < at + n:
        return None
    return shift_index(lo, kind, at, n), shift_index(hi, kind, at, n)


def shift_rect(rect, kind, at, n):
    r1, c1, r2, c2 = rect
    if _axis(kind) == "row":
        span = shift_span(r1, r2, kind, at, n)
        return None if span is None else (span[0], c1, span[1], c2)
    span = shift_span(c1, c2, kind, at, n)
    return None if span is None else (r1, span[0], r2, span[1])


def _rewrite_ref_text(text: str, kind: str, at: int, n: int) -> str:
    """Rewrite one reference token, keeping its ``$`` markers."""
    parts = text.split(":")
    marks = []
    for part in parts:
        p = part.upper()
        col_abs = p.startswith("$")
        p = p.lstrip("$")
        letters = "".join(ch for ch in p if ch.isalpha())
        row_abs = "$" in p
        digits = p.replace("$", "")[len(letters):]
        marks.append((col_abs, letters, row_abs, int(digits)))
    if len(marks) == 1:
        col_abs, letters, row_abs, row = marks[0]
        col = parser.col_number(letters)
        if _axis(kind) == "row" and not row_abs:
            row = shift_index(row, kind, at, n)
        elif _axis(kind) == "col" and not col_abs:
            col = shift_index(col, kind, at, n)
        if row is None or col is None:
            return "#REF!"
        return _ref_text(col_abs, col, row_abs, row)
    (ca1, l1, ra1, row1), (ca2, l2, ra2, row2) = marks
    rect = (row1, parser.col_number(l1), row2, parser.col_number(l2))
    moved = shift_rect(rect, kind, at, n)
    if moved is None:
        return "#REF!"
    nr1, nc1, nr2, nc2 = moved
    return _ref_text(ca1, nc1, ra1, nr1) + ":" + _ref_text(ca2, nc2, ra2, nr2)


def _ref_text(col_abs: bool, col: int, row_abs: bool, row: int) -> str:
    return ("$" if col_abs else "") + parser.col_letters(col) + ("$" if row_abs else "") + str(row)


def rewrite_formula(content: str, kind: str, at: int, n: int) -> str:
    """Rewrite every reference in a formula through one structural edit.

    Only reference tokens change; everything else keeps its exact spelling.
    """
    if not content.startswith("="):
        return content
    body = content[1:]
    try:
        tokens = parser.tokenize(body)
    except ValueError:
        return content
    out = []
    pos = 0
    for tok in tokens:
        if tok.kind in ("ref", "range"):
            out.append(body[pos:tok.start])
            out.append(_rewrite_ref_text(tok.text, kind, at, n))
            pos = tok.end
    out.append(body[pos:])
    return "=" + "".join(out)


def transform(item: Applied, other: Applied) -> None:
    """Move ``item`` (not yet applied) through ``other`` (applied before it)."""
    kind, at, n = other.op.kind, other.at, other.n
    axis = _axis(kind)
    if item.status != "applied":
        return
    if item.op.kind == SET:
        if axis == "row":
            item.row = shift_index(item.row, kind, at, n)
        else:
            item.col = shift_index(item.col, kind, at, n)
        if item.row is None or item.col is None:
            item.status = "lost"
            return
    elif item.op.kind == NAME:
        moved = shift_rect(parser.parse_range(item.ref), kind, at, n)
        if moved is None:
            item.status = "lost"
            return
        item.ref = parser.range_name(moved)
    else:
        if _axis(item.op.kind) != axis:
            return
        mine_insert = item.op.kind in (INS_ROWS, INS_COLS)
        other_insert = kind in (INS_ROWS, INS_COLS)
        if mine_insert and other_insert:
            if item.at > at:
                item.at += n
        elif mine_insert:
            if item.at >= at + n:
                item.at -= n
            elif item.at > at:
                item.at = at
        elif other_insert:
            if at <= item.at:
                item.at += n
        else:
            lo, hi = item.at, item.at + item.n
            overlap = max(0, min(hi, at + n) - max(lo, at))
            if item.at >= at + n:
                item.at -= n
            elif item.at > at:
                item.at = at


# ---------------------------------------------------------------- replay

def apply(book: Book, item: Applied) -> None:
    if item.status != "applied":
        return
    kind = item.op.kind
    if kind == SET:
        if item.content == "":
            book.cells.pop((item.row, item.col), None)
        else:
            book.cells[(item.row, item.col)] = item.content
        return
    if kind == NAME:
        book.names[item.name] = (item.name, parser.parse_range(item.ref))
        return
    at, n = item.at, item.n
    moved: dict[tuple[int, int], str] = {}
    for (row, col), content in book.cells.items():
        if _axis(kind) == "row":
            row = shift_index(row, kind, at, n)
        else:
            col = shift_index(col, kind, at, n)
        if row is None or col is None:
            continue
        moved[(row, col)] = rewrite_formula(content, kind, at, n)
    book.cells = moved


def _landed(rec: Receipt, op: Op, person: str | None) -> Applied:
    return Applied(rec.rev, op, person, row=op.row, col=op.col, content=op.content,
                   at=op.at, n=op.n, name=op.name, ref=op.ref)


def replay(root) -> Replay:
    from pathlib import Path

    root = Path(root)
    manifest = parser.read_manifest(root)
    register = parser.read_books(root)
    snapshot = parser.read_snapshot(root)
    feeds: dict[str, Op] = {}
    for op in parser.read_feeds(root):
        feeds.setdefault(op.op_id, op)
    receipts = parser.read_receipts(root)
    sessions = parser.read_sessions(root)
    aliases = parser.read_directory(root)
    ordered, duplicates, late = sequence(receipts, manifest["as_of"])
    received = {r.op_id for r in receipts}
    unreceived = sorted(op_id for op_id in feeds if op_id not in received)

    books = {bid: Book(bid, meta["title"], meta["compat"], dict(snapshot.get(bid, {})))
             for bid, meta in register.items()}
    applied: dict[str, list[Applied]] = {}
    for bid in sorted(books):
        history: list[Applied] = []
        revs: list[int] = []
        for rec in ordered.get(bid, []):
            op = feeds[rec.op_id]
            session = sessions[op.session]
            person = parser.resolve_person(session, aliases)
            item = _landed(rec, op, person)
            if parser.role_of(person, session.opened, aliases) != "editor":
                item.status = "denied"
            for prior in history[bisect.bisect_right(revs, op.base):]:
                if prior.rev < item.rev \
                        and prior.op.kind in STRUCTURAL and prior.status == "applied":
                    transform(item, prior)
            apply(books[bid], item)
            history.append(item)
            revs.append(item.rev)
        applied[bid] = history
    return Replay(manifest["as_of_text"], books, applied, duplicates, unreceived, late)
