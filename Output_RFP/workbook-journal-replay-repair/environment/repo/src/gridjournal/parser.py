"""Readers for a workspace export and the formula tokenizer.

An export directory holds one manifest, the book register, the base snapshot,
one operation feed per client family, one receipt log per ingest node, the
session register and the person directory.  Everything here turns those files
into plain records; sequencing and replay live in ``core``.
"""
from __future__ import annotations

import configparser
import csv
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

# Kinds every reader maps onto.
SET, INS_ROWS, DEL_ROWS, INS_COLS, DEL_COLS, NAME = (
    "set", "ins_rows", "del_rows", "ins_cols", "del_cols", "name")
STRUCTURAL = (INS_ROWS, DEL_ROWS, INS_COLS, DEL_COLS)

# Desk gateway kind codes.
DESK_CODES = {1: SET, 2: INS_ROWS, 3: DEL_ROWS, 4: INS_COLS, 5: DEL_COLS, 6: NAME}

WEB_TYPES = {
    "setCell": SET,
    "insertRows": INS_ROWS,
    "deleteRows": DEL_ROWS,
    "insertColumns": INS_COLS,
    "deleteColumns": DEL_COLS,
    "defineName": NAME,
}

MOBILE_VERBS = {
    "SET": SET,
    "INSROWS": INS_ROWS,
    "DELROWS": DEL_ROWS,
    "INSCOLS": INS_COLS,
    "DELCOLS": DEL_COLS,
    "NAME": NAME,
}

@dataclass
class Op:
    op_id: str
    session: str
    book: str
    base: int
    kind: str
    source: str
    row: int | None = None
    col: int | None = None
    content: str | None = None
    at: int | None = None
    n: int | None = None
    name: str | None = None
    ref: str | None = None


@dataclass
class Receipt:
    node: str
    line: int
    stamp: int  # seconds since the epoch on the receiving node's clock
    instant: int  # seconds since the epoch on the sequencer clock
    rev: int | None
    book: str
    op_id: str
    session: str
    kind: str
    status: str


@dataclass
class Session:
    session: str
    client: str
    build: str
    principal: str
    opened: int  # seconds since the epoch


@dataclass
class Alias:
    person: str
    kind: str
    value: str
    valid_from: int
    valid_to: int | None


# ---------------------------------------------------------------- addresses

_CELL_RE = re.compile(r"^\$?([A-Z]{1,3})\$?([1-9][0-9]*)$")


def col_number(letters: str) -> int:
    value = 0
    for ch in letters:
        value = value * 26 + (ord(ch) - 64)
    return value


def col_letters(number: int) -> str:
    out = ""
    while number > 0:
        number, rem = divmod(number - 1, 26)
        out = chr(65 + rem) + out
    return out


def parse_cell(text: str) -> tuple[int, int]:
    m = _CELL_RE.match(text.strip().upper())
    if not m:
        raise ValueError(f"bad cell address {text!r}")
    return int(m.group(2)), col_number(m.group(1))


def cell_name(row: int, col: int) -> str:
    return f"{col_letters(col)}{row}"


def parse_range(text: str) -> tuple[int, int, int, int]:
    """Return (row1, col1, row2, col2) for ``A1`` or ``A1:B5``."""
    parts = text.split(":")
    r1, c1 = parse_cell(parts[0])
    r2, c2 = parse_cell(parts[-1])
    return min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)


def range_name(rect: tuple[int, int, int, int]) -> str:
    r1, c1, r2, c2 = rect
    if (r1, c1) == (r2, c2):
        return cell_name(r1, c1)
    return f"{cell_name(r1, c1)}:{cell_name(r2, c2)}"


# ---------------------------------------------------------------- instants

def iso_seconds(text: str) -> int:
    text = text.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    stamp = datetime.fromisoformat(text)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return int(stamp.timestamp())


