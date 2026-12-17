#!/usr/bin/env python3
"""KP-24 training data rebuild (FPS-4).

Three stages, each reading only the directories it is given:

    build.py phase1 DATA_DIR P1_DIR
    build.py phase2 P1_DIR P2_DIR
    build.py phase3 P1_DIR P2_DIR P3_DIR
"""

from __future__ import annotations

import csv
import datetime as dt
import decimal
import hashlib
import html
import io
import json
import math
import os
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from fractions import Fraction

import yaml

EXIT_USAGE = 2
EXIT_INPUT = 3


class BuildError(Exception):
    """An error that ends the run with the input exit code."""


class UsageError(Exception):
    """A wrong invocation."""


# ---------------------------------------------------------------------------
# numbers
# ---------------------------------------------------------------------------

def scaled_half_even(value: Fraction, places: int) -> int:
    """value * 10**places rounded half to even."""
    scaled = Fraction(value) * (10 ** places)
    num, den = scaled.numerator, scaled.denominator
    whole, rest = divmod(num, den)
    twice = 2 * rest
    if twice > den or (twice == den and whole % 2):
        whole += 1
    return whole


def fmt_places(value, places: int) -> str:
    """Decimal text with exactly `places` places, half to even, no signed zero."""
    if value is None:
        return ""
    scaled = scaled_half_even(Fraction(value), places)
    sign = "-" if scaled < 0 else ""
    digits = str(abs(scaled)).rjust(places + 1, "0")
    if places == 0:
        return sign + digits
    return "%s%s.%s" % (sign, digits[:-places], digits[-places:])


def quantize(value, places: int) -> Fraction:
    """Round to `places` places, half to even, keeping an exact value."""
    if value is None:
        return None
    return Fraction(scaled_half_even(Fraction(value), places), 10 ** places)


def mean(values):
    return Fraction(sum(Fraction(v) for v in values), len(values))


# ---------------------------------------------------------------------------
# time zones (FPS-4 site register rules)
# ---------------------------------------------------------------------------

def _last_sunday(year: int, month: int) -> dt.date:
    following = (dt.date(year + 1, 1, 1) if month == 12
                 else dt.date(year, month + 1, 1))
    last = following - dt.timedelta(days=1)
    return last - dt.timedelta(days=(last.weekday() - 6) % 7)


def _nth_sunday(year: int, month: int, nth: int) -> dt.date:
    day = dt.date(year, month, 1)
    while day.weekday() != 6:
        day += dt.timedelta(days=1)
    return day + dt.timedelta(days=7 * (nth - 1))


def _eu_dst(moment: dt.datetime) -> bool:
    year = moment.year
    start = dt.datetime.combine(_last_sunday(year, 3), dt.time(1, 0))
    end = dt.datetime.combine(_last_sunday(year, 10), dt.time(1, 0))
    return start <= moment.replace(tzinfo=None) < end


def _us_dst(moment: dt.datetime) -> bool:
    year = moment.year
    start = dt.datetime.combine(_nth_sunday(year, 3, 2), dt.time(7, 0))
    end = dt.datetime.combine(_nth_sunday(year, 11, 1), dt.time(6, 0))
    return start <= moment.replace(tzinfo=None) < end


def utc_offset(rule: str, moment: dt.datetime) -> dt.timedelta:
    """UTC offset of a time zone rule at a UTC instant."""
    if rule == "ist":
        return dt.timedelta(hours=5, minutes=30)
    if rule == "eu":
        return dt.timedelta(hours=2 if _eu_dst(moment) else 1)
    if rule == "uk":
        return dt.timedelta(hours=1 if _eu_dst(moment) else 0)
    if rule == "us":
        return dt.timedelta(hours=-4 if _us_dst(moment) else -5)
    raise BuildError("unknown time zone rule %r" % rule)


def local_date(rule: str, moment: dt.datetime) -> dt.date:
    return (moment + utc_offset(rule, moment)).date()


def local_midnight(rule: str, day: dt.date) -> dt.datetime:
    """UTC instant of local midnight starting `day`."""
    naive = dt.datetime.combine(day, dt.time(0, 0))
    for guess in (dt.timedelta(0), dt.timedelta(hours=12)):
        approx = naive - utc_offset(rule, naive + guess)
        if local_date(rule, approx) == day and local_date(
                rule, approx - dt.timedelta(minutes=1)) != day:
            return approx
    # inside a spring-forward gap: walk minute by minute from the day before
    probe = naive - dt.timedelta(hours=14)
    while local_date(rule, probe) != day:
        probe += dt.timedelta(minutes=1)
    return probe


def local_to_utc(rule: str, naive: dt.datetime) -> dt.datetime:
    """Read a wall-clock time in a time zone rule."""
    for guess in (dt.timedelta(0), dt.timedelta(hours=12), dt.timedelta(hours=-12)):
        approx = naive - utc_offset(rule, naive + guess)
        if approx + utc_offset(rule, approx) == naive:
            return approx
    return naive - utc_offset(rule, naive)


# ---------------------------------------------------------------------------
# the standard
# ---------------------------------------------------------------------------

EPOCH_DATE = dt.date(1970, 1, 1)


def _md_rows(text: str, start: int):
    """Markdown table rows (lists of cells) starting at offset `start`."""
    rows = []
    for line in text[start:].split("\n"):
        line = line.strip()
        if not line.startswith("|"):
            if rows:
                break
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if all(set(c) <= set("-: ") and c for c in cells):
            continue
        rows.append(cells)
    return rows[1:] if rows else rows


class Standard:
    """The registers and tables of the FPS-4 standard."""

    def __init__(self, text: str):
        self.text = text
        self.freeze = self._instant(r"as-of freeze is `([^`]+)`")
        window = re.search(
            r"telemetry window runs from `([^`]+)` to `([^`]+)`", text)
        if not window:
            raise BuildError("telemetry window missing from the standard")
        self.window_start = dt.date.fromisoformat(window.group(1))
        self.window_end = dt.date.fromisoformat(window.group(2))
        self.sites = {}
        self.site_by_number = {}
        for code, number, _name, rule, region in self._table("Site register"):
            self.sites[code] = {"number": number, "rule": rule, "region": region}
            self.site_by_number[number] = code
        self.models = {m: oem for m, oem in self._table("Model catalogue")}
        self.vocab = {}
        for name, values in self._table("Code vocabularies"):
            self.vocab[name] = [v.strip() for v in values.split(",")]
        self.units = {}
        for quantity, unit, _meaning, extra in self._table("Unit register"):
            self.units.setdefault(quantity, []).append((unit, int(extra)))
        self.roles = {f: role for f, role in self._table("Source register")}
        self.fields = {}
        for file, table, field, ftype in self._table("Field register"):
            self.fields.setdefault((file, table), []).append((field, ftype))
        self.tables = {}
        for file, table in self.fields:
            self.tables.setdefault(file, []).append(table)

    def _instant(self, pattern: str) -> dt.datetime:
        found = re.search(pattern, self.text)
        if not found:
            raise BuildError("the standard does not state %r" % pattern)
        return parse_instant_z(found.group(1))

    def _table(self, heading: str):
        found = re.search(r"^#+ %s\s*$" % re.escape(heading), self.text, re.M)
        if not found:
            raise BuildError("the standard lacks the %s" % heading)
        return _md_rows(self.text, found.end())

    def canonical_unit(self, quantity: str) -> str:
        return self.units[quantity][0][0]

    def extra_places(self, quantity: str, unit: str) -> int:
        for name, extra in self.units[quantity]:
            if name == unit:
                return extra
        raise BuildError("unit %r unknown for %r" % (unit, quantity))

    def code_number(self, vocabulary: str, code: str) -> int:
        return self.vocab[vocabulary].index(code) + 1

    def table_of(self, file: str) -> str:
        tables = self.tables.get(file)
        if not tables or len(tables) != 1:
            raise BuildError("file %r has no single table" % file)
        return tables[0]


def parse_instant_z(text: str) -> dt.datetime:
    if not text.endswith("Z"):
        raise BuildError("instant %r is not UTC" % text)
    return dt.datetime.fromisoformat(text[:-1])


def fmt_instant(moment: dt.datetime) -> str:
    if moment is None:
        return ""
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_date(day: dt.date) -> str:
    return "" if day is None else day.isoformat()


# ---------------------------------------------------------------------------
# containers
# ---------------------------------------------------------------------------

class Segment:
    def __init__(self, seg_id, table, rows, control_rows, control_sum):
        self.seg_id = seg_id
        self.table = table
        self.rows = rows
        self.control_rows = control_rows
        self.control_sum = control_sum


def _control_pair(text: str):
    found = re.search(r"rows\s*[= ]\s*(\d+)[,; ]\s*sum\s*[= ]\s*(\S+)", text)
    if not found:
        raise BuildError("unreadable control %r" % text)
    return int(found.group(1)), found.group(2).strip().strip('"')


def _rows_from_cells(names, cells_list):
    rows = []
    for cells in cells_list:
        if len(cells) < len(names):
            cells = list(cells) + [""] * (len(names) - len(cells))
        elif len(cells) > len(names):
            raise BuildError("row with too many fields: %r" % (cells,))
        rows.append(dict(zip(names, cells)))
    return rows


def _read_delimited(text: str, sep: str):
    segments = []
    seg_id = names = None
    cells = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        if line.startswith("#segment "):
            seg_id = line[len("#segment "):].strip()
            names = None
            cells = []
        elif line.startswith("#control"):
            rows, total = _control_pair(line)
            segments.append(Segment(seg_id, None, _rows_from_cells(names, cells), rows, total))
            seg_id = names = None
        elif names is None:
            names = next(csv.reader([line], delimiter=sep)) if sep == "," else line.split(sep)
        else:
            if sep == ",":
                cells.append(next(csv.reader([line], delimiter=sep)))
            else:
                cells.append(line.split(sep))
    return segments


def _read_rec_log(text: str):
    segments = []
    seg_id = None
    rows = []
    pattern = re.compile(r'([A-Za-z_][A-Za-z_0-9]*)="([^"]*)"')
    for line in text.split("\n"):
        if not line.strip():
            continue
        if line.startswith("# segment "):
            seg_id = line[len("# segment "):].strip()
            rows = []
        elif line.startswith("# control"):
            count, total = _control_pair(line)
            segments.append(Segment(seg_id, None, rows, count, total))
            seg_id = None
        elif line.startswith("rec "):
            rows.append(dict(pattern.findall(line)))
    return segments


def _read_jsonl(text: str):
    segments = []
    seg_id = None
    rows = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        record = json.loads(line)
        if "segment" in record and len(record) == 1:
            seg_id = record["segment"]
            rows = []
        elif "control" in record and len(record) == 1:
            segments.append(Segment(seg_id, None, rows, int(record["control"]["rows"]),
                                    str(record["control"]["sum"])))
            seg_id = None
        else:
            rows.append({k: "" if v is None else str(v) for k, v in record.items()})
    return segments


def _read_json(text: str):
    return _segments_of_document(json.loads(text))


def _read_yaml(text: str):
    return _segments_of_document(yaml.safe_load(text))


def _segments_of_document(document: dict):
    segments = []
    for block in document["segments"]:
        rows = [{k: "" if v is None else str(v) for k, v in row.items()}
                for row in block["rows"]]
        segments.append(Segment(block["segment"], block.get("table"), rows,
                                int(block["control"]["rows"]), str(block["control"]["sum"])))
    return segments


def _read_xml(text: str):
    root = ET.fromstring(text)
    segments = []
    for block in root.findall("segment"):
        rows = [dict(node.attrib) for node in block if node.tag != "control"]
        control = block.find("control")
        segments.append(Segment(block.get("id"), None, rows, int(control.get("rows")),
                                control.get("sum")))
    return segments


def _read_fixed(text: str):
    segments = []
    seg_id = None
    names = None
    starts = None
    rows = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        if line.startswith("SEGMENT "):
            seg_id = line[len("SEGMENT "):].strip()
            names = None
            rows = []
        elif line.startswith("CONTROL"):
            count, total = _control_pair(line)
            segments.append(Segment(seg_id, None, rows, count, total))
            seg_id = None
        elif names is None:
            names = line.split()
            starts = [m.start() for m in re.finditer(r"\S+", line)]
        else:
            cells = []
            for index, start in enumerate(starts):
                stop = starts[index + 1] if index + 1 < len(starts) else len(line)
                cells.append(line[start:stop].strip())
            rows.append(dict(zip(names, cells)))
    return segments


def _read_md(text: str):
    segments = []
    seg_id = None
    names = None
    rows = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        header = re.match(r"^#+\s+Segment\s+(\S+)\s*$", stripped)
        if header:
            seg_id = header.group(1)
            names = None
            rows = []
        elif stripped.startswith("Control:") and seg_id:
            count, total = _control_pair(stripped)
            segments.append(Segment(seg_id, None, rows, count, total))
            seg_id = None
        elif stripped.startswith("|") and seg_id:
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if all(set(c) <= set("-: ") and c for c in cells):
                continue
            if names is None:
                names = cells
            else:
                rows.append(dict(zip(names, cells)))
    return segments


def _sql_values(line: str):
    body = line[line.index("VALUES (") + len("VALUES ("):]
    body = body.rstrip().rstrip(";").rstrip()
    if body.endswith(")"):
        body = body[:-1]
    cells = []
    index = 0
    while index < len(body):
        char = body[index]
        if char in " ,":
            index += 1
            continue
        if body[index:index + 4] == "NULL":
            cells.append("")
            index += 4
            continue
        if char != "'":
            raise BuildError("unquoted SQL value in %r" % line)
        index += 1
        buffer = []
        while True:
            if body[index] == "'":
                if index + 1 < len(body) and body[index + 1] == "'":
                    buffer.append("'")
                    index += 2
                    continue
                index += 1
                break
            buffer.append(body[index])
            index += 1
        cells.append("".join(buffer))
    return cells


def _read_sql(text: str):
    segments = []
    seg_id = names = None
    cells = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        if line.startswith("-- segment "):
            seg_id = line[len("-- segment "):].strip()
            names = None
            cells = []
        elif line.startswith("-- columns:"):
            names = [c.strip() for c in line[len("-- columns:"):].split(",")]
        elif line.startswith("-- control"):
            count, total = _control_pair(line)
            segments.append(Segment(seg_id, None, _rows_from_cells(names, cells), count, total))
            seg_id = None
        elif line.startswith("INSERT INTO"):
            cells.append(_sql_values(line))
    return segments


def _read_ini(text: str):
    segments = []
    seg_id = names = None
    cells = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        header = re.match(r"^\[segment (\S+)\]$", stripped)
        if header:
            seg_id = header.group(1)
            names = None
            cells = []
        elif stripped.startswith("columns"):
            names = [c.strip() for c in stripped.split("=", 1)[1].split(";")]
        elif stripped.startswith("control"):
            count, total = _control_pair(stripped.split("=", 1)[1])
            segments.append(Segment(seg_id, None, _rows_from_cells(names, cells), count, total))
            seg_id = None
        elif stripped.startswith("row"):
            cells.append([c.strip() for c in stripped.split("=", 1)[1].split(";")])
    return segments


def _read_toml(raw: bytes):
    document = tomllib.loads(raw.decode("utf-8"))
    segments = []
    for block in document["segment"]:
        rows = [{k: "" if v is None else str(v) for k, v in row.items()}
                for row in block["rows"]]
        segments.append(Segment(block["id"], block.get("table"), rows,
                                int(block["control"]["rows"]), str(block["control"]["sum"])))
    return segments


def _read_ics(text: str):
    segments = []
    seg_id = None
    rows = []
    current = None
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("X-SEGMENT:"):
            seg_id = stripped.split(":", 1)[1]
            rows = []
        elif stripped == "BEGIN:VEVENT":
            current = {}
        elif stripped == "END:VEVENT":
            rows.append(current)
            current = None
        elif stripped.startswith("X-CONTROL:"):
            count, total = _control_pair(stripped.split(":", 1)[1])
            segments.append(Segment(seg_id, None, rows, count, total))
            seg_id = None
        elif current is not None and ":" in stripped:
            key, value = stripped.split(":", 1)
            if key == "UID":
                current["__uid__"] = value
            elif key.startswith("X-"):
                current[key[2:]] = value
    return segments


def _read_mbox(text: str):
    segments = []
    seg_id = names = None
    cells = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        header = re.search(r"segment (\S+)\s*$", stripped)
        if stripped.startswith("Subject:") and header:
            seg_id = header.group(1)
            names = None
            cells = []
        elif stripped.startswith("Columns:"):
            names = [c.strip() for c in stripped[len("Columns:"):].split("|")]
        elif stripped.startswith("Control:") and seg_id:
            count, total = _control_pair(stripped)
            segments.append(Segment(seg_id, None, _rows_from_cells(names, cells), count, total))
            seg_id = None
        elif names is not None and "|" in stripped:
            cells.append([c.strip() for c in stripped.split("|")])
    return segments


def _read_html(text: str):
    segments = []
    seg_id = names = None
    cells = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        header = re.match(r'^<table data-segment="([^"]+)">$', stripped)
        if header:
            seg_id = header.group(1)
            names = None
            cells = []
            continue
        control = re.match(r'^<p class="control">(.*)</p>$', stripped)
        if control and seg_id:
            count, total = _control_pair(control.group(1))
            segments.append(Segment(seg_id, None, _rows_from_cells(names, cells), count, total))
            seg_id = None
            continue
        if stripped.startswith("<tr>") and seg_id:
            values = [html.unescape(c) for c in re.findall(r"<t[hd]>(.*?)</t[hd]>", stripped)]
            if names is None:
                names = values
            else:
                cells.append(values)
    return segments


def read_segments(path: str, name: str):
    """Decode the container of one source file into its segments."""
    with open(path, "rb") as handle:
        raw = handle.read()
    if name.endswith(".toml"):
        return _read_toml(raw)
    text = raw.decode("utf-8")
    if name.endswith(".csv"):
        return _read_delimited(text, ",")
    if name.endswith(".tsv"):
        return _read_delimited(text, "\t")
    if name.endswith(".log"):
        return _read_rec_log(text)
    if name.endswith(".jsonl"):
        return _read_jsonl(text)
    if name.endswith(".json"):
        return _read_json(text)
    if name.endswith(".yaml"):
        return _read_yaml(text)
    if name.endswith(".xml"):
        return _read_xml(text)
    if name.endswith(".txt"):
        return _read_fixed(text)
    if name.endswith(".md"):
        return _read_md(text)
    if name.endswith(".sql"):
        return _read_sql(text)
    if name.endswith(".ini"):
        return _read_ini(text)
    if name.endswith(".ics"):
        return _read_ics(text)
    if name.endswith(".mbox"):
        return _read_mbox(text)
    if name.endswith(".html"):
        return _read_html(text)
    raise BuildError("no container reader for %r" % name)


# ---------------------------------------------------------------------------
# profiles
# ---------------------------------------------------------------------------

class Profiles:
    def __init__(self, registry: dict, draft: dict, registry_file: str):
        self.registry_file = registry_file
        self.dialects = registry["dialects"]
        self.entries = registry["entries"]
        self.draft_entries = draft["entries"]
        self._chosen = {}
        for entry in self.entries:
            if entry["status"] != "active":
                continue
            key = (entry["file"], entry["segment"])
            held = self._chosen.get(key)
            if held is None or entry["revision"] >= held["revision"]:
                self._chosen[key] = entry
        self._draft_chosen = {}
        for entry in self.draft_entries:
            key = (entry["file"], entry["segment"])
            held = self._draft_chosen.get(key)
            if held is None or entry["revision"] >= held["revision"]:
                self._draft_chosen[key] = entry

    def dims(self, file: str, segment: str, errata=None):
        entry = self._chosen.get((file, segment))
        if entry is None:
            raise BuildError("no active profile for %s#%s" % (file, segment))
        if entry.get("inherit") == "draft":
            source = self._draft_chosen.get((file, segment))
            if source is None:
                raise BuildError("no draft profile for %s#%s" % (file, segment))
            dims = dict(source.get("dims") or {})
        else:
            dims = dict(entry.get("dims") or {})
        dims = {k: str(v) for k, v in dims.items()}
        if errata:
            target = "%s#%s#%s" % (file, segment, entry["revision"])
            for field, value in errata.for_record(self.registry_file, target).items():
                if value is None or value == "":
                    dims.pop(field, None)
                else:
                    dims[field] = value
        return dims

    def alt_columns(self, file: str):
        return self.dialects[file]["alt_columns"]

    def tag_system(self, file: str):
        return self.dialects[file]["tag_system"]


def registry_records(registry: dict):
    """Canonical lines of a profile register (output contract)."""
    lines = []
    for entry in registry["entries"]:
        dims = entry.get("dims") or {}
        joined = ";".join("%s=%s" % (k, dims[k]) for k in sorted(dims))
        lines.append("|".join([
            str(entry["file"]), str(entry["segment"]), str(entry["revision"]),
            str(entry["status"]), str(entry.get("inherit") or ""), joined]))
    return lines


# ---------------------------------------------------------------------------
# errata
# ---------------------------------------------------------------------------

class Errata:
    def __init__(self):
        self.map = {}

    def add(self, target_file, target_rid, field, value, approved_at, order):
        key = (target_file, target_rid, field)
        held = self.map.get(key)
        if held is None or (approved_at, order) >= (held[1], held[2]):
            self.map[key] = (value, approved_at, order)

    def for_record(self, target_file, target_rid):
        out = {}
        for (file, rid, field), (value, _at, _order) in self.map.items():
            if file == target_file and rid == target_rid:
                out[field] = value
        return out

    def index(self):
        by_file = {}
        for (file, rid, field), (value, _at, _order) in self.map.items():
            by_file.setdefault(file, {}).setdefault(rid, {})[field] = value
        return by_file


# ---------------------------------------------------------------------------
# field decoding
# ---------------------------------------------------------------------------

GROUPING = {"plain": ("", "."), "en": (",", "."), "de": (".", ","),
            "fr": (" ", ","), "ch": ("'", ".")}