def iso_text(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- tokenizer

TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<string>"(?:[^"]|"")*")
  | (?P<error>\#REF!)
  | (?P<range>\$?[A-Za-z]{1,3}[0-9]+:\$?[A-Za-z]{1,3}[0-9]+)
  | (?P<ref>\$?[A-Za-z]{1,3}[0-9]+(?![A-Za-z0-9_.(]))
  | (?P<number>[0-9]+(?:\.[0-9]+)?)
  | (?P<func>[A-Za-z_][A-Za-z0-9_.]*(?=\s*\())
  | (?P<name>[A-Za-z_][A-Za-z0-9_.]*)
  | (?P<op><>|<=|>=|[-+*/&=<>(),])
    """,
    re.VERBOSE,
)


@dataclass
class Token:
    kind: str
    text: str
    start: int
    end: int


def tokenize(body: str) -> list[Token]:
    """Tokenize a formula body (the text after the leading ``=``)."""
    tokens: list[Token] = []
    pos = 0
    while pos < len(body):
        m = TOKEN_RE.match(body, pos)
        if not m:
            raise ValueError(f"cannot tokenize at {pos}: {body!r}")
        kind = m.lastgroup
        if kind != "ws":
            tokens.append(Token(kind, m.group(0), m.start(), m.end()))
        pos = m.end()
    return tokens


# ---------------------------------------------------------------- export files

def read_manifest(root: Path) -> dict:
    cfg = configparser.ConfigParser()
    cfg.read(root / "manifest.ini", encoding="utf-8")
    export = cfg["export"]
    return {
        "workspace": export["workspace"],
        "as_of": iso_seconds(export["as_of"]),
        "as_of_text": export["as_of"].strip(),
    }


def read_books(root: Path) -> dict[str, dict]:
    books: dict[str, dict] = {}
    with open(root / "books.psv", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="|"):
            books[row["book"]] = {"title": row["title"], "compat": int(row["compat"])}
    return books


def read_snapshot(root: Path) -> dict[str, dict[tuple[int, int], str]]:
    cells: dict[str, dict[tuple[int, int], str]] = {}
    with open(root / "snapshot.tsv", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
        header = next(reader)
        assert header == ["book", "cell", "content"], header
        for book, cell, content in reader:
            cells.setdefault(book, {})[parse_cell(cell)] = content
    return cells


def read_web(root: Path) -> list[Op]:
    ops = []
    with open(root / "feed_web.jsonl", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            kind = WEB_TYPES[rec["type"]]
            op = Op(rec["op"], rec["sess"], rec["book"], int(rec["base"]), kind, "web")
            if kind == SET:
                op.row, op.col = parse_cell(rec["cell"])
                op.content = rec["value"]
            elif kind == NAME:
                op.name, op.ref = rec["name"], rec["ref"]
            else:
                op.at, op.n = int(rec["at"]), int(rec["count"])
            ops.append(op)
    return ops


def read_desk(root: Path) -> list[Op]:
    ops = []
    with open(root / "feed_desk.csv", encoding="utf-8", newline="") as fh:
        for rec in csv.DictReader(fh):
            kind = DESK_CODES[int(rec["code"])]
            op = Op(rec["op_id"], rec["session"], rec["book"], int(rec["base_rev"]), kind, "desk")
            if kind == SET:
                op.row, op.col = int(rec["row"]), int(rec["col"])
                op.content = rec["payload"]
            elif kind == NAME:
                op.name, op.ref = rec["payload"].split("=", 1)
            else:
                op.at, op.n = int(rec["at"]), int(rec["count"])
            ops.append(op)
    return ops


_MOBILE_RE = re.compile(
    r"^(?P<stamp>\S+ \S+) (?P<sess>\S+) (?P<book>\S+) base=(?P<base>\d+) op=(?P<op>\S+) "
    r"(?P<verb>[A-Z]+) (?P<rest>.*)$")


def read_mobile(root: Path) -> list[Op]:
    ops = []
    with open(root / "feed_mobile.log", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("#"):
                continue
            m = _MOBILE_RE.match(line)
            if not m:
                raise ValueError(f"bad mobile line: {line!r}")
            kind = MOBILE_VERBS[m.group("verb")]
            base = int(m.group("base"))
            op = Op(m.group("op"), m.group("sess"), m.group("book"), base, kind, "mobile")
            rest = m.group("rest")
            if kind == SET:
                cell, content = rest.split(" := ", 1)
                op.row, op.col = parse_cell(cell)
                op.content = content
            elif kind == NAME:
                op.name, op.ref = rest.split(" ", 1)
            else:
                at, n = rest.split()
                op.at, op.n = int(at), int(n)
            ops.append(op)
    return ops


def read_feeds(root: Path) -> list[Op]:
    return read_web(root) + read_desk(root) + read_mobile(root)


_RECEIPT_RE = re.compile(r"(\w+)=(\S+)")


def read_receipts(root: Path) -> list[Receipt]:
    receipts = []
    for path in sorted(root.glob("receipts_*.log")):
        node = path.stem.split("_", 1)[1]
        with open(path, encoding="utf-8") as fh:
            for number, line in enumerate(fh, 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                stamp, rest = line.split(" ", 1)
                fields = dict(_RECEIPT_RE.findall(rest))
                instant = iso_seconds(stamp)
                rev = int(fields["rev"]) if "rev" in fields else None
                receipts.append(Receipt(node, number, instant, instant, rev, fields["book"], fields["op"],
                                        fields["sess"], fields["kind"], fields["status"]))
    return receipts


def read_sessions(root: Path) -> dict[str, Session]:
    sessions = {}
    with open(root / "sessions.csv", encoding="utf-8", newline="") as fh:
        for rec in csv.DictReader(fh):
            opened = int(rec["opened"])
            if rec["opened_unit"] == "ms":
                opened //= 1000
            client, _, build = rec["client"].partition("/")
            sessions[rec["session"]] = Session(rec["session"], client, build, rec["principal"], opened)
    return sessions


def read_directory(root: Path) -> list[Alias]:
    aliases = []
    with open(root / "directory.tsv", encoding="utf-8", newline="") as fh:
        for rec in csv.DictReader(fh, delimiter="\t"):
            valid_to = iso_seconds(rec["valid_to"]) if rec["valid_to"].strip() else None
            aliases.append(Alias(rec["person"], rec["kind"], rec["value"],
                                 iso_seconds(rec["valid_from"]), valid_to))
    return aliases


def normalize_principal(kind: str, value: str) -> str:
    value = value.strip()
    if kind == "email":
        local, _, domain = value.lower().partition("@")
        return f"{local}@{domain}"
    if kind == "empno":
        digits = value.upper().removeprefix("E")
        return str(int(digits))
    return value.lower()


def principal_kind(client: str) -> str:
    return {"web": "email", "desk": "empno", "mobile": "handle"}[client]


def resolve_person(session: Session, aliases: list[Alias]) -> str | None:
    """Person holding the session principal at the instant the session opened."""
    kind = principal_kind(session.client)
    wanted = normalize_principal(kind, session.principal)
    for alias in aliases:
        if alias.kind != kind or normalize_principal(kind, alias.value) != wanted:
            continue
        if alias.valid_from <= session.opened and (alias.valid_to is None or session.opened <= alias.valid_to):
            return alias.person
    return None


def role_of(person: str | None, instant: int, aliases: list[Alias]) -> str:
    """Role a person holds at an instant; anyone without a role row is a viewer."""
    for alias in aliases:
        if alias.person == person and alias.kind == "role" and alias.valid_from <= instant \
                and (alias.valid_to is None or instant < alias.valid_to):
            return alias.value
    return "viewer"