class Decoder:
    """Decodes the records of one segment with its resolved profile."""

    def __init__(self, standard: Standard, profiles: Profiles, context, file: str,
                 table: str, dims: dict):
        self.standard = standard
        self.profiles = profiles
        self.context = context
        self.file = file
        self.table = table
        self.dims = dims
        self.fields = standard.fields[(file, table)]
        self.names = self._written_names()

    def _written_names(self):
        """Field name -> written column name (FPS-4 2.3 cols)."""
        order = [name for name, _type in self.fields]
        if self.dims.get("cols") == "alt":
            alt = self.profiles.alt_columns(self.file)
            return {f: alt[f] for f in order}
        return {f: f for f in order}

    # -- scalars ------------------------------------------------------------
    def _null_token(self):
        return {"empty": "", "na": "NA", "dash": "-", "nullword": "null",
                "n999": "-999"}[self.dims.get("nulls", "empty")]

    def is_empty(self, raw: str, optional: bool) -> bool:
        if raw is None:
            return True
        token = self._null_token()
        if optional:
            if self.dims.get("nulls") == "nullword":
                return raw == "" or raw.lower() == "null" or raw == "None"
            if raw == token:
                return True
            return raw == ""
        return raw == ""

    def _number(self, raw: str) -> Fraction:
        group, point = GROUPING[self.dims.get("locale", "plain")]
        text = raw.strip().replace("\u00a0", " ")
        if group:
            text = text.replace(group, "")
        if point != ".":
            text = text.replace(point, ".")
        if text in ("", "-", "+"):
            raise BuildError("unreadable number %r in %s" % (raw, self.file))
        return Fraction(text)

    def _instant(self, raw: str) -> dt.datetime:
        clock = self.dims.get("clock", "utc")
        text = raw.strip()
        if clock == "utc":
            return parse_instant_z(text)
        if clock == "offset":
            moment = dt.datetime.fromisoformat(text)
            if moment.tzinfo is None:
                raise BuildError("instant %r carries no offset" % raw)
            return moment.astimezone(dt.timezone.utc).replace(tzinfo=None)
        if clock == "epoch":
            return dt.datetime(1970, 1, 1) + dt.timedelta(seconds=int(self._number(text)))
        if clock == "epoch_ms":
            millis = int(self._number(text))
            if millis % 1000:
                raise BuildError("epoch_ms %r is not whole seconds" % raw)
            return dt.datetime(1970, 1, 1) + dt.timedelta(seconds=millis // 1000)
        if clock == "local":
            return None  # resolved by the caller, which knows the site
        raise BuildError("unknown clock %r" % clock)

    def _local_parts(self, raw: str):
        text = raw.strip()
        form = self.dims.get("date_form", "iso")
        if form == "compact":
            return dt.datetime.strptime(text, "%Y%m%dT%H%M%S")
        date_part, time_part = text.split(" ")
        return dt.datetime.combine(self._date(date_part), dt.time.fromisoformat(time_part))

    def _date(self, raw: str) -> dt.date:
        text = raw.strip()
        form = self.dims.get("date_form", "iso")
        if form == "iso":
            return dt.date.fromisoformat(text)
        if form == "dmy":
            return dt.datetime.strptime(text, "%d/%m/%Y").date()
        if form == "mdy":
            return dt.datetime.strptime(text, "%m/%d/%Y").date()
        if form == "compact":
            return dt.datetime.strptime(text, "%Y%m%d").date()
        raise BuildError("unknown date_form %r" % form)

    def _quantity(self, raw: str, quantity: str, places: int) -> Fraction:
        unit = self.dims.get("unit_" + quantity, self.standard.canonical_unit(quantity))
        value = self._number(raw)
        if self.dims.get("numform", "decimal") == "scaled":
            power = places + self.standard.extra_places(quantity, unit)
            if power < 0:
                power = 0
            if unit == "k" and power < 2:
                power = 2
            value = value / Fraction(10 ** power)
        return quantize(convert_to_canonical(quantity, unit, value), places)

    def _plain(self, raw: str, places: int) -> Fraction:
        value = self._number(raw)
        if self.dims.get("numform", "decimal") == "scaled":
            power = max(places, 0)
            value = value / Fraction(10 ** power)
        return quantize(value, places)

    def _code(self, raw: str, vocabulary: str) -> str:
        values = self.standard.vocab[vocabulary]
        text = raw.strip()
        form = self.dims.get("status", "word")
        if form == "num":
            index = int(text)
            if not 1 <= index <= len(values):
                raise BuildError("code %r outside %s" % (raw, vocabulary))
            return values[index - 1]
        lowered = text.lower()
        if lowered not in values:
            raise BuildError("code %r not in %s" % (raw, vocabulary))
        return lowered

    def _bool(self, raw: str) -> bool:
        text = raw.strip().lower()
        if text in ("true", "y", "1"):
            return True
        if text in ("false", "n", "0"):
            return False
        raise BuildError("unreadable flag %r" % raw)

    def _acode(self, raw: str) -> int:
        text = raw.strip()
        form = self.dims.get("codeform", "dec")
        if form == "dec":
            return int(self._number(text))
        if form == "pref":
            if not text.startswith("E-"):
                raise BuildError("alarm code %r is not prefixed" % raw)
            return int(text[2:])
        if form == "hex":
            if not text.lower().startswith("0x"):
                raise BuildError("alarm code %r is not hexadecimal" % raw)
            return int(text[2:], 16)
        raise BuildError("unknown codeform %r" % form)

    def _site(self, raw: str) -> str:
        text = raw.strip()
        if self.dims.get("site_ref", "code") == "num":
            code = self.standard.site_by_number.get(text)
            if code is None:
                raise BuildError("unknown site number %r" % raw)
            return code
        if text not in self.standard.sites:
            raise BuildError("unknown site code %r" % raw)
        return text

    # -- records ------------------------------------------------------------
    def decode(self, rows):
        """Returns a list of records: dict field -> value (None when empty)."""
        out = []
        for raw_row in rows:
            out.append(self._decode_row(raw_row))
        return out

    def _raw(self, raw_row, field, written):
        if field == self.fields[0][0] and "__uid__" in raw_row:
            return raw_row["__uid__"]
        for key in (written, written.upper(), field, field.upper()):
            if key in raw_row:
                return raw_row[key]
        return None

    def _decode_row(self, raw_row):
        record = {}
        texts = {}
        for field, _ftype in self.fields:
            texts[field] = self._raw(raw_row, field, self.names[field])
        # absolute timestamps first; local ones need the site, resolved below
        for field, ftype in self.fields:
            optional = ftype.endswith("?")
            base = ftype[:-1] if optional else ftype
            raw = texts[field]
            if self.is_empty(raw, optional):
                record[field] = None
                continue
            if base in ("rid", "text"):
                record[field] = raw.strip()
            elif base == "ts":
                record[field] = self._instant(raw)
            elif base == "date":
                record[field] = self._date(raw)
            elif base == "int":
                record[field] = int(self._number(raw))
            elif base == "bool":
                record[field] = self._bool(raw)
            elif base == "acode":
                record[field] = self._acode(raw)
            elif base == "site":
                record[field] = self._site(raw)
            elif base == "asset":
                record[field] = raw.strip()
            elif base.startswith("code:"):
                record[field] = self._code(raw, base.split(":", 1)[1])
            elif base.startswith("q:"):
                _tag, quantity, places = base.split(":")
                record[field] = self._quantity(raw, quantity, int(places))
            elif base.startswith("n:"):
                record[field] = self._plain(raw, int(base.split(":")[1]))
            else:
                raise BuildError("unknown field type %r" % ftype)
        if self.dims.get("clock") == "local":
            self._resolve_local(record, texts)
        self._resolve_asset(record, texts)
        return record

    def _site_rule_for(self, record, naive):
        site = None
        for field, ftype in self.fields:
            if ftype.rstrip("?") == "site" and record.get(field):
                site = record[field]
                break
        if site is None:
            asset = self._asset_id(record, None, naive)
            if asset is None:
                raise BuildError("no site for a local time in %s" % self.file)
            noon = dt.datetime.combine(naive.date(), dt.time(12, 0))
            site = self.context.asset_site_at(asset, noon)
            if site is None:
                raise BuildError("no site of %s at %s" % (asset, noon))
        return self.standard.sites[site]["rule"]

    def _resolve_local(self, record, texts):
        for field, ftype in self.fields:
            base = ftype.rstrip("?")
            if base != "ts" or record.get(field) is not None or texts[field] is None:
                continue
            if self.is_empty(texts[field], ftype.endswith("?")):
                continue
            naive = self._local_parts(texts[field])
            rule = self._site_rule_for(record, naive)
            record[field] = local_to_utc(rule, naive)

    def _reference_instant(self, record):
        for field, ftype in self.fields:
            if ftype.rstrip("?") == "ts" and record.get(field) is not None:
                return record[field]
        return None

    def _asset_id(self, record, field, fallback_moment=None):
        mode = self.dims.get("asset_ref", "id")
        if field is None:
            field = next((f for f, t in self.fields if t.rstrip("?") == "asset"), None)
            if field is None:
                return None
        raw = record.get(field)
        if raw is None:
            return None
        if mode == "id":
            return raw
        if mode == "serial":
            return self.context.asset_of_serial(raw)
        moment = self._reference_instant(record) or fallback_moment
        return self.context.asset_of_tag(self.profiles.tag_system(self.file), raw, moment)

    def _resolve_asset(self, record, texts):
        for field, ftype in self.fields:
            if ftype.rstrip("?") != "asset" or record.get(field) is None:
                continue
            resolved = self._asset_id(record, field)
            if resolved is None:
                raise BuildError("unresolved asset reference %r in %s"
                                 % (record[field], self.file))
            record[field] = resolved


def convert_to_canonical(quantity: str, unit: str, value: Fraction) -> Fraction:
    if quantity == "vib":
        if unit == "mm_s":
            return value
        if unit == "in_s":
            return value * Fraction("25.4")
        if unit == "um_s":
            return value / 1000
    if quantity == "temp":
        if unit == "c":
            return value
        if unit == "f":
            return (value - 32) / Fraction("1.8")
        if unit == "k":
            return value - Fraction("273.15")
    if quantity == "prs":
        if unit == "bar":
            return value
        if unit == "kpa":
            return value / 100
        if unit == "psi":
            return value / Fraction("14.5037738")
    if quantity == "flw":
        if unit == "m3h":
            return value
        if unit == "lps":
            return value * Fraction("3.6")
        if unit == "gpm":
            return value / Fraction("4.402868")
    if quantity == "cur":
        if unit == "a":
            return value
        if unit == "ma":
            return value / 1000
    if quantity == "ppm":
        if unit == "ppm":
            return value
        if unit == "ppb":
            return value / 1000
    if quantity == "hrs":
        if unit == "h":
            return value
        if unit == "min":
            return value / 60
    raise BuildError("no conversion for %s in %s" % (quantity, unit))


# ---------------------------------------------------------------------------
# canonical text and controls
# ---------------------------------------------------------------------------

def canonical_text(value, ftype: str) -> str:
    base = ftype.rstrip("?")
    if value is None:
        return ""
    if base == "ts":
        return fmt_instant(value)
    if base == "date":
        return value.isoformat()
    if base == "bool":
        return "true" if value else "false"
    if base.startswith("q:"):
        return fmt_places(value, int(base.split(":")[2]))
    if base.startswith("n:"):
        return fmt_places(value, int(base.split(":")[1]))
    if base == "int" or base == "acode":
        return str(value)
    return str(value)


def control_field(fields):
    """The control field of a table (FPS-4 2.1)."""
    for wanted in ("q", "n", "int", "ts", "date"):
        for field, ftype in fields[1:]:
            base = ftype.rstrip("?")
            tag = base.split(":")[0]
            if tag == wanted:
                return field, ftype
    return None, None


def control_sum(records, field, ftype):
    base = ftype.rstrip("?")
    total = Fraction(0)
    places = 0
    for record in records:
        value = record.get(field)
        if value is None:
            continue
        if base == "ts":
            total += int((value - dt.datetime(1970, 1, 1)).total_seconds())
        elif base == "date":
            total += (value - EPOCH_DATE).days
        else:
            total += Fraction(value)
    if base.startswith("q:"):
        places = int(base.split(":")[2])
    elif base.startswith("n:"):
        places = int(base.split(":")[1])
    return fmt_places(total, places)


# ---------------------------------------------------------------------------
# reading the estate
# ---------------------------------------------------------------------------

RULES_FILE = "fps4_rules.md"


class Estate:
    """Every source of one input directory, decoded under the standard."""

    def __init__(self, data_dir: str):
        self.dir = data_dir
        self.files = sorted(name for name in os.listdir(data_dir)
                            if os.path.isfile(os.path.join(data_dir, name)))
        self.standard = Standard(self._text(RULES_FILE))
        self.registry_file, self.draft_file = self._profile_registers()
        registry = yaml.safe_load(self._text(self.registry_file))
        draft = yaml.safe_load(self._text(self.draft_file))
        self.profiles = Profiles(registry, draft, self.registry_file)
        self.registry_lines = {self.registry_file: registry_records(registry),
                               self.draft_file: registry_records(draft)}
        self.records = {}
        self.digests = {}
        self.counts = {}
        self._serials = None
        self._tags = None
        self._site_history = None
        self.errata = Errata()
        self._load()

    def _text(self, name: str) -> str:
        with open(os.path.join(self.dir, name), "rb") as handle:
            return handle.read().decode("utf-8")

    def _profile_registers(self):
        """The two profile registers: the sources with no export segments (2.1)."""
        registry = draft = None
        for name in self.files:
            if name in self.standard.tables:
                continue
            role = self.standard.roles.get(name)
            if role == "in_scope" and registry is None:
                registry = name
            elif role == "reference_copy" and draft is None:
                draft = name
        if registry is None or draft is None:
            raise BuildError("the estate lacks an export profile register")
        return registry, draft

    # -- decoding -----------------------------------------------------------
    def _decode_file(self, name: str, use_errata: bool):
        standard = self.standard
        segments = read_segments(os.path.join(self.dir, name), name)
        errata = self.errata if use_errata else None
        tables = {}
        lines = []
        for segment in segments:
            table = segment.table or standard.table_of(name)
            dims = self.profiles.dims(name, segment.seg_id, errata)
            decoder = Decoder(standard, self.profiles, self, name, table, dims)
            records = decoder.decode(segment.rows)
            if len(records) != segment.control_rows:
                raise BuildError("%s#%s: %d records, control says %d"
                                 % (name, segment.seg_id, len(records), segment.control_rows))
            fields = standard.fields[(name, table)]
            field, ftype = control_field(fields)
            if field is not None:
                total = control_sum(records, field, ftype)
                if total != segment.control_sum:
                    raise BuildError("%s#%s: control sum %s, computed %s"
                                     % (name, segment.seg_id, segment.control_sum, total))
            for record in records:
                lines.append("|".join(canonical_text(record.get(f), t) for f, t in fields))
            tables.setdefault(table, []).extend(records)
        self.digests[name] = hashlib.sha256(
            ("\n".join(lines) + "\n").encode("utf-8")).hexdigest()
        self.counts[name] = sum(len(rows) for rows in tables.values())
        if use_errata:
            self._apply_errata(name, tables)
        return tables

    def _apply_errata(self, name: str, tables):
        index = self.errata.index().get(name)
        if not index:
            return
        for table, records in tables.items():
            fields = dict(self.standard.fields[(name, table)])
            rid_field = self.standard.fields[(name, table)][0][0]
            for record in records:
                changes = index.get(record.get(rid_field))
                if not changes:
                    continue
                for field, value in changes.items():
                    if field not in fields:
                        continue
                    record[field] = parse_canonical(value, fields[field], self.standard)

    def _load(self):
        for name in (self.registry_file, self.draft_file):
            lines = self.registry_lines[name]
            self.digests[name] = hashlib.sha256(
                ("\n".join(lines) + "\n").encode("utf-8")).hexdigest()
            self.counts[name] = len(lines)
        self.errata_source = self.only_file("erratum")
        feed = self._decode_file(self.errata_source, False)
        self.records[self.errata_source] = feed
        freeze = self.standard.freeze
        for order, record in enumerate(feed["erratum"]):
            if record["status"] != "approved" or record["approved_at"] > freeze:
                continue
            self.errata.add(record["target_file"], record["target_rid"],
                            record["field"], record["value"], record["approved_at"], order)
        self.asset_source = self.only_file("asset_event")
        self.tag_source = self.only_file("tag")
        done = {self.registry_file, self.draft_file, self.errata_source}
        order = [self.asset_source, self.tag_source]
        order += [name for name in self.files if name not in done and name not in order]
        for name in order:
            self.records[name] = self._decode_file(name, True)
            if name == self.asset_source:
                self._build_assets()

    # -- asset and tag resolution -------------------------------------------
    def _build_assets(self):
        events = self.records[self.asset_source]["asset_event"]
        self._serials = {}
        history = {}
        for order, record in enumerate(events):
            asset = record["asset"]
            history.setdefault(asset, []).append((record["at"], order, record))
        for asset, rows in history.items():
            rows.sort(key=lambda item: (item[0], item[1]))
            for _at, _order, record in rows:
                if record["kind"] in ("baseline", "commission") and record["serial"]:
                    self._serials.setdefault(record["serial"], asset)
        self._site_history = history

    def asset_of_serial(self, serial: str):
        if self._serials is None:
            raise BuildError("serials are not known yet")
        return self._serials.get(serial)

    def asset_site_at(self, asset: str, moment: dt.datetime):
        rows = self._site_history.get(asset)
        if not rows:
            return None
        site = None
        for at, _order, record in rows:
            if at > moment:
                break
            if record["site"]:
                site = record["site"]
        if site is None:
            for _at, _order, record in rows:
                if record["site"]:
                    return record["site"]
        return site

    def _build_tags(self):
        self._tags = {}
        for record in self.records[self.tag_source]["tag"]:
            key = (record["system"], record["tag"])
            self._tags.setdefault(key, []).append(record)
        for rows in self._tags.values():
            rows.sort(key=lambda r: r["valid_from"])

    def asset_of_tag(self, system: str, tag: str, moment: dt.datetime):
        if self._tags is None:
            if self.tag_source not in self.records:
                raise BuildError("tags are not known yet")
            self._build_tags()
        rows = self._tags.get((system, tag))
        if not rows or moment is None:
            return None
        for record in rows:
            if record["valid_from"] <= moment and (
                    record["valid_to"] is None or record["valid_to"] > moment):
                return record["asset"]
        return None

    def table(self, name: str, table: str = None):
        tables = self.records.get(name)
        if tables is None:
            raise BuildError("source %r was not read" % name)
        if table is None:
            table = self.standard.table_of(name)
        return tables.get(table, [])

    # -- finding sources by their table and role ----------------------------
    def files_with(self, table: str, role: str = None):
        """The files of the estate carrying `table`, in name order."""
        found = []
        for name in self.files:
            if (name, table) not in self.standard.fields:
                continue
            if role is not None and self.standard.roles.get(name) != role:
                continue
            found.append(name)
        return found

    def only_file(self, table: str, role: str = None):
        found = self.files_with(table, role)
        if len(found) != 1:
            raise BuildError("expected one %s source, found %r" % (table, found))
        return found[0]

    def rows_of(self, table: str, role: str = None):
        """Every record of `table` over the estate, file by file in name order."""
        rows = []
        for name in self.files_with(table, role):
            rows.extend(self.table(name, table))
        return rows


def parse_canonical(text, ftype: str, standard: Standard):
    """Reads canonical text (FPS-4 2.4) back into a value."""
    base = ftype.rstrip("?")
    if text is None or text == "":
        return None
    if base == "ts":
        return parse_instant_z(text)
    if base == "date":
        return dt.date.fromisoformat(text)
    if base == "bool":
        if text not in ("true", "false"):
            raise BuildError("unreadable canonical flag %r" % text)
        return text == "true"
    if base.startswith("q:"):
        return quantize(Fraction(text), int(base.split(":")[2]))
    if base.startswith("n:"):
        return quantize(Fraction(text), int(base.split(":")[1]))
    if base in ("int", "acode"):
        return int(text)
    if base.startswith("code:"):
        if text not in standard.vocab[base.split(":", 1)[1]]:
            raise BuildError("canonical code %r unknown" % text)
        return text
    return text


# ---------------------------------------------------------------------------
# phase 1
# ---------------------------------------------------------------------------

CHANNEL_OF_FIELD = {"vib": "vib", "tmp": "temp", "prs": "prs", "flw": "flw", "cur": "cur"}
CHANNEL_PLACES = {"vib": 3, "temp": 2, "prs": 3, "flw": 2, "cur": 2}
CM_FIELDS = ("vib", "tmp")
HIST_FIELDS = ("prs", "flw", "cur")
SERVICE_KINDS = ("lubrication", "seal", "bearing", "impeller", "overhaul")
MAINTENANCE_KINDS = ("overhaul", "impeller")


def _upper_bound(sorted_values, value):
    low, high = 0, len(sorted_values)
    while low < high:
        middle = (low + high) // 2
        if sorted_values[middle] <= value:
            low = middle + 1
        else:
            high = middle
    return low


class AssetTimeline:
    """The replayed asset change log of one asset (FPS-4 3.1)."""

    def __init__(self, events):
        self.events = events
        self.instants = []
        self.states = []
        self.first_site = next((r["site"] for r in events if r["site"]), None)
        state = self.initial()
        for record in events:
            state = dict(state)
            kind = record["kind"]
            if kind in ("baseline", "commission"):
                if record["site"]:
                    state["site"] = record["site"]
                if record["setpoint"] is not None:
                    state["setpoint"] = record["setpoint"]
                if record["criticality"]:
                    state["criticality"] = record["criticality"]
                state["active"] = True
                state["decommissioned_at"] = None
            elif kind == "relocate":
                if record["site"]:
                    state["site"] = record["site"]
            elif kind == "decommission":
                state["active"] = False
                state["decommissioned_at"] = record["at"]
            elif kind == "reinstate":
                state["active"] = True
                state["decommissioned_at"] = None
            elif kind == "setpoint":
                if record["setpoint"] is not None:
                    state["setpoint"] = record["setpoint"]
            elif kind == "criticality":
                if record["criticality"]:
                    state["criticality"] = record["criticality"]
            self.instants.append(record["at"])
            self.states.append(state)

    def initial(self):
        return {"site": self.first_site, "setpoint": None, "criticality": None,
                "active": False, "decommissioned_at": None}

    def state_at(self, moment):
        index = _upper_bound(self.instants, moment) - 1
        return self.initial() if index < 0 else self.states[index]

    def final(self):
        return self.states[-1] if self.states else self.initial()


class Phase1:
    """Builds the phase 1 tables of one estate."""

    def __init__(self, estate: Estate):
        self.estate = estate
        self.standard = estate.standard
        self.freeze = estate.standard.freeze
        self.window = self._window_days()
        self.parameters = self._parameters()
        self.holdout = sorted(self.parameters.get("holdout_assets", "").split())
        self.timelines = self._timelines()
        self.assets = sorted(self.timelines)
        self.rated_flow = self._rated_flow()
        self.asset_registry = self._asset_registry()
        self.site_days = self._site_days()
        self._prepare_availability()
        self.sensor_daily = self._sensor_daily()
        self.failure_events = self._failure_events()
        self.maintenance_log = self._maintenance_log()

    # -- settings -----------------------------------------------------------
    def _window_days(self):
        day = self.standard.window_start
        days = []
        while day <= self.standard.window_end:
            days.append(day)
            day += dt.timedelta(days=1)
        return days

    def _parameters(self):
        chosen = {}
        for order, record in enumerate(self.estate.rows_of("param")):
            if record["status"] != "active" or record["set_at"] > self.freeze:
                continue
            key = (record["rev"], order)
            held = chosen.get(record["name"])
            if held is None or key >= held[0]:
                chosen[record["name"]] = (key, record["value"])
        return {name: value for name, (_key, value) in chosen.items()}

    # -- assets -------------------------------------------------------------
    def _timelines(self):
        grouped = {}
        for order, record in enumerate(self.estate.rows_of("asset_event")):
            if record["at"] > self.freeze:
                continue
            grouped.setdefault(record["asset"], []).append((record["at"], order, record))
        timelines = {}
        for asset, rows in grouped.items():
            rows.sort(key=lambda item: (item[0], item[1]))
            events = [record for _at, _order, record in rows]
            if not any(r["kind"] in ("baseline", "commission") for r in events):
                continue
            timelines[asset] = AssetTimeline(events)
        return timelines

    def site_at(self, asset: str, moment: dt.datetime):
        timeline = self.timelines.get(asset)
        if timeline is None:
            return None
        return timeline.state_at(moment)["site"]

    def site_rule(self, site: str) -> str:
        return self.standard.sites[site]["rule"]

    def local_day_of(self, asset: str, moment: dt.datetime):
        site = self.site_at(asset, moment)
        if site is None:
            return None
        return local_date(self.site_rule(site), moment)

    def _rated_flow(self):
        """Accepted best efficiency point flows per asset, in test order."""
        points = {}
        for order, record in enumerate(self.estate.rows_of("perf_point")):
            if not (record["bep"] and record["accepted"]):
                continue
            points.setdefault(record["asset"], []).append(
                (record["tested_at"], order, record["flow"]))
        for rows in points.values():
            rows.sort(key=lambda item: (item[0], item[1]))
        return points

    def rated_flow_at(self, asset: str, moment: dt.datetime):
        rows = self.rated_flow.get(asset)
        if not rows:
            return None
        found = None
        for tested_at, _order, flow in rows:
            if tested_at > moment:
                break
            found = flow
        return found

    def _snapshot_commissioned(self):
        chosen = {}
        limit = self.freeze.date()
        for order, record in enumerate(self.estate.rows_of("asset_snap")):
            if record["as_of"] > limit:
                continue
            key = (record["as_of"], order)
            held = chosen.get(record["asset"])
            if held is None or key >= held[0]:
                chosen[record["asset"]] = (key, record["commissioned"])
        return {asset: value for asset, (_key, value) in chosen.items()}

    def _asset_registry(self):
        snapshot = self._snapshot_commissioned()
        holdout = set(self.holdout)
        rows = []
        for asset in self.assets:
            timeline = self.timelines[asset]
            state = timeline.final()
            commissions = [r for r in timeline.events if r["kind"] == "commission"]
            builds = [r for r in timeline.events if r["kind"] in ("baseline", "commission")]
            latest_build = builds[-1]
            if commissions:
                commissioned = commissions[-1]["at"].date()
            else:
                commissioned = snapshot.get(asset)
            if commissioned is None:
                raise BuildError("no commissioned date for %s" % asset)
            model = latest_build["model"]
            rows.append({
                "asset_id": asset,
                "site": state["site"],
                "model": model,
                "oem": self.standard.models.get(model, ""),
                "serial": latest_build["serial"],
                "commissioned_on": commissioned,
                "decommissioned_at": None if state["active"] else state["decommissioned_at"],
                "criticality": state["criticality"],
                "setpoint_bar": state["setpoint"],
                "rated_flow_m3h": self.rated_flow_at(asset, self.freeze),
                "holdout": asset in holdout,
            })
        return rows

    # -- site days ----------------------------------------------------------
    def _site_days(self):
        shifts = {}
        for order, record in enumerate(self.estate.rows_of("shift")):
            key = (record["site"], record["day"], record["shift"])
            held = shifts.get(key)
            if held is None or (record["rev"], order) >= held[0]:
                shifts[key] = ((record["rev"], order), record["status"])
        ambient = self._ambient()
        rows = []
        for site in sorted(self.standard.sites):
            for day in self.window:
                operating = 0
                for shift in self.standard.vocab["shift_code"]:
                    held = shifts.get((site, day, shift))
                    if held is not None and held[1] == "operating":
                        operating += 1
                rows.append({
                    "site": site,
                    "day": day,
                    "shifts_operating": operating,
                    "operating": operating >= 2,
                    "ambient_c": ambient.get((site, day)),
                })
        return rows

    def _ambient(self):
        checks = {}
        for order, record in enumerate(self.estate.rows_of("ambient_qc")):
            if record["at"] > self.freeze:
                continue
            key = (record["at"], order)
            held = checks.get(record["obs_rid"])
            if held is None or key >= held[0]:
                checks[record["obs_rid"]] = (key, record)
        observed = {}
        present = set()
        sources = [(name, False) for name in self.estate.files_with("ambient", "in_scope")]
        sources += [(name, True)
                    for name in self.estate.files_with("ambient", "reference_copy")]
        for source, mirror in sources:
            for order, record in enumerate(self.estate.table(source)):
                site = record["site"]
                day = local_date(self.site_rule(site), record["at"])
                key = (site, day, record["kind"])
                if mirror and key in present:
                    continue
                if not mirror:
                    present.add(key)
                value = record["temp"]
                check = checks.get(record["rid"])
                if check is not None:
                    outcome = check[1]["outcome"]
                    if outcome == "reject":
                        continue
                    if outcome == "retest" and check[1]["temp"] is not None:
                        value = check[1]["temp"]
                held = observed.get(key)
                if held is None or (record["at"], order) >= held[0]:
                    observed[key] = ((record["at"], order), value)
        by_day = {}
        for (site, day, kind), (_key, value) in observed.items():
            by_day.setdefault((site, day), {})[kind] = value
        ambient = {}
        for key, values in by_day.items():
            low, high = values.get("min"), values.get("max")
            if low is None or high is None:
                continue
            ambient[key] = quantize((low + high) / 2, 2)
        return ambient

    # -- telemetry ----------------------------------------------------------
    def _survivors(self, groups):
        """One row per asset and interval instant: highest seq, later row on a tie."""
        best = {}
        for rows in groups:
            for record in rows:
                key = (record["asset"], record["at"])
                held = best.get(key)
                if held is None or record["seq"] >= held["seq"]:
                    best[key] = record
        return best

    def _condition_rows(self):
        estate = self.estate
        cm = self._survivors([estate.table(name, "cm")
                              for name in estate.files_with("cm", "in_scope")])
        resend = {}
        for record in estate.rows_of("resend"):
            if not record["gapfill"]:
                continue
            key = (record["asset"], record["at"])
            if key in cm:
                continue
            held = resend.get(key)
            if held is None or record["seq"] >= held["seq"]:
                resend[key] = record
        cm.update(resend)
        historians = []
        backfill = []
        for name in estate.files_with("hist", "in_scope"):
            rows = estate.table(name, "hist")
            if "received_at" in dict(self.standard.fields[(name, "hist")]):
                backfill.append([r for r in rows if r["received_at"] <= self.freeze])
            else:
                historians.append(rows)
        hist = self._survivors(historians + backfill)
        return cm, hist

    def _sensor_timelines(self):
        moves = {}
        for order, record in enumerate(self.estate.rows_of("sensor_move")):
            key = (record["asset"], record["channel"])
            moves.setdefault(key, []).append((record["at"], order, record))
        timelines = {}
        for key, rows in moves.items():
            rows.sort(key=lambda item: (item[0], item[1]))
            instants = []
            serials = []
            current = None
            for at, _order, record in rows:
                if record["action"] == "install":
                    current = record["serial"]
                elif record["action"] == "remove" and current == record["serial"]:
                    current = None
                instants.append(at)
                serials.append(current)
            timelines[key] = (instants, serials)
        return timelines

    def _certificates(self):
        pending = {}
        for record in self.estate.rows_of("cert_pending"):
            if record["approved_at"] is None or record["approved_at"] > self.freeze:
                continue
            pending.setdefault(record["cert_no"], record)
        reviews = {}
        for order, record in enumerate(self.estate.rows_of("cert_review")):
            if record["at"] > self.freeze:
                continue
            key = (record["at"], order)
            held = reviews.get(record["cert_no"])
            if held is None or key >= held[0]:
                reviews[record["cert_no"]] = (key, record["outcome"])
        certs = {}
        for order, record in enumerate(self.estate.rows_of("cert")):
            if record["recorded_at"] > self.freeze:
                continue
            review = reviews.get(record["cert_no"])
            if review is not None and review[1] == "revoke":
                continue
            gain, offset = record["gain"], record["offset"]
            effective = record["effective_from"]
            if record["status"] == "see_pending":
                source = pending.get(record["cert_no"])
                if source is None:
                    continue
                gain = source["gain"]
                offset = source["offset"]
                effective = source["effective_from"]
            elif record["status"] != "approved":
                continue
            certs.setdefault(record["serial"], []).append(
                (effective, record["rev"], order, gain, offset))
        for rows in certs.values():
            rows.sort(key=lambda item: (item[0], item[1], item[2]))
        return certs

    def _fault_windows(self):
        windows = {}
        for record in self.estate.rows_of("fault_window"):
            if record["decision"] != "accepted" or record["decided_at"] > self.freeze:
                continue
            windows.setdefault((record["asset"], record["channel"]), []).append(
                (record["start"], record["end"]))
        for rows in windows.values():
            rows.sort()
        return windows

    def _envelopes(self):
        limits = {}
        for order, record in enumerate(self.estate.rows_of("envelope")):
            if record["status"] != "active":
                continue
            limits.setdefault((record["asset"], record["channel"]), []).append(
                (record["effective_from"], order, record["lo"], record["hi"]))
        for rows in limits.values():
            rows.sort(key=lambda item: (item[0], item[1]))
        return limits

    def _active_days(self):
        active = set()
        for asset, timeline in self.timelines.items():
            for day in self.window:
                noon = dt.datetime.combine(day, dt.time(12, 0))
                if timeline.state_at(noon)["active"]:
                    active.add((asset, day))
        return active

    def _sensor_daily(self):
        cm, hist = self._condition_rows()
        sensors = self._sensor_timelines()
        certs = self._certificates()
        faults = self._fault_windows()
        envelopes = self._envelopes()
        active_days = self._active_days()
        daily = {}
        for rows, fields in ((cm, CM_FIELDS), (hist, HIST_FIELDS)):
            for (asset, at), record in rows.items():
                day = self.local_day_of(asset, at)
                if day is None or (asset, day) not in active_days:
                    continue
                for field in fields:
                    raw = record.get(field)
                    if raw is None:
                        continue
                    channel = CHANNEL_OF_FIELD[field]
                    serial = self._serial_at(sensors, asset, channel, at)
                    if serial is None:
                        continue
                    cert = self._cert_at(certs, serial, at)
                    if cert is None:
                        continue
                    gain, offset = cert
                    value = quantize(gain * raw + offset, CHANNEL_PLACES[channel])
                    if self._in_fault(faults, asset, channel, at):
                        continue
                    held = daily.get((asset, day))
                    if held is None:
                        held = {"values": {}, "readings": 0, "quarantined": 0}
                        daily[(asset, day)] = held
                    if self._quarantined(envelopes, asset, channel, at, value):
                        held["quarantined"] += 1
                        continue
                    held["readings"] += 1
                    held["values"].setdefault(channel, []).append(value)
        alarms = self._alarm_counts(active_days)
        empty = {"values": {}, "readings": 0, "quarantined": 0}
        rows = []
        for asset in self.assets:
            for day in self.window:
                if (asset, day) not in active_days:
                    continue
                noon = dt.datetime.combine(day, dt.time(12, 0))
                state = self.timelines[asset].state_at(noon)
                held = daily.get((asset, day), empty)
                values = held["values"]
                vib = values.get("vib")
                rows.append({
                    "asset_id": asset,
                    "day": day,
                    "site": state["site"],
                    "availability": self.availability(asset, day, state["site"]),
                    "vib_mean_mm_s": quantize(mean(vib), 3) if vib else None,
                    "vib_max_mm_s": max(vib) if vib else None,
                    "temp_c": quantize(mean(values["temp"]), 2) if values.get("temp") else None,
                    "pressure_bar": quantize(mean(values["prs"]), 3) if values.get("prs") else None,
                    "flow_m3h": quantize(mean(values["flw"]), 2) if values.get("flw") else None,
                    "current_a": quantize(mean(values["cur"]), 2) if values.get("cur") else None,
                    "setpoint_bar": state["setpoint"],
                    "rated_flow_m3h": self.rated_flow_at(asset, noon),
                    "alarms": alarms.get((asset, day), 0),
                    "readings": held["readings"],
                    "quarantined": held["quarantined"],
                })
        return rows

    @staticmethod
    def _serial_at(sensors, asset, channel, moment):
        held = sensors.get((asset, channel))
        if held is None:
            return None
        instants, serials = held
        index = _upper_bound(instants, moment) - 1
        return None if index < 0 else serials[index]

    @staticmethod
    def _cert_at(certs, serial, moment):
        rows = certs.get(serial)
        if not rows:
            return None
        found = None
        for effective, _rev, _order, gain, offset in rows:
            if effective > moment:
                break
            found = (gain, offset)
        return found

    @staticmethod
    def _in_fault(faults, asset, channel, moment):
        for start, end in faults.get((asset, channel), ()):
            if start > moment:
                break
            if end > moment:
                return True
        return False

    @staticmethod
    def _quarantined(envelopes, asset, channel, moment, value):
        rows = envelopes.get((asset, channel))
        if not rows:
            return False
        found = None
        for effective, _order, low, high in rows:
            if effective > moment:
                break
            found = (low, high)
        if found is None:
            return False
        return value < found[0] or value > found[1]

    # -- availability -------------------------------------------------------
    def _prepare_availability(self):
        self._embargo = {}
        for order, record in enumerate(self.estate.rows_of("embargo")):
            if record["set_at"] > self.freeze:
                continue
            key = (record["asset"], record["month"])
            held = self._embargo.get(key)
            if held is None or (record["rev"], order) >= held[0]:
                self._embargo[key] = ((record["rev"], order), record["flag"])
        self._outages = {}
        for record in self.estate.rows_of("outage"):
            if record["status"] != "logged":
                continue
            self._outages.setdefault(record["asset"], []).append(
                (record["start"], record["end"]))
        windows = {}
        for order, record in enumerate(self.estate.rows_of("standby")):
            held = windows.get(record["rid"])
            if held is None or (record["seq"], order) >= held[0]:
                windows[record["rid"]] = ((record["seq"], order), record)
        self._standby = {}
        for _key, record in windows.values():
            if record["status"] != "confirmed":
                continue
            self._standby.setdefault(record["asset"], []).append(
                (record["start"], record["end"]))
        for rows in list(self._outages.values()) + list(self._standby.values()):
            rows.sort()
        flags = {}
        for record in self.estate.rows_of("kp23_label"):
            flags[(record["asset"], record["day"])] = record["review_hold"]
        self._holds = {key for key, flag in flags.items() if flag}

    def availability(self, asset, day, site):
        held = self._embargo.get((asset, dt.date(day.year, day.month, 1)))
        if held and held[1]:
            return "embargo"
        rule = self.site_rule(site)
        start = local_midnight(rule, day)
        end = local_midnight(rule, day + dt.timedelta(days=1))
        half = dt.timedelta(hours=12)
        if _coverage(self._outages.get(asset, ()), start, end) >= half:
            return "outage"
        if _coverage(self._standby.get(asset, ()), start, end) >= half:
            return "standby"
        if (asset, day) in self._holds:
            return "hold"
        return "ok"

    # -- alarms -------------------------------------------------------------
    def _alarm_dictionary(self):
        table = {}
        for role in ("in_scope", "reference_copy"):
            entries = {}
            for record in self.estate.rows_of("alarm_code", role):
                entries.setdefault((record["oem"], record["code"]), []).append(record)
            table[role] = entries
        return table

    def _firmware(self):
        rollouts = {}
        for order, record in enumerate(self.estate.rows_of("firmware")):
            if record["status"] not in ("done", "rolledback"):
                continue
            rollouts.setdefault(record["asset"], []).append(
                (record["at"], order, record["version"]))
        for rows in rollouts.values():
            rows.sort(key=lambda item: (item[0], item[1]))
        return rollouts

    def _alarm_counts(self, active_days):
        dictionary = self._alarm_dictionary()
        rollouts = self._firmware()
        acks = {}
        for record in self.estate.rows_of("alarm_ack"):
            if record["kind"] not in ("nuisance", "test") or record["acked_at"] > self.freeze:
                continue
            acks.setdefault(record["alarm_rid"], []).append(record["acked_at"])
        shelves = {}
        for record in self.estate.rows_of("shelve"):
            if record["status"] != "active":
                continue
            shelves.setdefault((record["asset"], record["code"]), []).append(
                (record["start"], record["end"]))
        for rows in shelves.values():
            rows.sort()
        oems = {row["asset_id"]: row["oem"] for row in self.asset_registry}
        counts = {}
        for source in self.estate.files_with("alarm", "in_scope"):
            for record in self.estate.table(source, "alarm"):
                asset = record["asset"]
                oem = oems.get(asset)
                if oem is None:
                    continue
                at = record["at"]
                day = self.local_day_of(asset, at)
                if day is None or (asset, day) not in active_days:
                    continue
                major = _major_version(rollouts.get(asset), at)
                alarm_class = _alarm_class(dictionary, oem, record["code"], major)
                if alarm_class not in ("warning", "trip"):
                    continue
                limit = at + dt.timedelta(minutes=15)
                if any(moment <= limit for moment in acks.get(record["rid"], ())):
                    continue
                shelved = False
                for start, end in shelves.get((asset, record["code"]), ()):
                    if start > at:
                        break
                    if end > at:
                        shelved = True
                        break
                if shelved:
                    continue
                counts[(asset, day)] = counts.get((asset, day), 0) + 1
        return counts

    # -- failures and maintenance -------------------------------------------
    def _notifications(self):
        rows = []
        for source in self.estate.files_with("notification", "in_scope"):
            for record in self.estate.table(source, "notification"):
                if record["kind"] == "failure":
                    rows.append(record)
        return rows

    def _decisions(self):
        decided = {}
        for order, record in enumerate(self.estate.rows_of("rca")):
            if record["decided_at"] > self.freeze:
                continue
            decided.setdefault(record["notif_no"], []).append(
                (record["decided_at"], 0, record["rev"], order, record))
        amendments = {}
        for order, record in enumerate(self.estate.rows_of("amendment")):
            held = amendments.get(record["rid"])
            if held is None or (record["seq"], order) >= held[0]:
                amendments[record["rid"]] = ((record["seq"], order), record)
        deferred = {}
        for (seq, order), record in amendments.values():
            if record["status"] != "confirmed":
                continue
            if record["amended_at"] > self.freeze:
                held = deferred.get(record["notif_no"])
                if held is None or (record["amended_at"], order) >= held[0]:
                    deferred[record["notif_no"]] = ((record["amended_at"], order), record)
                continue
            decided.setdefault(record["notif_no"], []).append(
                (record["amended_at"], 1, seq, order, record))
        return decided, deferred

    def _failure_events(self):
        decided, deferred = self._decisions()
        rows = []
        for record in self._notifications():
            notif = record["notif_no"]
            decisions = decided.get(notif, [])
            best = max(decisions, key=lambda item: item[:4]) if decisions else None
            decision = best[4] if best else None
            mode = record["mode"]
            status = "unconfirmed"
            if decision is not None:
                if decision["decision"] in ("confirm", "reclassify"):
                    status = "confirmed"
                if decision["mode"]:
                    mode = decision["mode"]
            pending = deferred.get(notif)
            pending_record = pending[1] if pending else None
            reclassified = (pending_record is not None
                            and pending_record["decision"] == "reclassify")
            rows.append({
                "event_id": notif,
                "asset_id": record["asset"],
                "failed_at": record["failed_at"],
                "failed_day": self.local_day_of(record["asset"], record["failed_at"]),
                "status": status,
                "mode": mode,
                "decided_at": best[0] if best else None,
                "pending_decision": pending_record["decision"] if pending_record else None,
                "pending_mode": pending_record["mode"] if reclassified else None,
                "pending_at": pending_record["amended_at"] if pending_record else None,
            })
        rows.sort(key=lambda row: row["event_id"])
        return rows

    def _work_orders(self):
        orders = {}
        for source in self.estate.files_with("work_order", "in_scope"):
            for record in self.estate.table(source, "work_order"):
                orders.setdefault(record["wo_no"], dict(record))
        revisions = {}
        for order, record in enumerate(self.estate.rows_of("wo_rev")):
            if record["revised_at"] > self.freeze:
                continue
            key = (record["rev"], record["revised_at"], order)
            held = revisions.get(record["wo_no"])
            if held is None or key >= held[0]:
                revisions[record["wo_no"]] = (key, record)
        for wo_no, (_key, revision) in revisions.items():
            order = orders.get(wo_no)
            if order is None:
                continue
            order["status"] = revision["status"]
            order["closed_at"] = revision["closed_at"]
        mirror = {}
        for record in self.estate.rows_of("work_order", "reference_copy"):
            mirror.setdefault(record["wo_no"], record)
        limit = dt.datetime(2025, 3, 1)
        for wo_no, order in orders.items():
            if order["closed_at"] is None and order["opened_at"] < limit:
                source = mirror.get(wo_no)
                if source is not None:
                    order["closed_at"] = source["closed_at"]
        bookings = {}
        for record in self.estate.rows_of("labour"):
            held = bookings.get(record["wo_no"])
            if held is None or record["end"] > held:
                bookings[record["wo_no"]] = record["end"]
        return orders, bookings

    def _maintenance_log(self):
        orders, bookings = self._work_orders()
        rows = []
        for wo_no in sorted(orders):
            order = orders[wo_no]
            if order["status"] != "completed":
                continue
            moment = bookings.get(wo_no, order["closed_at"])
            if moment is None or moment > self.freeze:
                continue
            day = self.local_day_of(order["asset"], moment)
            if day is None:
                continue
            rows.append({
                "asset_id": order["asset"],
                "event_at": moment,
                "event_day": day,
                "kind": order["kind"],
                "value": None,
                "ref": wo_no,
            })
        checks = {}
        for order, record in enumerate(self.estate.rows_of("oil_qc")):
            if record["at"] > self.freeze:
                continue
            key = (record["at"], order)
            held = checks.get(record["sample_no"])
            if held is None or key >= held[0]:
                checks[record["sample_no"]] = (key, record)
        for record in self.estate.rows_of("oil"):
            if record["status"] != "valid" or record["sampled_at"] > self.freeze:
                continue
            iron = record["iron"]
            check = checks.get(record["sample_no"])
            if check is not None:
                outcome = check[1]["outcome"]
                if outcome == "reject":
                    continue
                if outcome == "retest" and check[1]["iron"] is not None:
                    iron = check[1]["iron"]
            day = self.local_day_of(record["asset"], record["sampled_at"])
            if day is None:
                continue
            rows.append({
                "asset_id": record["asset"],
                "event_at": record["sampled_at"],
                "event_day": day,
                "kind": "oil",
                "value": int(iron),
                "ref": record["sample_no"],
            })
        rows.sort(key=lambda row: (row["asset_id"], row["event_at"], row["ref"]))
        return rows

    # -- run parameters -----------------------------------------------------
    def run_parameters(self):
        sources = []
        for name in self.estate.files:
            role = self.standard.roles.get(name)
            if role is None:
                raise BuildError("the source register does not list %r" % name)
            sources.append({
                "file": name,
                "role": role,
                "records": self.estate.counts[name],
                "digest": self.estate.digests[name],
            })
        parameters = {name: value for name, value in self.parameters.items()
                      if name != "holdout_assets"}
        return {
            "run_id": "KP-24",
            "freeze": fmt_instant(self.freeze),
            "telemetry_window": [fmt_date(self.window[0]), fmt_date(self.window[-1])],
            "parameters": parameters,
            "holdout_assets": list(self.holdout),
            "regions": {code: self.standard.sites[code]["region"]
                        for code in sorted(self.standard.sites)},
            "sources": sources,
        }


def _coverage(windows, start, end):
    """Length of the union of `windows` inside [start, end)."""
    pieces = []
    for low, high in windows:
        if high <= start or low >= end:
            continue
        pieces.append((max(low, start), min(high, end)))
    pieces.sort()
    total = dt.timedelta(0)
    current_start = current_end = None
    for low, high in pieces:
        if current_end is None or low > current_end:
            if current_end is not None:
                total += current_end - current_start
            current_start, current_end = low, high
        elif high > current_end:
            current_end = high
    if current_end is not None:
        total += current_end - current_start
    return total


def _major_version(rollouts, moment):
    version = "1.0.0"
    if rollouts:
        for at, _order, text in rollouts:
            if at > moment:
                break
            version = text
    return int(version.split(".")[0])


def _alarm_class(dictionary, oem, code, major):
    rows = dictionary["in_scope"].get((oem, code))
    if rows is None:
        rows = dictionary["reference_copy"].get((oem, code))
    if not rows:
        return None
    best = None
    for record in rows:
        if record["min_fw"] > major:
            continue
        if best is None or record["min_fw"] > best["min_fw"]:
            best = record
    return best["class"] if best else None



# ---------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------

ASSET_REGISTRY_COLUMNS = ["asset_id", "site", "model", "oem", "serial", "commissioned_on",
                          "decommissioned_at", "criticality", "setpoint_bar",
                          "rated_flow_m3h", "holdout"]
SENSOR_DAILY_COLUMNS = ["asset_id", "day", "site", "availability", "vib_mean_mm_s",
                        "vib_max_mm_s", "temp_c", "pressure_bar", "flow_m3h", "current_a",
                        "setpoint_bar", "rated_flow_m3h", "alarms", "readings",
                        "quarantined"]
FAILURE_EVENT_COLUMNS = ["event_id", "asset_id", "failed_at", "failed_day", "status",
                         "mode", "decided_at", "pending_decision", "pending_mode",
                         "pending_at"]
MAINTENANCE_COLUMNS = ["asset_id", "event_at", "event_day", "kind", "value", "ref"]
SITE_DAY_COLUMNS = ["site", "day", "shifts_operating", "operating", "ambient_c"]

CSV_PLACES = {"setpoint_bar": 3, "rated_flow_m3h": 2, "vib_mean_mm_s": 3,
              "vib_max_mm_s": 3, "temp_c": 2, "pressure_bar": 3, "flow_m3h": 2,
              "current_a": 2, "ambient_c": 2}


def csv_cell(column, value):
    if value is None:
        return ""
    if column in CSV_PLACES:
        return fmt_places(value, CSV_PLACES[column])
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dt.datetime):
        return fmt_instant(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value)


def write_csv(path, columns, rows):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([csv_cell(column, row.get(column)) for column in columns])
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(buffer.getvalue())


def write_json(path, document):
    text = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text + "\n")


# ---------------------------------------------------------------------------
# upstream files (phases 2 and 3)
# ---------------------------------------------------------------------------

FEATURES = ["vib_mean_7d", "vib_max_7d", "temp_rise_7d", "pressure_dev_3d",
            "flow_ratio_7d", "current_7d", "days_since_service", "age_days",
            "iron_ppm", "alarms_7d"]
INTEGER_FEATURES = {"days_since_service", "age_days", "iron_ppm", "alarms_7d"}
SPLITS = ["train", "val", "test"]
EXCLUSION_REASONS = ["non_operating", "embargo", "outage", "standby", "hold",
                     "low_coverage", "blackout", "maintenance", "purge"]


def _number_or_none(value):
    return Fraction(value) if value else None


def read_csv_rows(path, columns):
    with open(path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header != columns:
            raise BuildError("%s does not carry the contract header" % path)
        return [dict(zip(columns, row)) for row in reader]


class Upstream:
    """The phase 1 (and phase 2) files a later stage reads."""

    def __init__(self, p1_dir, p2_dir=None):
        require_directory(p1_dir)
        require_files(p1_dir, P1_FILES)
        if p2_dir is not None:
            require_directory(p2_dir)
            require_files(p2_dir, P2_FILES)
        self.bytes = {}
        for name in P1_FILES:
            self.bytes["p1/" + name] = _read_bytes(os.path.join(p1_dir, name))
        if p2_dir is not None:
            for name in P2_FILES:
                self.bytes["p2/" + name] = _read_bytes(os.path.join(p2_dir, name))
        self.assets = read_csv_rows(os.path.join(p1_dir, "asset_registry.csv"),
                                    ASSET_REGISTRY_COLUMNS)
        self.sensor = read_csv_rows(os.path.join(p1_dir, "sensor_daily.csv"),
                                    SENSOR_DAILY_COLUMNS)
        self.failures = read_csv_rows(os.path.join(p1_dir, "failure_events.csv"),
                                      FAILURE_EVENT_COLUMNS)
        self.maintenance = read_csv_rows(os.path.join(p1_dir, "maintenance_log.csv"),
                                         MAINTENANCE_COLUMNS)
        self.sites = read_csv_rows(os.path.join(p1_dir, "site_days.csv"),
                                   SITE_DAY_COLUMNS)
        self.run = json.loads(self.bytes["p1/run_parameters.json"].decode("utf-8"))
        self.phase2 = {}
        if p2_dir is not None:
            for name in P2_FILES:
                self.phase2[name] = json.loads(
                    self.bytes["p2/" + name].decode("utf-8"))
        self.controls = self._controls()

    # -- lineage ------------------------------------------------------------
    @property
    def digest(self):
        running = hashlib.sha256()
        for label in sorted(self.bytes):
            running.update(label.encode("utf-8"))
            running.update(b"\n")
            running.update(hashlib.sha256(self.bytes[label]).hexdigest().encode("utf-8"))
            running.update(b"\n")
        return running.hexdigest()

    def file_digests(self):
        return {label: hashlib.sha256(raw).hexdigest()
                for label, raw in self.bytes.items()}

    def _controls(self):
        controls = {}
        controls["p1/asset_registry.csv"] = _control(
            self.assets,
            sum(Fraction(row["rated_flow_m3h"]) for row in self.assets
                if row["rated_flow_m3h"]),
            lambda row: row["asset_id"], 2)
        controls["p1/sensor_daily.csv"] = _control(
            self.sensor, sum(int(row["readings"]) for row in self.sensor),
            lambda row: "%s|%s" % (row["asset_id"], row["day"]))
        controls["p1/failure_events.csv"] = _control(
            self.failures,
            sum(1 for row in self.failures if row["status"] == "confirmed"),
            lambda row: row["event_id"])
        controls["p1/maintenance_log.csv"] = _control(
            self.maintenance,
            sum(int(row["value"]) for row in self.maintenance if row["value"]),
            lambda row: row["ref"])
        controls["p1/site_days.csv"] = _control(
            self.sites, sum(int(row["shifts_operating"]) for row in self.sites),
            lambda row: "%s|%s" % (row["site"], row["day"]))
        sources = self.run["sources"]
        controls["p1/run_parameters.json"] = _control(
            sources, sum(source["records"] for source in sources),
            lambda source: source["file"])
        for name, document in self.phase2.items():
            controls["p2/" + name] = self._phase2_control(name, document)
        return controls

    @staticmethod
    def _phase2_control(name, document):
        if name in ("label_table.json", "feature_matrix.json"):
            rows = document["rows"]
            key = "label" if name == "label_table.json" else "alarms_7d"
            total = sum(int(row[key]) for row in rows if row.get(key) is not None)
            return _control(rows, total,
                            lambda row: "%s|%s" % (row["asset_id"], row["day"]))
        if name in ("scaler_stats.json", "bin_edges.json"):
            features = document["features"]
            names = sorted(features)
            if name == "scaler_stats.json":
                total = sum(features[f]["n"] for f in names)
            else:
                total = sum(len(features[f]) for f in names)
            return {"rows": len(names), "total": str(total),
                    "last_key": names[-1] if names else ""}
        if name == "class_balance.json":
            splits = document["splits"]
            names = sorted(splits)
            total = sum(splits[s]["rows"] for s in names)
            return {"rows": len(names), "total": str(total),
                    "last_key": names[-1] if names else ""}
        if name == "quarantine_summary.json":
            sites = document["sites"]
            names = sorted(sites)
            total = sum(sites[s]["samples_kept"] for s in names)
            return {"rows": len(names), "total": str(total),
                    "last_key": names[-1] if names else ""}
        raise BuildError("no control for %r" % name)

    def lineage(self):
        return {"upstream_digest": self.digest, "upstream_controls": self.controls}

    # -- typed views --------------------------------------------------------
    def parameters(self):
        return self.run["parameters"]

    def number(self, name):
        return Fraction(self.run["parameters"][name])

    def integer(self, name):
        return int(self.run["parameters"][name])

    def day_param(self, name):
        return dt.date.fromisoformat(self.run["parameters"][name])

    def holdout(self):
        return set(self.run["holdout_assets"])

    def regions(self):
        return dict(self.run["regions"])


def _read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def _control(rows, total, key, places=0):
    return {"rows": len(rows),
            "total": fmt_places(Fraction(total), places),
            "last_key": key(rows[-1]) if rows else ""}


# ---------------------------------------------------------------------------
# phase 2
# ---------------------------------------------------------------------------

class Phase2:
    """Builds the samples, features and fitted statistics (FPS-4 8 to 10)."""

    def __init__(self, upstream: Upstream):
        self.up = upstream
        self.sample_start = upstream.day_param("sample_start")
        self.sample_end = upstream.day_param("sample_end")
        self.train_end = upstream.day_param("train_end")
        self.val_end = upstream.day_param("val_end")
        self.horizon = upstream.integer("horizon_days")
        self.blackout = upstream.integer("blackout_days")
        self.min_readings = upstream.integer("min_readings")
        self.iron_lookback = upstream.integer("iron_lookback_days")
        self.holdout = upstream.holdout()
        self._index()
        self.samples, self.excluded = self._candidates()
        self.features = self._feature_rows()
        self.scaler = self._scaler()
        self.balance = self._class_balance()
        self.edges = self._bin_edges()

    # -- indexes ------------------------------------------------------------
    def _index(self):
        self.assets = {}
        for row in self.up.assets:
            self.assets[row["asset_id"]] = {
                "commissioned_on": dt.date.fromisoformat(row["commissioned_on"]),
                "criticality": row["criticality"],
                "site": row["site"],
            }
        self.days = {}
        for row in self.up.sensor:
            day = dt.date.fromisoformat(row["day"])
            self.days.setdefault(row["asset_id"], {})[day] = {
                "day": day,
                "site": row["site"],
                "availability": row["availability"],
                "vib_mean": _number_or_none(row["vib_mean_mm_s"]),
                "vib_max": _number_or_none(row["vib_max_mm_s"]),
                "temp": _number_or_none(row["temp_c"]),
                "pressure": _number_or_none(row["pressure_bar"]),
                "flow": _number_or_none(row["flow_m3h"]),
                "current": _number_or_none(row["current_a"]),
                "setpoint": _number_or_none(row["setpoint_bar"]),
                "rated_flow": _number_or_none(row["rated_flow_m3h"]),
                "alarms": int(row["alarms"]),
                "readings": int(row["readings"]),
                "quarantined": int(row["quarantined"]),
            }
        self.site_days = {}
        for row in self.up.sites:
            key = (row["site"], dt.date.fromisoformat(row["day"]))
            self.site_days[key] = {
                "operating": row["operating"] == "true",
                "ambient": _number_or_none(row["ambient_c"]),
            }
        self.all_sites = sorted({site for site, _day in self.site_days})
        self.failure_days = {}
        for row in self.up.failures:
            if row["status"] != "confirmed" or not row["failed_day"]:
                continue
            self.failure_days.setdefault(row["asset_id"], set()).add(
                dt.date.fromisoformat(row["failed_day"]))
        self.failure_days = {asset: sorted(days)
                             for asset, days in self.failure_days.items()}
        self.service_days = {}
        self.block_days = {}
        self.oil = {}
        for row in self.up.maintenance:
            asset = row["asset_id"]
            day = dt.date.fromisoformat(row["event_day"])
            if row["kind"] == "oil":
                self.oil.setdefault(asset, []).append(
                    (parse_instant_z(row["event_at"]), day, int(row["value"])))
                continue
            if row["kind"] in SERVICE_KINDS:
                self.service_days.setdefault(asset, []).append(day)
            if row["kind"] in MAINTENANCE_KINDS:
                self.block_days.setdefault(asset, set()).add(day)
        for rows in self.service_days.values():
            rows.sort()
        for rows in self.oil.values():
            rows.sort()

    # -- samples ------------------------------------------------------------
    def _exclusion(self, asset, row):
        day = row["day"]
        site_day = self.site_days.get((row["site"], day))
        if site_day is None or not site_day["operating"]:
            return "non_operating"
        if row["availability"] != "ok":
            return row["availability"]
        if row["readings"] < self.min_readings:
            return "low_coverage"
        for failed in self.failure_days.get(asset, ()):
            if failed <= day and (day - failed).days < self.blackout:
                return "blackout"
        blocked = self.block_days.get(asset)
        if blocked and (day in blocked or day - dt.timedelta(days=1) in blocked):
            return "maintenance"
        if asset not in self.holdout and (
                self.train_end - dt.timedelta(days=self.horizon) < day <= self.train_end):
            return "purge"
        return None

    def _split(self, asset, day):
        if asset in self.holdout:
            return "test"
        if day <= self.train_end:
            return "train"
        if day <= self.val_end:
            return "val"
        return "test"

    def _label(self, asset, day):
        for failed in self.failure_days.get(asset, ()):
            if day < failed <= day + dt.timedelta(days=self.horizon):
                return 1
        return 0

    def _candidates(self):
        samples = []
        excluded = {}
        for row in self.up.sensor:
            asset = row["asset_id"]
            day = dt.date.fromisoformat(row["day"])
            if not self.sample_start <= day <= self.sample_end:
                continue
            daily = self.days[asset][day]
            reason = self._exclusion(asset, daily)
            if reason is not None:
                excluded.setdefault(daily["site"], {})
                excluded[daily["site"]][reason] = \
                    excluded[daily["site"]].get(reason, 0) + 1
                continue
            samples.append({
                "asset_id": asset,
                "day": day,
                "site": daily["site"],
                "split": self._split(asset, day),
                "label": self._label(asset, day),
            })
        samples.sort(key=lambda sample: (sample["asset_id"], sample["day"]))
        return samples, excluded

    # -- features -----------------------------------------------------------
    def _window(self, asset, day, length):
        days = self.days.get(asset, {})
        rows = []
        for back in range(length):
            row = days.get(day - dt.timedelta(days=back))
            if row is not None:
                rows.append(row)
        return rows

    def _feature_values(self, asset, day):
        week = self._window(asset, day, 7)
        three = self._window(asset, day, 3)
        values = {}
        vib_means = [row["vib_mean"] for row in week if row["vib_mean"] is not None]
        values["vib_mean_7d"] = mean(vib_means) if len(vib_means) >= 4 else None
        vib_maxima = [row["vib_max"] for row in week if row["vib_max"] is not None]
        values["vib_max_7d"] = max(vib_maxima) if len(vib_maxima) >= 4 else None
        rises = []
        for row in week:
            site_day = self.site_days.get((row["site"], row["day"]))
            ambient = site_day["ambient"] if site_day else None
            if row["temp"] is not None and ambient is not None:
                rises.append(row["temp"] - ambient)
        values["temp_rise_7d"] = mean(rises) if len(rises) >= 4 else None
        deviations = [row["pressure"] - row["setpoint"] for row in three
                      if row["pressure"] is not None and row["setpoint"] is not None]
        values["pressure_dev_3d"] = mean(deviations) if len(deviations) >= 2 else None
        ratios = [row["flow"] / row["rated_flow"] for row in week
                  if row["flow"] is not None and row["rated_flow"] is not None
                  and row["rated_flow"] > 0]
        values["flow_ratio_7d"] = mean(ratios) if len(ratios) >= 4 else None
        currents = [row["current"] for row in week if row["current"] is not None]
        values["current_7d"] = mean(currents) if len(currents) >= 4 else None
        for name in ("vib_mean_7d", "vib_max_7d", "temp_rise_7d", "pressure_dev_3d",
                     "flow_ratio_7d", "current_7d"):
            if values[name] is not None:
                values[name] = quantize(values[name], 4)
        service = None
        for service_day in self.service_days.get(asset, ()):
            if service_day <= day:
                service = service_day
        values["days_since_service"] = None if service is None else (day - service).days
        values["age_days"] = (day - self.assets[asset]["commissioned_on"]).days
        iron = None
        for _at, oil_day, value in self.oil.get(asset, ()):
            if oil_day <= day and (day - oil_day).days < self.iron_lookback:
                iron = value
        values["iron_ppm"] = iron
        values["alarms_7d"] = sum(row["alarms"] for row in week)
        return values

    def _feature_rows(self):
        rows = []
        for sample in self.samples:
            values = self._feature_values(sample["asset_id"], sample["day"])
            rows.append(values)
        return rows

    # -- statistics ---------------------------------------------------------
    def _training_values(self, name):
        values = []
        for sample, features in zip(self.samples, self.features):
            if sample["split"] != "train" or features[name] is None:
                continue
            values.append(Fraction(features[name]))
        return values

    def _scaler(self):
        stats = {}
        for name in FEATURES:
            values = self._training_values(name)
            count = len(values)
            if count < 2:
                stats[name] = {"n": count, "mean": None, "std": None}
                continue
            average = mean(values)
            variance = sum((value - average) ** 2 for value in values) / (count - 1)
            stats[name] = {
                "n": count,
                "mean": fmt_places(average, 6),
                "std": fmt_places(_sqrt_fraction(variance), 6),
            }
        return stats

    def _class_balance(self):
        splits = {}
        for name in SPLITS:
            rows = [s for s in self.samples if s["split"] == name]
            positives = sum(s["label"] for s in rows)
            splits[name] = {
                "rows": len(rows),
                "positives": positives,
                "negatives": len(rows) - positives,
                "prevalence": fmt_places(
                    Fraction(positives, len(rows)) if rows else Fraction(0), 6),
            }
        train = splits["train"]
        weights = {}
        for side, count in (("positive", train["positives"]), ("negative", train["negatives"])):
            if count:
                weights[side] = fmt_places(Fraction(train["rows"], 2 * count), 6)
            else:
                weights[side] = fmt_places(Fraction(0), 6)
        return {"splits": splits, "class_weights": weights}

    def _bin_edges(self):
        edges = {}
        for name in FEATURES:
            values = sorted(self._training_values(name))
            count = len(values)
            if count < 10:
                edges[name] = []
                continue
            chosen = []
            for k in range(1, 10):
                position = -(-k * count // 10)
                chosen.append(values[position - 1])
            if name in INTEGER_FEATURES:
                edges[name] = [str(int(value)) for value in chosen]
            else:
                edges[name] = [fmt_places(value, 4) for value in chosen]
        return edges

    # -- documents ----------------------------------------------------------
    def label_table(self):
        rows = [{"asset_id": s["asset_id"], "day": fmt_date(s["day"]),
                 "split": s["split"], "label": s["label"]} for s in self.samples]
        return dict(self.up.lineage(), rows=rows)

    def feature_matrix(self):
        rows = []
        for sample, values in zip(self.samples, self.features):
            row = {"asset_id": sample["asset_id"], "day": fmt_date(sample["day"])}
            for name in FEATURES:
                row[name] = feature_cell(name, values[name])
            rows.append(row)
        return dict(self.up.lineage(), features=list(FEATURES), rows=rows)

    def scaler_stats(self):
        return dict(self.up.lineage(), fit_split="train", features=self.scaler)

    def class_balance(self):
        return dict(self.up.lineage(), splits=self.balance["splits"],
                    class_weights=self.balance["class_weights"])

    def quarantine_summary(self):
        quarantined = {site: 0 for site in self.all_sites}
        for row in self.up.sensor:
            site = row["site"]
            quarantined[site] = quarantined.get(site, 0) + int(row["quarantined"])
        kept = {site: 0 for site in self.all_sites}
        for sample in self.samples:
            kept[sample["site"]] = kept.get(sample["site"], 0) + 1
        sites = {}
        for site in sorted(set(self.all_sites) | set(quarantined) | set(kept)
                           | set(self.excluded)):
            reasons = self.excluded.get(site, {})
            sites[site] = {
                "readings_quarantined": quarantined.get(site, 0),
                "samples_kept": kept.get(site, 0),
                "excluded": {reason: reasons.get(reason, 0)
                             for reason in EXCLUSION_REASONS},
            }
        return dict(self.up.lineage(), sites=sites)

    def bin_edges(self):
        return dict(self.up.lineage(), features=self.edges)


def feature_cell(name, value):
    if value is None:
        return None
    if name in INTEGER_FEATURES:
        return int(value)
    return fmt_places(value, 4)


def _sqrt_fraction(value: Fraction) -> Fraction:
    """A rational square root good to far more places than are written."""
    if value < 0:
        raise BuildError("negative variance")
    if value == 0:
        return Fraction(0)
    scale = 10 ** 20
    target = int(Fraction(value) * scale * scale)
    root = math.isqrt(target)
    return Fraction(root, scale)


# ---------------------------------------------------------------------------
# phase 3
# ---------------------------------------------------------------------------

LOG_CONTEXT = decimal.Context(prec=60)


def _ln(value: Fraction) -> Fraction:
    """The natural logarithm of a positive rational, to 50 places."""
    number = LOG_CONTEXT.divide(decimal.Decimal(value.numerator),
                                decimal.Decimal(value.denominator))
    return Fraction(LOG_CONTEXT.ln(number).__str__())


def _power_of_half(exponent: Fraction) -> Fraction:
    """0.5 ** exponent, to 50 places."""
    half = LOG_CONTEXT.divide(decimal.Decimal(1), decimal.Decimal(2))
    scaled = LOG_CONTEXT.multiply(
        LOG_CONTEXT.ln(half),
        LOG_CONTEXT.divide(decimal.Decimal(exponent.numerator),
                           decimal.Decimal(exponent.denominator)))
    return Fraction(LOG_CONTEXT.exp(scaled).__str__())


class Phase3:
    """Builds the training rows and the release reports (FPS-4 11 and 12)."""

    def __init__(self, upstream: Upstream):
        self.up = upstream
        self.labels = upstream.phase2["label_table.json"]["rows"]
        self.matrix = upstream.phase2["feature_matrix.json"]["rows"]
        self.feature_order = upstream.phase2["feature_matrix.json"]["features"]
        self.scaler = upstream.phase2["scaler_stats.json"]["features"]
        self.balance = upstream.phase2["class_balance.json"]
        self.edges = upstream.phase2["bin_edges.json"]["features"]
        if len(self.labels) != len(self.matrix):
            raise BuildError("the label table and the feature matrix disagree")
        self.train_end = upstream.day_param("train_end")
        self.horizon = upstream.integer("horizon_days")
        self.criticality = {row["asset_id"]: row["criticality"] for row in upstream.assets}
        self.sample_site = {}
        for row in upstream.sensor:
            self.sample_site[(row["asset_id"], row["day"])] = row["site"]
        self.rows = self._rows()
        self.scores = self._scores()

    # -- training rows ------------------------------------------------------
    def _standardise(self, name, value):
        stats = self.scaler.get(name)
        if value is None or stats is None:
            return None
        if stats["mean"] is None or stats["std"] is None:
            return None
        deviation = Fraction(stats["std"])
        if deviation == 0:
            return None
        return quantize((Fraction(value) - Fraction(stats["mean"])) / deviation, 4)

    def _weight(self, label_row, day):
        if label_row["split"] != "train":
            return Fraction(1)
        weights = self.balance["class_weights"]
        side = "positive" if label_row["label"] else "negative"
        half_life = self.up.integer("decay_half_life_days")
        gap = (self.train_end - day).days
        recency = quantize(_power_of_half(Fraction(gap, half_life)), 6)
        letter = self.criticality.get(label_row["asset_id"], "")
        multiplier = self.up.number("crit_multiplier_" + letter)
        return quantize(Fraction(weights[side]) * recency * multiplier, 6)

    def _rows(self):
        rows = []
        for label_row, features in zip(self.labels, self.matrix):
            if (label_row["asset_id"] != features["asset_id"]
                    or label_row["day"] != features["day"]):
                raise BuildError("the label table and the feature matrix disagree")
            day = dt.date.fromisoformat(label_row["day"])
            standardised = {name: self._standardise(name, features.get(name))
                            for name in self.feature_order}
            rows.append({
                "asset_id": label_row["asset_id"],
                "day": label_row["day"],
                "split": label_row["split"],
                "label": label_row["label"],
                "z": standardised,
                "weight": self._weight(label_row, day),
                "features": features,
            })
        cap = self.up.number("asset_weight_cap")
        used = {}
        for row in rows:
            if row["split"] != "train":
                continue
            spent = used.get(row["asset_id"], Fraction(0))
            room = cap - spent
            if room < 0:
                room = Fraction(0)
            if row["weight"] > room:
                row["weight"] = room
            used[row["asset_id"]] = spent + row["weight"]
        return rows

    def train_ready(self):
        written = []
        for row in self.rows:
            written.append({
                "asset_id": row["asset_id"],
                "day": row["day"],
                "split": row["split"],
                "label": row["label"],
                "z": {name: (None if row["z"][name] is None
                             else fmt_places(row["z"][name], 4))
                      for name in self.feature_order},
                "sample_weight": fmt_places(row["weight"], 6),
            })
        return dict(self.up.lineage(), features=list(self.feature_order), rows=written)

    # -- baseline -----------------------------------------------------------
    def _scores(self):
        bias = self.up.number("score_bias")
        weights = {name: self.up.number("score_weight_" + name)
                   for name in self.feature_order}
        scores = {}
        for row in self.rows:
            if row["split"] == "train":
                continue
            total = bias
            for name in self.feature_order:
                value = row["z"][name]
                if value is not None:
                    total += weights[name] * value
            scores.setdefault(row["split"], []).append(
                (quantize(total, 6), row["label"]))
        return scores

    def baseline_metrics(self):
        validation = self.scores.get("val", [])
        test = self.scores.get("test", [])
        threshold, best_f1 = _best_threshold(validation)
        counts = _confusion(test, threshold)
        precision, recall, f1 = _precision_recall_f1(counts)
        return dict(self.up.lineage(),
                    val={
                        "rows": len(validation),
                        "positives": sum(1 for _score, label in validation if label),
                        "auc": fmt_places(_auc(validation), 6),
                        "threshold": fmt_places(threshold, 6),
                        "f1": fmt_places(best_f1, 6),
                    },
                    test={
                        "rows": len(test),
                        "positives": sum(1 for _score, label in test if label),
                        "tp": counts["tp"], "fp": counts["fp"],
                        "fn": counts["fn"], "tn": counts["tn"],
                        "auc": fmt_places(_auc(test), 6),
                        "precision": fmt_places(precision, 6),
                        "recall": fmt_places(recall, 6),
                        "f1": fmt_places(f1, 6),
                    })

    # -- drift --------------------------------------------------------------
    def drift_report(self):
        features = {}
        for name in self.feature_order:
            edges = [Fraction(edge) for edge in self.edges.get(name, [])]
            counts = {"train": [0] * (len(edges) + 1), "test": [0] * (len(edges) + 1)}
            totals = {"train": 0, "test": 0}
            empties = {"train": 0, "test": 0}
            rows = {"train": 0, "test": 0}
            for row in self.rows:
                split = row["split"]
                if split not in counts:
                    continue
                rows[split] += 1
                value = row["features"].get(name)
                if value is None:
                    empties[split] += 1
                    continue
                value = Fraction(value)
                index = sum(1 for edge in edges if value > edge)
                counts[split][index] += 1
                totals[split] += 1
            psi = Fraction(0)
            floor_share = Fraction(1, 10000)
            for index in range(len(edges) + 1):
                shares = {}
                for split in ("train", "test"):
                    share = (Fraction(counts[split][index], totals[split])
                             if totals[split] else Fraction(0))
                    shares[split] = share if share > 0 else floor_share
                psi += (shares["test"] - shares["train"]) * _ln(
                    shares["test"] / shares["train"])
            features[name] = {
                "psi": fmt_places(psi, 6),
                "null_share_train": fmt_places(
                    Fraction(empties["train"], rows["train"]) if rows["train"]
                    else Fraction(0), 6),
                "null_share_test": fmt_places(
                    Fraction(empties["test"], rows["test"]) if rows["test"]
                    else Fraction(0), 6),
            }
        return dict(self.up.lineage(), features=features)

    # -- allocation ---------------------------------------------------------
    def site_allocation(self):
        regions = self.up.regions()
        budget = self.up.integer("review_budget")
        site_cap = int(self.up.number("site_cap_share") * budget)
        region_cap = int(self.up.number("region_cap_share") * budget)
        positives = {site: 0 for site in regions}
        for row in self.rows:
            if row["split"] != "train" or not row["label"]:
                continue
            site = self.sample_site.get((row["asset_id"], row["day"]))
            if site is None:
                raise BuildError("no site for %s on %s" % (row["asset_id"], row["day"]))
            positives[site] = positives.get(site, 0) + 1
        total = sum(positives.values())
        quotas = {}
        for site, count in positives.items():
            quotas[site] = (Fraction(budget * count, total) if total
                            else Fraction(0))
        allocated = {site: 0 for site in positives}
        region_left = {region: region_cap for region in set(regions.values())}
        order = sorted(positives, key=lambda site: (-quotas[site], site))
        for site in order:
            whole = int(quotas[site])
            region = regions.get(site)
            room = min(whole, site_cap, region_left.get(region, 0))
            if room < 0:
                room = 0
            allocated[site] = room
            region_left[region] = region_left.get(region, 0) - room
        left = budget - sum(allocated.values())
        remainders = sorted(
            [site for site in positives if positives[site] > 0],
            key=lambda site: (-(quotas[site] - int(quotas[site])), site))
        while left > 0:
            moved = False
            for site in remainders:
                if left == 0:
                    break
                region = regions.get(site)
                if allocated[site] >= site_cap or region_left.get(region, 0) <= 0:
                    continue
                allocated[site] += 1
                region_left[region] -= 1
                left -= 1
                moved = True
            if not moved:
                break
        sites = {}
        for site in sorted(positives):
            sites[site] = {
                "region": regions.get(site),
                "train_positives": positives[site],
                "allocated": allocated[site],
                "quota": fmt_places(quotas[site], 4),
                "capped": allocated[site] < int(quotas[site]),
            }
        return dict(self.up.lineage(), budget=budget, site_cap=site_cap,
                    region_cap=region_cap, unallocated=left, sites=sites)

    # -- amendments ---------------------------------------------------------
    def amendment_impact(self):
        pending = 0
        failure_days = {}
        for row in self.up.failures:
            status = row["status"]
            if row["pending_decision"]:
                pending += 1
                status = ("confirmed" if row["pending_decision"] in ("confirm", "reclassify")
                          else "unconfirmed")
            if status != "confirmed" or not row["failed_day"]:
                continue
            failure_days.setdefault(row["asset_id"], set()).add(
                dt.date.fromisoformat(row["failed_day"]))
        changes = []
        by_split = {split: {"flipped_up": 0, "flipped_down": 0} for split in SPLITS}
        for row in self.rows:
            day = dt.date.fromisoformat(row["day"])
            new_label = 0
            for failed in failure_days.get(row["asset_id"], ()):
                if day < failed <= day + dt.timedelta(days=self.horizon):
                    new_label = 1
                    break
            if new_label == row["label"]:
                continue
            changes.append({
                "asset_id": row["asset_id"],
                "day": row["day"],
                "split": row["split"],
                "old_label": row["label"],
                "new_label": new_label,
            })
            side = "flipped_up" if new_label > row["label"] else "flipped_down"
            by_split.setdefault(row["split"],
                                {"flipped_up": 0, "flipped_down": 0})[side] += 1
        changes.sort(key=lambda change: (change["asset_id"], change["day"]))
        return dict(self.up.lineage(), events_with_pending_amendment=pending,
                    label_changes=changes, by_split=by_split)

    # -- manifest -----------------------------------------------------------
    def release_manifest(self):
        counts = {split: 0 for split in SPLITS}
        for row in self.labels:
            counts[row["split"]] = counts.get(row["split"], 0) + 1
        return dict(self.up.lineage(), run_id=self.up.run["run_id"],
                    files=self.up.file_digests(), rows=counts,
                    features=list(self.feature_order))


def _auc(rows):
    """Area under the ROC curve, average ranks for ties (FPS-4 11.3)."""
    positives = sum(1 for _score, label in rows if label)
    negatives = len(rows) - positives
    if not positives or not negatives:
        return Fraction(0)
    ordered = sorted(rows, key=lambda item: item[0])
    ranks = {}
    index = 0
    while index < len(ordered):
        stop = index
        while stop + 1 < len(ordered) and ordered[stop + 1][0] == ordered[index][0]:
            stop += 1
        average = Fraction((index + 1) + (stop + 1), 2)
        ranks[ordered[index][0]] = average
        index = stop + 1
    total = sum(ranks[score] for score, label in rows if label)
    return (total - Fraction(positives * (positives + 1), 2)) / (positives * negatives)


def _confusion(rows, threshold):
    counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    for score, label in rows:
        predicted = score >= threshold
        if label and predicted:
            counts["tp"] += 1
        elif label:
            counts["fn"] += 1
        elif predicted:
            counts["fp"] += 1
        else:
            counts["tn"] += 1
    return counts


def _precision_recall_f1(counts):
    denominator = counts["tp"] + counts["fp"]
    precision = Fraction(counts["tp"], denominator) if denominator else Fraction(0)
    denominator = counts["tp"] + counts["fn"]
    recall = Fraction(counts["tp"], denominator) if denominator else Fraction(0)
    denominator = precision + recall
    f1 = (2 * precision * recall / denominator) if denominator else Fraction(0)
    return precision, recall, f1


def _best_threshold(rows):
    best = None
    best_f1 = Fraction(0)
    for score in sorted({score for score, _label in rows}, reverse=True):
        _precision, _recall, f1 = _precision_recall_f1(_confusion(rows, score))
        if best is None or f1 > best_f1:
            best, best_f1 = score, f1
    if best is None:
        return Fraction(0), Fraction(0)
    return best, best_f1


# ---------------------------------------------------------------------------
# stages
# ---------------------------------------------------------------------------

P1_FILES = ["asset_registry.csv", "sensor_daily.csv", "failure_events.csv",
            "maintenance_log.csv", "site_days.csv", "run_parameters.json"]
P2_FILES = ["label_table.json", "feature_matrix.json", "scaler_stats.json",
            "class_balance.json", "quarantine_summary.json", "bin_edges.json"]
P3_FILES = ["train_ready.json", "baseline_metrics.json", "drift_report.json",
            "site_allocation.json", "amendment_impact.json", "release_manifest.json"]


def require_directory(path):
    if not os.path.isdir(path) or not os.access(path, os.R_OK | os.X_OK):
        raise BuildError("cannot read the directory %s" % path)


def require_files(path, names):
    for name in names:
        full = os.path.join(path, name)
        if not os.path.isfile(full) or not os.access(full, os.R_OK):
            raise BuildError("%s lacks %s" % (path, name))


def phase1(data_dir, out_dir):
    """Decodes and reconciles the sources into the phase 1 tables."""
    require_directory(data_dir)
    require_files(data_dir, [RULES_FILE])
    estate = Estate(data_dir)
    built = Phase1(estate)
    os.makedirs(out_dir, exist_ok=True)
    write_csv(os.path.join(out_dir, "asset_registry.csv"), ASSET_REGISTRY_COLUMNS,
              built.asset_registry)
    write_csv(os.path.join(out_dir, "sensor_daily.csv"), SENSOR_DAILY_COLUMNS,
              built.sensor_daily)
    write_csv(os.path.join(out_dir, "failure_events.csv"), FAILURE_EVENT_COLUMNS,
              built.failure_events)
    write_csv(os.path.join(out_dir, "maintenance_log.csv"), MAINTENANCE_COLUMNS,
              built.maintenance_log)
    write_csv(os.path.join(out_dir, "site_days.csv"), SITE_DAY_COLUMNS, built.site_days)
    write_json(os.path.join(out_dir, "run_parameters.json"), built.run_parameters())


def phase2(p1_dir, out_dir):
    """Builds the samples, features and statistics from a phase 1 directory."""
    upstream = Upstream(p1_dir)
    built = Phase2(upstream)
    os.makedirs(out_dir, exist_ok=True)
    write_json(os.path.join(out_dir, "label_table.json"), built.label_table())
    write_json(os.path.join(out_dir, "feature_matrix.json"), built.feature_matrix())
    write_json(os.path.join(out_dir, "scaler_stats.json"), built.scaler_stats())
    write_json(os.path.join(out_dir, "class_balance.json"), built.class_balance())
    write_json(os.path.join(out_dir, "quarantine_summary.json"),
               built.quarantine_summary())
    write_json(os.path.join(out_dir, "bin_edges.json"), built.bin_edges())


def phase3(p1_dir, p2_dir, out_dir):
    """Builds the training rows and the reports from the upstream directories."""
    upstream = Upstream(p1_dir, p2_dir)
    built = Phase3(upstream)
    documents = [
        ("train_ready.json", built.train_ready()),
        ("baseline_metrics.json", built.baseline_metrics()),
        ("drift_report.json", built.drift_report()),
        ("site_allocation.json", built.site_allocation()),
        ("amendment_impact.json", built.amendment_impact()),
        ("release_manifest.json", built.release_manifest()),
    ]
    os.makedirs(out_dir, exist_ok=True)
    for name, document in documents:
        write_json(os.path.join(out_dir, name), document)


def main(argv):
    stages = {"phase1": (2, phase1), "phase2": (2, phase2), "phase3": (3, phase3)}
    if len(argv) < 2 or argv[1] not in stages:
        raise UsageError("unknown stage")
    wanted, function = stages[argv[1]]
    directories = argv[2:]
    if len(directories) != wanted:
        raise UsageError("stage %s takes %d directories" % (argv[1], wanted))
    function(*directories)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except UsageError as error:
        sys.stderr.write("error: %s\n" % error)
        sys.exit(EXIT_USAGE)
    except BuildError as error:
        sys.stderr.write("error: %s\n" % error)
        sys.exit(EXIT_INPUT)
    except OSError as error:
        sys.stderr.write("error: %s\n" % error)
        sys.exit(EXIT_INPUT)

