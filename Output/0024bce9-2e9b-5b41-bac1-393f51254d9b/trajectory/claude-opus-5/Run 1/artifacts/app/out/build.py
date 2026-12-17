#!/usr/bin/env python3
"""KP-24 training data rebuild (FPS-4).

Stages:
    build.py phase1 DATA_DIR P1_DIR
    build.py phase2 P1_DIR P2_DIR
    build.py phase3 P1_DIR P2_DIR P3_DIR
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sys
from decimal import Decimal, getcontext
from fractions import Fraction

import yaml

getcontext().prec = 60

EXIT_ARGS = 2
EXIT_INPUT = 3


class BuildError(Exception):
    """A condition that stops the run with an error message."""


class InputError(BuildError):
    """A missing or unusable input directory or file."""


# --------------------------------------------------------------------------
# numeric helpers
# --------------------------------------------------------------------------

def frac(value):
    if isinstance(value, Fraction):
        return value
    if isinstance(value, Decimal):
        return Fraction(value)
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, str):
        return Fraction(Decimal(value))
    raise BuildError("cannot convert %r to a fraction" % (value,))


def round_half_even(value, places):
    """Round a Fraction/Decimal/int to `places` decimals, half to even.

    Returns an integer scaled by 10**places.
    """
    f = frac(value)
    scaled = f * (10 ** places)
    num, den = scaled.numerator, scaled.denominator
    q, r = divmod(num, den)
    twice = 2 * r
    if twice > den or (twice == den and q % 2 == 1):
        q += 1
    return q


def fmt_places(value, places):
    """Decimal text with exactly `places` places, half to even, no -0."""
    if value is None:
        return None
    scaled = round_half_even(value, places)
    if scaled == 0:
        sign = ""
    elif scaled < 0:
        sign = "-"
        scaled = -scaled
    else:
        sign = ""
    digits = str(scaled)
    if places == 0:
        return sign + digits
    if len(digits) <= places:
        digits = "0" * (places + 1 - len(digits)) + digits
    return sign + digits[:-places] + "." + digits[-places:]


def quantize(value, places):
    """Round to `places` places and return the result as a Fraction."""
    if value is None:
        return None
    return Fraction(round_half_even(value, places), 10 ** places)


def mean(values):
    if not values:
        return None
    total = Fraction(0)
    for v in values:
        total += frac(v)
    return total / len(values)


def sqrt_frac(value, places):
    """Round the square root of a non-negative Fraction, half to even."""
    import math

    f = frac(value)
    if f < 0:
        raise BuildError("square root of a negative value")
    scale = 10 ** places
    target = f * scale * scale
    n = math.isqrt(target.numerator // target.denominator)
    mid = Fraction((2 * n + 1) ** 2, 4)
    if target > mid:
        q = n + 1
    elif target < mid:
        q = n
    else:
        q = n if n % 2 == 0 else n + 1
    return Fraction(q, scale)


# --------------------------------------------------------------------------
# calendar helpers
# --------------------------------------------------------------------------

_MDAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


def is_leap(y):
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


def days_in_month(y, m):
    if m == 2 and is_leap(y):
        return 29
    return _MDAYS[m - 1]


def days_from_civil(y, m, d):
    y -= m <= 2
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def civil_from_days(z):
    z += 719468
    era = (z if z >= 0 else z - 146096) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + (3 if mp < 10 else -9)
    return y + (m <= 2), m, d


def epoch_from_parts(y, mo, d, h, mi, s):
    return days_from_civil(y, mo, d) * 86400 + h * 3600 + mi * 60 + s


def date_str(day_num):
    y, m, d = civil_from_days(day_num)
    return "%04d-%02d-%02d" % (y, m, d)


def day_num(date_text):
    y, m, d = int(date_text[0:4]), int(date_text[5:7]), int(date_text[8:10])
    return days_from_civil(y, m, d)


def instant_str(epoch):
    day, rem = divmod(epoch, 86400)
    y, m, d = civil_from_days(day)
    h, rem = divmod(rem, 3600)
    mi, s = divmod(rem, 60)
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % (y, m, d, h, mi, s)


def parse_instant(text):
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$", text)
    if not m:
        raise BuildError("bad instant %r" % (text,))
    y, mo, d, h, mi, s = (int(x) for x in m.groups())
    return epoch_from_parts(y, mo, d, h, mi, s)


def nth_dow_day(y, m, dow, n):
    """UTC day number of the n-th weekday `dow` (0=Sunday) of a month."""
    first = days_from_civil(y, m, 1)
    first_dow = (first + 4) % 7  # 1970-01-01 was a Thursday
    delta = (dow - first_dow) % 7
    return first + delta + 7 * (n - 1)


def last_dow_day(y, m, dow):
    last = days_from_civil(y, m, days_in_month(y, m))
    last_dow = (last + 4) % 7
    return last - ((last_dow - dow) % 7)


def tz_offset(rule, epoch):
    """UTC offset in seconds for a time-zone rule at an instant."""
    y = civil_from_days(epoch // 86400)[0]
    if rule == "ist":
        return 19800
    if rule in ("eu", "uk"):
        start = last_dow_day(y, 3, 0) * 86400 + 3600
        end = last_dow_day(y, 10, 0) * 86400 + 3600
        base = 3600 if rule == "eu" else 0
        return base + 3600 if start <= epoch < end else base
    if rule == "us":
        start = nth_dow_day(y, 3, 0, 2) * 86400 + 2 * 3600 + 5 * 3600
        end = nth_dow_day(y, 11, 0, 1) * 86400 + 2 * 3600 + 4 * 3600
        return -4 * 3600 if start <= epoch < end else -5 * 3600
    raise BuildError("unknown time zone rule %r" % (rule,))


def local_to_utc(rule, naive_epoch):
    """Turn a wall-clock instant into UTC under a time-zone rule."""
    off = tz_offset(rule, naive_epoch)
    off = tz_offset(rule, naive_epoch - off)
    return naive_epoch - off


def utc_to_local_day(rule, epoch):
    return (epoch + tz_offset(rule, epoch)) // 86400


# --------------------------------------------------------------------------
# the standard: registers parsed out of fps4_rules.md
# --------------------------------------------------------------------------


def md_tables(text):
    """Return (heading, rows) for every markdown table under a heading."""
    tables = []
    heading = None
    rows = None
    for line in text.split("\n"):
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
            rows = None
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(set(c) <= set("-: ") and c for c in cells):
                continue
            if rows is None:
                rows = []
                tables.append((heading, rows))
            rows.append(cells)
        else:
            rows = None
    return tables


class Standard:
    """Everything the FPS-4 document itself states."""

    def __init__(self, text):
        self.text = text
        self.freeze_text = self._one(
            r"as-of freeze is `([0-9T:\-]+Z)`", "the freeze instant")
        self.freeze = parse_instant(self.freeze_text)
        start = self._one(
            r"telemetry window runs from `(\d{4}-\d{2}-\d{2})`", "the window start")
        end = self._one(
            r"telemetry window runs from `\d{4}-\d{2}-\d{2}` to `(\d{4}-\d{2}-\d{2})`",
            "the window end")
        self.window = (day_num(start), day_num(end))
        self.sites = {}
        self.site_by_number = {}
        self.models = {}
        self.vocab = {}
        self.units = {}
        self.unit_order = {}
        self.source_roles = {}
        self.fields = {}
        self.tables = {}
        self.appendix = []
        for heading, rows in md_tables(text):
            if heading == "Site register":
                self._site_register(rows)
            elif heading == "Model catalogue":
                for r in rows[1:]:
                    self.models[r[0]] = r[1]
            elif heading == "Code vocabularies":
                for r in rows[1:]:
                    self.vocab[r[0]] = [v.strip() for v in r[1].split(",")]
            elif heading == "Unit register":
                self._unit_register(rows)
            elif heading == "Source register":
                for r in rows[1:]:
                    self.source_roles[r[0]] = r[1]
            elif heading == "Field register":
                self._field_register(rows)
        if not (self.sites and self.models and self.vocab and self.units
                and self.source_roles and self.fields):
            raise BuildError("the standard is missing a register")

    def _one(self, pattern, what):
        m = re.search(pattern, self.text)
        if not m:
            raise BuildError("the standard does not state %s" % what)
        return m.group(1)

    def _site_register(self, rows):
        for r in rows[1:]:
            code, number, name, tzrule, region = r[0], r[1], r[2], r[3], r[4]
            self.sites[code] = {"number": number, "name": name,
                                "tz": tzrule, "region": region}
            self.site_by_number[number] = code

    def _unit_register(self, rows):
        for r in rows[1:]:
            quantity, unit, extra = r[0], r[1], int(r[3])
            self.units[(quantity, unit)] = extra
            self.unit_order.setdefault(quantity, []).append(unit)

    def _field_register(self, rows):
        for r in rows[1:]:
            file_name, table, field, ftype = r[0], r[1], r[2], r[3]
            self.fields.setdefault((file_name, table), []).append((field, ftype))
            tables = self.tables.setdefault(file_name, [])
            if table not in tables:
                tables.append(table)

    def canonical_unit(self, quantity):
        return self.unit_order[quantity][0]

    def tz_of_site(self, site):
        info = self.sites.get(site)
        if info is None:
            raise BuildError("unknown site %r" % (site,))
        return info["tz"]


# --------------------------------------------------------------------------
# container parsing: every source file is a sequence of export segments
# --------------------------------------------------------------------------

class RawSegment:
    __slots__ = ("file", "segment", "table", "columns", "rows",
                 "control_rows", "control_sum")

    def __init__(self, file_name, segment, table, columns, rows,
                 control_rows, control_sum):
        self.file = file_name
        self.segment = segment
        self.table = table
        self.columns = columns
        self.rows = rows
        self.control_rows = control_rows
        self.control_sum = control_sum


def _split_wide(line):
    return re.split(r" {2,}", line.strip())


def _kv_record(line):
    out = {}
    for key, value in re.findall(r'([A-Za-z_][A-Za-z_0-9]*)="([^"]*)"', line):
        out[key] = value
    return out


def _json_null(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _sql_values(line):
    body = line[line.index("VALUES (") + len("VALUES ("):]
    body = body[: body.rindex(")")]
    out = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch in " ,":
            i += 1
            continue
        if body.startswith("NULL", i):
            out.append(None)
            i += 4
            continue
        if ch != "'":
            raise BuildError("unquoted SQL value in %r" % (line,))
        j = i + 1
        buf = []
        while True:
            if j >= len(body):
                raise BuildError("unterminated SQL value in %r" % (line,))
            if body[j] == "'":
                if j + 1 < len(body) and body[j + 1] == "'":
                    buf.append("'")
                    j += 2
                    continue
                break
            buf.append(body[j])
            j += 1
        out.append("".join(buf))
        i = j + 1
    return out


def _control_pair(text):
    m = re.search(r"rows[=: ]\s*(\d+)[,; ]\s*sum[=: ]\s*(\S+)", text)
    if not m:
        raise BuildError("unreadable control %r" % (text,))
    return int(m.group(1)), m.group(2).strip().rstrip(";")


def parse_segments(file_name, text):
    """Split a source file into its export segments (FPS-4 2.1)."""
    suffix = file_name.rsplit(".", 1)[-1]
    if suffix == "csv":
        return _parse_delimited(file_name, text, ",")
    if suffix == "tsv":
        return _parse_delimited(file_name, text, "\t")
    if suffix == "log":
        return _parse_log(file_name, text)
    if suffix == "txt":
        return _parse_wide(file_name, text)
    if suffix == "jsonl":
        return _parse_jsonl(file_name, text)
    if suffix == "json":
        return _parse_json(file_name, text)
    if suffix == "xml":
        return _parse_xml(file_name, text)
    if suffix == "html":
        return _parse_html(file_name, text)
    if suffix == "md":
        return _parse_md(file_name, text)
    if suffix == "ini":
        return _parse_ini(file_name, text)
    if suffix == "toml":
        return _parse_toml(file_name, text)
    if suffix == "sql":
        return _parse_sql(file_name, text)
    if suffix == "mbox":
        return _parse_mbox(file_name, text)
    if suffix == "ics":
        return _parse_ics(file_name, text)
    if suffix == "yaml":
        return _parse_yaml(file_name, text)
    raise BuildError("no reader for %s" % file_name)


def _finish(segments, file_name, seg, table, columns, rows, control):
    if seg is None:
        return
    if control is None:
        raise BuildError("segment %s of %s has no control" % (seg, file_name))
    segments.append(RawSegment(file_name, seg, table, columns, rows,
                               control[0], control[1]))


def _parse_delimited(file_name, text, delim):
    segments = []
    seg = None
    columns = None
    rows = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        if line.startswith("#segment "):
            seg = line[len("#segment "):].strip()
            columns = None
            rows = []
            continue
        if line.startswith("#control"):
            _finish(segments, file_name, seg, None, columns, rows,
                    _control_pair(line))
            seg = None
            continue
        if seg is None:
            continue
        cells = next(csv.reader([line], delimiter=delim))
        if columns is None:
            columns = cells
            continue
        rows.append(dict(zip(columns, cells)))
    return segments


def _parse_log(file_name, text):
    segments = []
    seg = None
    rows = []
    columns = None
    for line in text.split("\n"):
        if line.startswith("# segment "):
            seg = line[len("# segment "):].strip()
            rows = []
            columns = None
            continue
        if line.startswith("# control"):
            _finish(segments, file_name, seg, None, columns, rows,
                    _control_pair(line))
            seg = None
            continue
        if line.startswith("rec "):
            rec = _kv_record(line)
            if columns is None:
                columns = list(rec)
            rows.append(rec)
    return segments


def _parse_wide(file_name, text):
    """Space-aligned columns: the header fixes each column's offset."""
    segments = []
    seg = None
    columns = None
    spans = None
    rows = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        if line.startswith("SEGMENT "):
            seg = line[len("SEGMENT "):].strip()
            columns = None
            rows = []
            continue
        if line.startswith("CONTROL"):
            _finish(segments, file_name, seg, None, columns, rows,
                    _control_pair(line))
            seg = None
            continue
        if seg is None:
            continue
        if columns is None:
            found = [(m.group(0), m.start()) for m in re.finditer(r"\S+", line)]
            columns = [name for name, _start in found]
            starts = [start for _name, start in found]
            spans = []
            for index, start in enumerate(starts):
                end = starts[index + 1] if index + 1 < len(starts) else None
                spans.append((start, end))
            continue
        record = {}
        for name, (start, end) in zip(columns, spans):
            if start and start <= len(line) and line[start - 1] != " ":
                raise BuildError("column %s of %s runs over in %r"
                                 % (name, file_name, line))
            record[name] = line[start:end].strip() if end else \
                line[start:].strip()
        rows.append(record)
    return segments


def _parse_jsonl(file_name, text):
    segments = []
    seg = None
    rows = []
    columns = None
    for line in text.split("\n"):
        if not line.strip():
            continue
        obj = json.loads(line)
        if "segment" in obj and len(obj) == 1:
            seg = obj["segment"]
            rows = []
            columns = None
            continue
        if "control" in obj and len(obj) == 1:
            ctl = obj["control"]
            _finish(segments, file_name, seg, None, columns, rows,
                    (int(ctl["rows"]), str(ctl["sum"])))
            seg = None
            continue
        rec = {k: _json_null(v) for k, v in obj.items()}
        if columns is None:
            columns = list(rec)
        rows.append(rec)
    return segments


def _parse_json(file_name, text):
    doc = json.loads(text)
    segments = []
    for block in doc["segments"]:
        rows = [{k: _json_null(v) for k, v in r.items()} for r in block["rows"]]
        columns = list(rows[0]) if rows else []
        segments.append(RawSegment(file_name, block["segment"], None, columns,
                                   rows, int(block["control"]["rows"]),
                                   str(block["control"]["sum"])))
    return segments


def _parse_yaml(file_name, text):
    doc = yaml.safe_load(text)
    segments = []
    for block in doc["segments"]:
        rows = [{k: _json_null(v) for k, v in r.items()} for r in block["rows"]]
        columns = list(rows[0]) if rows else []
        segments.append(RawSegment(file_name, block["segment"], None, columns,
                                   rows, int(block["control"]["rows"]),
                                   str(block["control"]["sum"])))
    return segments


def _parse_xml(file_name, text):
    import xml.etree.ElementTree as ET

    root = ET.fromstring(text)
    segments = []
    for seg in root.findall("segment"):
        rows = []
        columns = None
        control = None
        for child in seg:
            if child.tag == "control":
                control = (int(child.attrib["rows"]), child.attrib["sum"])
                continue
            rec = dict(child.attrib)
            if columns is None:
                columns = list(rec)
            rows.append(rec)
        if control is None:
            raise BuildError("segment %s of %s has no control"
                             % (seg.attrib.get("id"), file_name))
        segments.append(RawSegment(file_name, seg.attrib["id"], None, columns,
                                   rows, control[0], control[1]))
    return segments


def _parse_html(file_name, text):
    segments = []
    seg = None
    columns = None
    rows = []
    for line in text.split("\n"):
        m = re.search(r'<table data-segment="([^"]+)"', line)
        if m:
            seg = m.group(1)
            columns = None
            rows = []
            continue
        if "<th>" in line:
            columns = re.findall(r"<th>(.*?)</th>", line)
            continue
        if "<td>" in line:
            cells = re.findall(r"<td>(.*?)</td>", line)
            rows.append(dict(zip(columns, cells)))
            continue
        m = re.search(r'<p class="control">(.*?)</p>', line)
        if m:
            _finish(segments, file_name, seg, None, columns, rows,
                    _control_pair(m.group(1)))
            seg = None
    return segments


def _parse_md(file_name, text):
    segments = []
    seg = None
    columns = None
    rows = []
    for line in text.split("\n"):
        m = re.match(r"^#+\s*Segment\s+(\S+)\s*$", line)
        if m:
            seg = m.group(1)
            columns = None
            rows = []
            continue
        if seg is None:
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(set(c) <= set("-: ") and c for c in cells):
                continue
            if columns is None:
                columns = cells
                continue
            rows.append(dict(zip(columns, cells)))
            continue
        if line.strip().startswith("Control:"):
            _finish(segments, file_name, seg, None, columns, rows,
                    _control_pair(line))
            seg = None
    return segments


def _parse_ini(file_name, text):
    segments = []
    seg = None
    columns = None
    rows = []
    for line in text.split("\n"):
        m = re.match(r"^\[segment (\S+)\]\s*$", line)
        if m:
            seg = m.group(1)
            columns = None
            rows = []
            continue
        if seg is None:
            continue
        if line.startswith("columns"):
            columns = [c.strip() for c in line.split("=", 1)[1].split(";")]
            continue
        if line.startswith("control"):
            _finish(segments, file_name, seg, None, columns, rows,
                    _control_pair(line.split("=", 1)[1]))
            seg = None
            continue
        if re.match(r"^row\d+\s*=", line):
            cells = line.split("=", 1)[1].strip().split(";")
            rows.append(dict(zip(columns, cells)))
    return segments


def _parse_toml(file_name, text):
    import tomllib

    doc = tomllib.loads(text)
    segments = []
    for block in doc["segment"]:
        rows = [{k: _json_null(v) for k, v in r.items()} for r in block["rows"]]
        columns = list(rows[0]) if rows else []
        segments.append(RawSegment(file_name, block["id"], block.get("table"),
                                   columns, rows, int(block["control"]["rows"]),
                                   str(block["control"]["sum"])))
    return segments


def _parse_sql(file_name, text):
    segments = []
    seg = None
    columns = None
    rows = []
    for line in text.split("\n"):
        if line.startswith("-- segment "):
            seg = line[len("-- segment "):].strip()
            columns = None
            rows = []
            continue
        if line.startswith("-- columns:"):
            columns = [c.strip() for c in line.split(":", 1)[1].split(",")]
            continue
        if line.startswith("-- control"):
            _finish(segments, file_name, seg, None, columns, rows,
                    _control_pair(line))
            seg = None
            continue
        if line.startswith("INSERT INTO "):
            rows.append(dict(zip(columns, _sql_values(line))))
    return segments


def _parse_mbox(file_name, text):
    segments = []
    seg = None
    columns = None
    rows = []
    for line in text.split("\n"):
        m = re.match(r"^Subject:.*segment (\S+)\s*$", line)
        if m:
            seg = m.group(1)
            columns = None
            rows = []
            continue
        if seg is None:
            continue
        if line.startswith("Columns:"):
            columns = [c.strip() for c in line.split(":", 1)[1].split("|")]
            continue
        if line.startswith("Control:"):
            _finish(segments, file_name, seg, None, columns, rows,
                    _control_pair(line))
            seg = None
            continue
        if columns is not None and "|" in line:
            cells = [c.strip() for c in line.split("|")]
            rows.append(dict(zip(columns, cells)))
    return segments


def _parse_ics(file_name, text):
    segments = []
    seg = None
    rows = []
    columns = None
    rec = None
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("X-SEGMENT:"):
            seg = line.split(":", 1)[1].strip()
            rows = []
            columns = None
            continue
        if line == "BEGIN:VEVENT":
            rec = {}
            continue
        if line == "END:VEVENT":
            if columns is None:
                columns = list(rec)
            rows.append(rec)
            rec = None
            continue
        if line.startswith("X-CONTROL:"):
            _finish(segments, file_name, seg, None, columns, rows,
                    _control_pair(line.split(":", 1)[1]))
            seg = None
            continue
        if rec is not None and ":" in line:
            key, value = line.split(":", 1)
            if key == "UID":
                rec["__uid__"] = value
            elif key.startswith("X-"):
                rec[key[2:].lower()] = value
    return segments


def field_type_parts(ftype):
    optional = ftype.endswith("?")
    base = ftype[:-1] if optional else ftype
    parts = base.split(":")
    return parts[0], parts[1:], optional


# --------------------------------------------------------------------------
# value decoding (FPS-4 2.3, 2.4)
# --------------------------------------------------------------------------

GROUPING = {"plain": ("", "."), "en": (",", "."), "de": (".", ","),
            "fr": (" ", ","), "ch": ("'", ".")}

NULL_TOKENS = {"empty": "", "na": "NA", "dash": "-", "nullword": "null",
               "n999": "-999"}

BOOL_TOKENS = {"tf": ("true", "false"), "yn": ("Y", "N"), "10": ("1", "0")}

NUMBER_RE = re.compile(r"^[+-]?\d+(\.\d+)?$")

UNIT_CONVERSIONS = {
    ("vib", "mm_s"): ("id", None),
    ("vib", "in_s"): ("mul", Decimal("25.4")),
    ("vib", "um_s"): ("div", Decimal(1000)),
    ("temp", "c"): ("id", None),
    ("temp", "f"): ("fahrenheit", None),
    ("temp", "k"): ("add", Decimal("-273.15")),
    ("prs", "bar"): ("id", None),
    ("prs", "kpa"): ("div", Decimal(100)),
    ("prs", "psi"): ("div", Decimal("14.5037738")),
    ("flw", "m3h"): ("id", None),
    ("flw", "lps"): ("mul", Decimal("3.6")),
    ("flw", "gpm"): ("div", Decimal("4.402868")),
    ("cur", "a"): ("id", None),
    ("cur", "ma"): ("div", Decimal(1000)),
    ("ppm", "ppm"): ("id", None),
    ("ppm", "ppb"): ("div", Decimal(1000)),
    ("hrs", "h"): ("id", None),
    ("hrs", "min"): ("div", Decimal(60)),
}


def to_canonical_unit(quantity, unit, value):
    """Convert a decimal value into the canonical unit of its quantity."""
    spec = UNIT_CONVERSIONS.get((quantity, unit))
    if spec is None:
        raise BuildError("no conversion for %s in %s" % (quantity, unit))
    kind, operand = spec
    if kind == "id":
        return value
    if kind == "mul":
        return value * operand
    if kind == "div":
        return value / operand
    if kind == "add":
        return value + operand
    return (value - 32) / Decimal("1.8")


def decimal_places(value, places):
    """Round a Decimal to `places` places, half to even."""
    return value.quantize(Decimal(1).scaleb(-places), rounding="ROUND_HALF_EVEN")


def decimal_text(value, places):
    """Fixed-place text of a Decimal, without a sign on zero."""
    text = str(decimal_places(value, places))
    if text.startswith("-") and not any(ch in "123456789" for ch in text):
        text = text[1:]
    return text


def is_empty_token(raw, nulls):
    if raw is None:
        return True
    token = NULL_TOKENS.get(nulls)
    if token is None:
        raise BuildError("unknown nulls form %r" % (nulls,))
    return raw == token


def parse_locale_number(text, locale):
    """Read a number written under a locale, as an exact Decimal."""
    spec = GROUPING.get(locale)
    if spec is None:
        raise BuildError("unknown locale %r" % (locale,))
    group, point = spec
    body = text.strip()
    if group and group in body:
        body = body.replace(group, "")
    if point != ".":
        if "." in body:
            raise BuildError("bad %s number %r" % (locale, text))
        body = body.replace(point, ".")
    if not NUMBER_RE.match(body):
        raise BuildError("bad %s number %r" % (locale, text))
    return Decimal(body)


def parse_date_text(text, date_form):
    body = text.strip()
    if date_form == "iso":
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", body)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    elif date_form == "dmy":
        m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", body)
        if m:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    elif date_form == "mdy":
        m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", body)
        if m:
            mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    elif date_form == "compact":
        m = re.match(r"^(\d{4})(\d{2})(\d{2})$", body)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        raise BuildError("unknown date form %r" % (date_form,))
    if not m:
        raise BuildError("bad %s date %r" % (date_form, text))
    if not 1 <= mo <= 12 or not 1 <= d <= days_in_month(y, mo):
        raise BuildError("bad %s date %r" % (date_form, text))
    return days_from_civil(y, mo, d)


def parse_local_text(text, date_form):
    """A wall-clock instant as `<date> HH:MM:SS` (compact: YYYYMMDDTHHMMSS)."""
    body = text.strip()
    if date_form == "compact":
        m = re.match(r"^(\d{8})T(\d{2})(\d{2})(\d{2})$", body)
        if not m:
            raise BuildError("bad compact local time %r" % (text,))
        day = parse_date_text(m.group(1), "compact")
        h, mi, s = int(m.group(2)), int(m.group(3)), int(m.group(4))
        return day * 86400 + h * 3600 + mi * 60 + s
    m = re.match(r"^(\S+) (\d{2}):(\d{2}):(\d{2})$", body)
    if not m:
        raise BuildError("bad local time %r" % (text,))
    day = parse_date_text(m.group(1), date_form)
    h, mi, s = int(m.group(2)), int(m.group(3)), int(m.group(4))
    return day * 86400 + h * 3600 + mi * 60 + s


OFFSET_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})"
                       r"([+-])(\d{2}):(\d{2})$")
INT_RE = re.compile(r"^[+-]?\d+$")


def parse_clock_text(text, clock, date_form):
    """Decode a timestamp; `local` returns a naive wall-clock epoch."""
    body = text.strip()
    if clock == "utc":
        return (False, parse_instant(body))
    if clock == "offset":
        m = OFFSET_RE.match(body)
        if not m:
            raise BuildError("bad offset instant %r" % (text,))
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        h, mi, s = int(m.group(4)), int(m.group(5)), int(m.group(6))
        sign = 1 if m.group(7) == "+" else -1
        off = sign * (int(m.group(8)) * 3600 + int(m.group(9)) * 60)
        return (False, epoch_from_parts(y, mo, d, h, mi, s) - off)
    if clock == "epoch":
        if not INT_RE.match(body):
            raise BuildError("bad epoch %r" % (text,))
        return (False, int(body))
    if clock == "epoch_ms":
        if not INT_RE.match(body):
            raise BuildError("bad epoch_ms %r" % (text,))
        value = int(body)
        if value % 1000:
            raise BuildError("epoch_ms %r is not a whole second" % (text,))
        return (False, value // 1000)
    if clock == "local":
        return (True, parse_local_text(body, date_form))
    raise BuildError("unknown clock %r" % (clock,))


class Resolver:
    """Resolves asset references, site references and local clocks."""

    def __init__(self, standard):
        self.std = standard
        self.serial_to_asset = {}
        self.tag_index = {}
        self.site_history = {}

    def site_at(self, asset, epoch):
        history = self.site_history.get(asset)
        if not history:
            raise BuildError("no site history for asset %r" % (asset,))
        site = history[0][1]
        for at, value in history:
            if at > epoch:
                break
            site = value
        return site

    def asset_of_serial(self, serial):
        asset = self.serial_to_asset.get(serial)
        if asset is None:
            raise BuildError("no asset carries serial %r" % (serial,))
        return asset

    def asset_of_tag(self, system, tag, epoch):
        entries = self.tag_index.get((system, tag))
        if not entries:
            raise BuildError("no asset carries tag %r" % (tag,))
        if len({e[2] for e in entries}) == 1:
            return entries[0][2]
        if epoch is None:
            raise BuildError("tag %r needs an instant" % (tag,))
        for valid_from, valid_to, asset in entries:
            if valid_from <= epoch and (valid_to is None or epoch < valid_to):
                return asset
        raise BuildError("tag %r has no holder at %s"
                         % (tag, instant_str(epoch)))


def canonical_text(spec, value):
    """The canonical text of a decoded value (FPS-4 2.4)."""
    if value is None:
        return ""
    base = spec.base
    if base == "ts":
        return instant_str(value)
    if base == "date":
        return date_str(value)
    if base in ("q", "n"):
        return decimal_text(value, spec.places)
    if base == "bool":
        return "true" if value else "false"
    return str(value)


def parse_canonical(spec, text, standard):
    """Read a value written as canonical text (FPS-4 2.4)."""
    base = spec.base
    if text is None or text == "":
        if not spec.optional:
            raise BuildError("empty canonical value for %s" % spec.ftype)
        return None
    if base == "ts":
        return parse_instant(text)
    if base == "date":
        return day_num(text)
    if base in ("q", "n"):
        return decimal_places(Decimal(text), spec.places)
    if base == "int":
        return int(text)
    if base == "acode":
        return int(text)
    if base == "bool":
        if text not in ("true", "false"):
            raise BuildError("bad flag %r" % (text,))
        return text == "true"
    if base == "code":
        if text not in standard.vocab[spec.args[0]]:
            raise BuildError("bad code %r" % (text,))
        return text
    if base == "site":
        if text not in standard.sites:
            raise BuildError("bad site %r" % (text,))
        return text
    return text


class FieldSpec:
    """One field of one table of the field register."""

    __slots__ = ("name", "ftype", "base", "args", "optional", "places",
                 "quantity", "vocabulary")

    def __init__(self, name, ftype):
        base, args, optional = field_type_parts(ftype)
        self.name = name
        self.ftype = ftype
        self.base = base
        self.args = args
        self.optional = optional
        self.places = int(args[-1]) if base in ("q", "n") else None
        self.quantity = args[0] if base == "q" else None
        self.vocabulary = args[0] if base == "code" else None


class SegmentPlan:
    """How one segment is written: its columns and its dimensions."""

    __slots__ = ("file", "segment", "table", "specs", "columns", "dims",
                 "site_field", "asset_field", "asset_text_field", "rid_field",
                 "nulls", "clock", "date_form", "locale", "status", "bool_form",
                 "codeform", "numform", "site_ref", "asset_ref", "units",
                 "scales")

    def __init__(self, file_name, segment, table, specs, columns, dims):
        self.file = file_name
        self.segment = segment
        self.table = table
        self.specs = specs
        self.columns = columns
        self.dims = dims
        self.nulls = dims.get("nulls", "empty")
        self.clock = dims.get("clock", "utc")
        self.date_form = dims.get("date_form", "iso")
        self.locale = dims.get("locale", "plain")
        self.status = dims.get("status", "word")
        self.bool_form = str(dims.get("bool", "tf"))
        self.codeform = dims.get("codeform", "dec")
        self.numform = dims.get("numform", "decimal")
        self.site_ref = dims.get("site_ref", "code")
        self.asset_ref = dims.get("asset_ref", "id")
        self.site_field = None
        self.asset_field = None
        self.rid_field = None
        for spec in specs:
            if spec.base == "site" and self.site_field is None:
                self.site_field = spec.name
            if spec.base == "asset" and self.asset_field is None:
                self.asset_field = spec.name
            if spec.base == "rid" and self.rid_field is None:
                self.rid_field = spec.name


class SegmentDecoder:
    """Decodes the records of export segments under their profiles."""

    def __init__(self, standard, resolver, dialects):
        self.std = standard
        self.resolver = resolver
        self.dialects = dialects

    def make_plan(self, file_name, segment, table, fields, dims):
        specs = [FieldSpec(name, ftype) for name, ftype in fields]
        if dims.get("cols", "std") == "std":
            columns = {spec.name: spec.name for spec in specs}
        else:
            alt = self.dialects[file_name]["alt_columns"]
            columns = {spec.name: alt[spec.name] for spec in specs}
        plan = SegmentPlan(file_name, segment, table, specs, columns, dims)
        plan.units = {}
        plan.scales = {}
        for spec in specs:
            if spec.base != "q":
                continue
            unit = dims.get("unit_" + spec.quantity)
            if unit is None:
                raise BuildError("no unit for %s in %s %s"
                                 % (spec.quantity, file_name, segment))
            extra = self.std.units.get((spec.quantity, unit))
            if extra is None:
                raise BuildError("unit %r is not in the register" % (unit,))
            scale = spec.places + extra
            if spec.quantity == "temp" and unit == "k" and scale < 2:
                scale = 2
            if scale < 0:
                scale = 0
            plan.units[spec.name] = unit
            plan.scales[spec.name] = scale
        for spec in specs:
            if spec.base == "n":
                plan.scales[spec.name] = spec.places
        return plan

    def decode(self, raw, plan):
        if raw.rows:
            got = set(raw.rows[0])
            if "__uid__" in got:
                got.discard("__uid__")
                got.add(plan.columns[plan.rid_field])
            want = set(plan.columns.values())
            if got != want:
                raise BuildError("segment %s of %s has columns %s, expected %s"
                                 % (raw.segment, raw.file, sorted(got),
                                    sorted(want)))
        return [self.decode_row(plan, row) for row in raw.rows]

    def decode_row(self, plan, row):
        rec = {}
        asset_text = None
        pending_local = {}
        for spec in plan.specs:
            name = spec.name
            column = plan.columns[name]
            if column in row:
                text = row[column]
            elif spec.base == "rid" and "__uid__" in row:
                text = row["__uid__"]
            else:
                raise BuildError("segment %s of %s lacks column %s"
                                 % (plan.segment, plan.file, column))
            if spec.optional and is_empty_token(text, plan.nulls):
                rec[name] = None
                continue
            if text is None:
                raise BuildError("segment %s of %s: field %s is empty"
                                 % (plan.segment, plan.file, name))
            base = spec.base
            if base == "asset":
                asset_text = text
                rec[name] = None
            elif base == "ts":
                local, value = parse_clock_text(text, plan.clock,
                                                plan.date_form)
                if local:
                    pending_local[name] = value
                    rec[name] = None
                else:
                    rec[name] = value
            else:
                rec[name] = self.decode_simple(plan, spec, text)
        if plan.asset_field is not None and asset_text is not None:
            rec[plan.asset_field] = self.resolve_asset(
                plan, asset_text, rec, pending_local)
        if pending_local:
            tz = None
            if plan.site_field is not None and rec.get(plan.site_field):
                tz = self.std.tz_of_site(rec[plan.site_field])
            for name, naive in pending_local.items():
                if tz is None:
                    asset = rec.get(plan.asset_field) if plan.asset_field \
                        else None
                    if asset is None:
                        raise BuildError("no time zone for a local time in %s"
                                         % plan.file)
                    noon = (naive // 86400) * 86400 + 43200
                    site = self.resolver.site_at(asset, noon)
                    rec[name] = local_to_utc(self.std.tz_of_site(site), naive)
                else:
                    rec[name] = local_to_utc(tz, naive)
        return rec

    def resolve_asset(self, plan, text, rec, pending_local):
        mode = plan.asset_ref
        if mode == "id":
            return text
        if mode == "serial":
            return self.resolver.asset_of_serial(text)
        if mode != "tag":
            raise BuildError("unknown asset_ref %r" % (mode,))
        instant = None
        for spec in plan.specs:
            if spec.base != "ts":
                continue
            if rec.get(spec.name) is not None:
                instant = rec[spec.name]
                break
            if spec.name in pending_local:
                naive = pending_local[spec.name]
                if plan.site_field is not None and rec.get(plan.site_field):
                    instant = local_to_utc(
                        self.std.tz_of_site(rec[plan.site_field]), naive)
                else:
                    instant = naive
                break
        system = self.dialects[plan.file]["tag_system"]
        return self.resolver.asset_of_tag(system, text, instant)

    def decode_simple(self, plan, spec, text):
        base = spec.base
        if base == "rid" or base == "text":
            return text
        if base == "date":
            return parse_date_text(text, plan.date_form)
        if base == "site":
            body = text.strip()
            if plan.site_ref == "num":
                site = self.std.site_by_number.get(body)
                if site is None:
                    raise BuildError("unknown site number %r" % (text,))
                return site
            if body not in self.std.sites:
                raise BuildError("unknown site code %r" % (text,))
            return body
        if base == "bool":
            true_text, false_text = BOOL_TOKENS[plan.bool_form]
            body = text.strip()
            if body == true_text:
                return True
            if body == false_text:
                return False
            raise BuildError("bad %s flag %r" % (plan.bool_form, text))
        if base == "code":
            return self.decode_code(spec.vocabulary, text, plan.status)
        if base == "acode":
            return self.decode_acode(text, plan.codeform)
        if base == "int":
            value = parse_locale_number(text, plan.locale)
            if value != value.to_integral_value():
                raise BuildError("integer field %s holds %r"
                                 % (spec.name, text))
            return int(value)
        if base == "q" or base == "n":
            return self.decode_quantity(plan, spec, text)
        raise BuildError("unknown field type %r" % (spec.ftype,))

    def decode_code(self, vocabulary, text, form):
        words = self.std.vocab.get(vocabulary)
        if words is None:
            raise BuildError("unknown vocabulary %r" % (vocabulary,))
        body = text.strip()
        if form == "word":
            if body not in words:
                raise BuildError("bad %s code %r" % (vocabulary, text))
            return body
        if form == "caps":
            for word in words:
                if word.upper() == body:
                    return word
            raise BuildError("bad %s code %r" % (vocabulary, text))
        if form == "num":
            if not body.isdigit():
                raise BuildError("bad %s code %r" % (vocabulary, text))
            index = int(body)
            if not 1 <= index <= len(words):
                raise BuildError("bad %s position %r" % (vocabulary, text))
            return words[index - 1]
        raise BuildError("unknown status form %r" % (form,))

    def decode_acode(self, text, form):
        body = text.strip()
        if form == "dec":
            if not body.isdigit():
                raise BuildError("bad decimal alarm code %r" % (text,))
            return int(body)
        if form == "pref":
            m = re.match(r"^E-(\d{4})$", body)
            if not m:
                raise BuildError("bad prefixed alarm code %r" % (text,))
            return int(m.group(1))
        if form == "hex":
            m = re.match(r"^0x([0-9a-fA-F]{4})$", body)
            if not m:
                raise BuildError("bad hex alarm code %r" % (text,))
            return int(m.group(1), 16)
        raise BuildError("unknown codeform %r" % (form,))

    def decode_quantity(self, plan, spec, text):
        value = parse_locale_number(text, plan.locale)
        if plan.numform == "scaled":
            if value != value.to_integral_value():
                raise BuildError("scaled value %r is not whole" % (text,))
            value = value.scaleb(-plan.scales[spec.name])
        if spec.base == "q":
            value = to_canonical_unit(spec.quantity, plan.units[spec.name],
                                      value)
        return decimal_places(value, spec.places)


# --------------------------------------------------------------------------
# the estate: every source decoded, reconciled and erratum-corrected
# --------------------------------------------------------------------------

def control_value(spec, value):
    """The contribution of one record to its segment's control sum (2.1)."""
    if value is None:
        return Decimal(0)
    if spec.base in ("ts", "date", "int"):
        return Decimal(value)
    if spec.base in ("q", "n"):
        return value
    raise BuildError("field type %r cannot be a control" % (spec.ftype,))


def registry_entry_line(entry):
    dims = entry.get("dims") or {}
    text = ";".join("%s=%s" % (k, dims[k]) for k in sorted(dims))
    return "|".join([str(entry["file"]), str(entry["segment"]),
                     str(entry["revision"]), str(entry["status"]),
                     str(entry.get("inherit") or ""), text])


class Estate:
    """Phase 1 input: every file of the estate, decoded under the standard."""

    def __init__(self, data_dir):
        self.dir = data_dir
        self.file_names = self._list_files()
        self.text = {}
        for name in self.file_names:
            path = os.path.join(data_dir, name)
            try:
                with open(path, "rb") as handle:
                    data = handle.read()
                self.text[name] = data.decode("utf-8")
            except OSError as exc:
                raise InputError("cannot read %s: %s" % (path, exc))
            except UnicodeDecodeError as exc:
                raise InputError("%s is not UTF-8: %s" % (path, exc))
        self.rules_file = self._find_rules()
        self.std = Standard(self.text[self.rules_file])
        self.registry_file, self.draft_file = self._find_registries()
        self.registry = yaml.safe_load(self.text[self.registry_file])
        self.draft = yaml.safe_load(self.text[self.draft_file])
        self.dialects = self.registry["dialects"]
        for name in self.file_names:
            if name not in self.std.source_roles:
                raise InputError("%s is not in the source register" % name)
        self.segment_files = [n for n in self.file_names
                              if n not in (self.registry_file, self.draft_file)]
        self.raw = {n: parse_segments(n, self.text[n])
                    for n in self.segment_files}
        self.resolver = Resolver(self.std)
        self.decoder = SegmentDecoder(self.std, self.resolver, self.dialects)
        self.records = {}
        self.errata = {}
        self.registry_errata = {}
        self.lines = {}
        self._dims_cache = {}
        self._plan_cache = {}
        self._index_registry()
        self._decode_errata()
        self._decode_all()

    # -- discovery ------------------------------------------------------
    def _list_files(self):
        try:
            names = sorted(os.listdir(self.dir))
        except OSError as exc:
            raise InputError("cannot read %s: %s" % (self.dir, exc))
        files = [n for n in names
                 if os.path.isfile(os.path.join(self.dir, n))]
        if not files:
            raise InputError("%s holds no source files" % self.dir)
        return files

    def _find_rules(self):
        for name in self.file_names:
            text = self.text[name]
            if "### Field register" in text and "### Source register" in text:
                return name
        raise InputError("%s holds no FPS-4 standard" % self.dir)

    def _find_registries(self):
        """The export profile registry and its working draft (FPS-4 2.2)."""
        active = None
        draft = None
        for name in self.file_names:
            if not name.endswith((".yaml", ".yml")):
                continue
            doc = yaml.safe_load(self.text[name])
            if not isinstance(doc, dict) or "dialects" not in doc \
                    or "entries" not in doc:
                continue
            if self.std.source_roles.get(name) == "reference_copy":
                draft = name
            else:
                active = name
        if active is None or draft is None:
            raise InputError("%s lacks an export profile registry" % self.dir)
        return active, draft

    # -- profiles -------------------------------------------------------
    def _index_registry(self):
        self.active_entry = {}
        self.draft_entry = {}
        for entry in self.registry["entries"]:
            if entry["status"] != "active":
                continue
            key = (entry["file"], entry["segment"])
            chosen = self.active_entry.get(key)
            if chosen is None or entry["revision"] > chosen["revision"]:
                self.active_entry[key] = entry
        for entry in self.draft["entries"]:
            key = (entry["file"], entry["segment"])
            chosen = self.draft_entry.get(key)
            if chosen is None or entry["revision"] > chosen["revision"]:
                self.draft_entry[key] = entry

    def profile_dims(self, file_name, segment, with_errata=True):
        cache_key = (file_name, segment, with_errata)
        if cache_key in self._dims_cache:
            return self._dims_cache[cache_key]
        key = (file_name, segment)
        chosen = self.active_entry.get(key)
        if chosen is None:
            raise BuildError("no active profile for %s %s"
                             % (file_name, segment))
        if chosen.get("inherit") == "draft":
            source = self.draft_entry.get(key)
            if source is None:
                raise BuildError("no draft profile for %s %s"
                                 % (file_name, segment))
            dims = dict(source["dims"])
        else:
            dims = dict(chosen["dims"])
        dims = {k: str(v) for k, v in dims.items()}
        if with_errata:
            rid = "%s#%s#%s" % (file_name, segment, chosen["revision"])
            for field, value in self.registry_errata.get(rid, []):
                dims[field] = value
        self._dims_cache[cache_key] = dims
        return dims

    # -- records --------------------------------------------------------
    def fields_of(self, file_name, table):
        key = (file_name, table)
        fields = self.std.fields.get(key)
        if fields is None:
            raise BuildError("no field register for %s %s"
                             % (file_name, table))
        return fields

    def table_of(self, raw):
        if raw.table:
            return raw.table
        tables = self.std.tables.get(raw.file)
        if not tables:
            raise BuildError("%s has no table in the field register" % raw.file)
        if len(tables) > 1:
            raise BuildError("%s has several tables" % raw.file)
        return tables[0]

    def plan_of(self, raw, with_errata=True):
        key = (raw.file, raw.segment, with_errata)
        plan = self._plan_cache.get(key)
        if plan is None:
            table = self.table_of(raw)
            fields = self.fields_of(raw.file, table)
            dims = self.profile_dims(raw.file, raw.segment, with_errata)
            plan = self.decoder.make_plan(raw.file, raw.segment, table,
                                          fields, dims)
            self._plan_cache[key] = plan
        return plan

    def decode_file(self, file_name, with_errata=True):
        out = []
        lines = []
        for raw in self.raw[file_name]:
            plan = self.plan_of(raw, with_errata)
            rows = self.decoder.decode(raw, plan)
            self.check_control(raw, plan, rows)
            specs = plan.specs
            for row in rows:
                lines.append("|".join(canonical_text(spec, row[spec.name])
                                      for spec in specs))
                row["__table__"] = plan.table
            out.extend(rows)
        self.lines[file_name] = lines
        return out

    def check_control(self, raw, plan, rows):
        if len(rows) != raw.control_rows:
            raise BuildError("segment %s of %s holds %d records, control says %d"
                             % (raw.segment, raw.file, len(rows),
                                raw.control_rows))
        spec = control_spec(plan.specs)
        if spec is None:
            return
        total = Decimal(0)
        name = spec.name
        for row in rows:
            total += control_value(spec, row[name])
        stated = Decimal(raw.control_sum)
        if total != stated:
            raise BuildError(
                "segment %s of %s sums %s for %s, control says %s"
                % (raw.segment, raw.file, total, name, raw.control_sum))

    def apply_errata(self, file_name, rows):
        if not self.errata:
            return rows
        specs_by_table = {}
        for table in self.std.tables.get(file_name) or []:
            specs = [FieldSpec(n, t) for n, t in self.fields_of(file_name, table)]
            rid_name = None
            for spec in specs:
                if spec.base == "rid":
                    rid_name = spec.name
                    break
            if rid_name is None:
                raise BuildError("%s has no record id" % file_name)
            specs_by_table[table] = (rid_name, specs)
        for row in rows:
            rid_name, specs = specs_by_table[row["__table__"]]
            rid = row[rid_name]
            for spec in specs:
                key = (file_name, rid, spec.name)
                if key in self.errata:
                    row[spec.name] = parse_canonical(spec, self.errata[key],
                                                     self.std)
        return rows

    def _decode_errata(self):
        """Approved errata, decoded without errata of their own (2.2, 2.5)."""
        name = None
        for candidate in self.segment_files:
            tables = self.std.tables.get(candidate) or []
            if "erratum" in tables:
                name = candidate
                break
        if name is None:
            raise InputError("the estate has no errata register")
        self.errata_file = name
        rows = self.decode_file(name, with_errata=False)
        best = {}
        for index, row in enumerate(rows):
            if row["status"] != "approved":
                continue
            if row["approved_at"] > self.std.freeze:
                continue
            key = (row["target_file"], row["target_rid"], row["field"])
            rank = (row["approved_at"], index)
            if key not in best or rank > best[key][0]:
                best[key] = (rank, row["value"])
        self.errata = {k: (v[1] if v[1] is not None else "")
                       for k, v in best.items()}
        self.registry_errata = {}
        for (target_file, target_rid, field), value in self.errata.items():
            if target_file == self.registry_file:
                self.registry_errata.setdefault(target_rid, []).append(
                    (field, value))

    def _decode_all(self):
        order = []
        asset_file = self._file_with_table("asset_event")
        tag_file = self._file_with_table("tag")
        order.append(asset_file)
        rows = self.apply_errata(asset_file, self.decode_file(asset_file))
        self.records[asset_file] = rows
        self._build_asset_history(rows)
        rows = self.apply_errata(tag_file, self.decode_file(tag_file))
        self.records[tag_file] = rows
        self._build_tag_index(rows)
        order.append(tag_file)
        for name in self.segment_files:
            if name in order:
                continue
            self.records[name] = self.apply_errata(name, self.decode_file(name))

    def _file_with_table(self, table):
        for name in self.segment_files:
            if table in (self.std.tables.get(name) or []):
                return name
        raise InputError("the estate has no %s table" % table)

    def _build_asset_history(self, rows):
        per_asset = {}
        for index, row in enumerate(rows):
            per_asset.setdefault(row["asset"], []).append((row["at"], index, row))
        for asset, items in per_asset.items():
            items.sort(key=lambda item: (item[0], item[1]))
            history = []
            for at, _index, row in items:
                if at > self.std.freeze:
                    continue
                if row["kind"] in ("baseline", "commission", "relocate") \
                        and row["site"]:
                    history.append((at, row["site"]))
                if row["kind"] in ("baseline", "commission") and row["serial"]:
                    holder = self.resolver.serial_to_asset.get(row["serial"])
                    if holder not in (None, asset):
                        raise BuildError("serial %r is on %s and %s"
                                         % (row["serial"], holder, asset))
                    self.resolver.serial_to_asset[row["serial"]] = asset
            if not history:
                raise BuildError("asset %r never has a site" % (asset,))
            self.resolver.site_history[asset] = history
        self.asset_events = per_asset

    def _build_tag_index(self, rows):
        for row in rows:
            key = (row["system"], row["tag"])
            self.resolver.tag_index.setdefault(key, []).append(
                (row["valid_from"], row["valid_to"], row["asset"]))
        for entries in self.resolver.tag_index.values():
            entries.sort(key=lambda item: item[0])

    # -- attestation ----------------------------------------------------
    def canonical_lines(self, file_name):
        """The canonical record lines of a source, before errata."""
        if file_name in (self.registry_file, self.draft_file):
            doc = self.registry if file_name == self.registry_file else self.draft
            return [registry_entry_line(e) for e in doc["entries"]]
        lines = self.lines.get(file_name)
        if lines is None:
            raise BuildError("%s was not decoded" % file_name)
        return lines


def control_spec(specs):
    """FPS-4 2.1: the field a segment's control sum adds up."""
    for kind in ("q", "n", "int", "ts", "date"):
        for spec in specs:
            if spec.base == kind:
                return spec
    return None


# --------------------------------------------------------------------------
# phase 1: the sources reconciled into clean tables
# --------------------------------------------------------------------------

CHANNEL_PLACES = {"vib": 3, "temp": 2, "prs": 3, "flw": 2, "cur": 2}
CM_CHANNELS = (("vib", "vib"), ("tmp", "temp"))
HIST_CHANNELS = (("prs", "prs"), ("flw", "flw"), ("cur", "cur"))
SERVICE_KINDS = ("lubrication", "seal", "bearing", "impeller", "overhaul")
DAY = 86400


def rows_of_table(estate, table):
    """Every record of a table, file by file in name order."""
    out = []
    for name in estate.segment_files:
        rows = estate.records.get(name)
        if not rows:
            continue
        for row in rows:
            if row["__table__"] == table:
                out.append((name, row))
    return out


class AssetState:
    __slots__ = ("site", "setpoint", "criticality", "active", "model",
                 "serial", "decommissioned_at")

    def __init__(self):
        self.site = None
        self.setpoint = None
        self.criticality = None
        self.active = False
        self.model = None
        self.serial = None
        self.decommissioned_at = None

    def copy(self):
        other = AssetState()
        for name in AssetState.__slots__:
            setattr(other, name, getattr(self, name))
        return other


class Fleet:
    """The asset change log replayed per asset (FPS-4 3.1, 3.2)."""

    def __init__(self, estate):
        self.std = estate.std
        self.timeline = {}
        self.first_site = {}
        self.commissioned = {}
        events = {}
        for _name, row in rows_of_table(estate, "asset_event"):
            events.setdefault(row["asset"], []).append(row)
        snapshots = {}
        for _name, row in rows_of_table(estate, "asset_snap"):
            snapshots.setdefault(row["asset"], []).append(row)
        freeze_day = estate.std.freeze // DAY
        for asset, rows in events.items():
            ordered = sorted(range(len(rows)), key=lambda i: (rows[i]["at"], i))
            state = AssetState()
            marks = []
            exists = False
            commission_day = None
            for index in ordered:
                row = rows[index]
                if row["at"] > estate.std.freeze:
                    continue
                kind = row["kind"]
                if kind in ("baseline", "commission"):
                    exists = True
                    state.site = row["site"] or state.site
                    if row["setpoint"] is not None:
                        state.setpoint = row["setpoint"]
                    if row["criticality"] is not None:
                        state.criticality = row["criticality"]
                    state.active = True
                    state.decommissioned_at = None
                    if row["model"]:
                        state.model = row["model"]
                    if row["serial"]:
                        state.serial = row["serial"]
                    if kind == "commission":
                        commission_day = row["at"] // DAY
                elif kind == "relocate":
                    if row["site"]:
                        state.site = row["site"]
                elif kind == "decommission":
                    state.active = False
                    state.decommissioned_at = row["at"]
                elif kind == "reinstate":
                    state.active = True
                    state.decommissioned_at = None
                elif kind == "setpoint":
                    if row["setpoint"] is not None:
                        state.setpoint = row["setpoint"]
                elif kind == "criticality":
                    if row["criticality"] is not None:
                        state.criticality = row["criticality"]
                else:
                    raise BuildError("unknown asset event %r" % (kind,))
                marks.append((row["at"], state.copy()))
            if not exists:
                continue
            self.timeline[asset] = marks
            for at, state in marks:
                if state.site:
                    self.first_site[asset] = state.site
                    break
            if commission_day is not None:
                self.commissioned[asset] = commission_day
            else:
                self.commissioned[asset] = self._snapshot_day(
                    asset, snapshots.get(asset) or [], freeze_day)
        self.assets = sorted(self.timeline)

    def _snapshot_day(self, asset, rows, freeze_day):
        best = None
        for row in rows:
            if row["as_of"] > freeze_day:
                continue
            if best is None or row["as_of"] >= best["as_of"]:
                best = row
        if best is None:
            raise BuildError("asset %r has no commissioned date" % (asset,))
        return best["commissioned"]

    def state_at(self, asset, epoch):
        marks = self.timeline.get(asset)
        if marks is None:
            raise BuildError("unknown asset %r" % (asset,))
        state = None
        for at, mark in marks:
            if at > epoch:
                break
            state = mark
        if state is None:
            state = AssetState()
            state.site = self.first_site.get(asset)
        return state

    def site_at(self, asset, epoch):
        site = self.state_at(asset, epoch).site
        if site is None:
            raise BuildError("asset %r has no site at %s"
                             % (asset, instant_str(epoch)))
        return site

    def tz_at(self, asset, epoch):
        return self.std.tz_of_site(self.site_at(asset, epoch))

    def local_day(self, asset, epoch):
        return utc_to_local_day(self.tz_at(asset, epoch), epoch)


class Phase1:
    """Builds the six phase 1 tables from a decoded estate."""

    def __init__(self, estate):
        self.e = estate
        self.std = estate.std
        self.freeze = estate.std.freeze
        self.window = estate.std.window
        self.days = list(range(self.window[0], self.window[1] + 1))
        self.fleet = Fleet(estate)
        self.params, self.param_rows = self._parameters()
        self.holdout = self._holdout()
        self.rated = self._rated_flow_index()
        self.sites = sorted(self.std.sites)

    # -- run parameters -------------------------------------------------
    def _parameters(self):
        best = {}
        for index, (_name, row) in enumerate(rows_of_table(self.e, "param")):
            if row["status"] != "active" or row["set_at"] > self.freeze:
                continue
            rank = (row["rev"], index)
            if row["name"] not in best or rank > best[row["name"]][0]:
                best[row["name"]] = (rank, row["value"])
        return {name: value for name, (_rank, value) in best.items()}, best

    def param_text(self, name):
        if name not in self.params:
            raise BuildError("the run sheet sets no %s" % name)
        return self.params[name]

    def param_int(self, name):
        text = self.param_text(name)
        if not re.match(r"^[+-]?\d+$", text.strip()):
            raise BuildError("run parameter %s is not an integer" % name)
        return int(text)

    def param_decimal(self, name):
        return Decimal(self.param_text(name).strip())

    def param_day(self, name):
        return day_num(self.param_text(name).strip())

    def _holdout(self):
        return sorted(set(self.param_text("holdout_assets").split()))

    # -- rated flow (3.3) -----------------------------------------------
    def _rated_flow_index(self):
        index = {}
        for order, (_name, row) in enumerate(
                rows_of_table(self.e, "perf_point")):
            if not (row["bep"] and row["accepted"]):
                continue
            index.setdefault(row["asset"], []).append(
                (row["tested_at"], order, row["flow"]))
        for rows in index.values():
            rows.sort(key=lambda item: (item[0], item[1]))
        return index

    def rated_flow_at(self, asset, epoch):
        value = None
        for tested_at, _order, flow in self.rated.get(asset, []):
            if tested_at > epoch:
                break
            value = flow
        return value

    # -- asset registry -------------------------------------------------
    def asset_registry(self):
        rows = []
        for asset in self.fleet.assets:
            state = self.fleet.state_at(asset, self.freeze)
            model = state.model
            if model not in self.std.models:
                raise BuildError("asset %r has unknown model %r"
                                 % (asset, model))
            rated = self.rated_flow_at(asset, self.freeze)
            rows.append([
                asset,
                state.site,
                model,
                self.std.models[model],
                state.serial,
                date_str(self.fleet.commissioned[asset]),
                "" if state.active else instant_str(state.decommissioned_at),
                state.criticality or "",
                "" if state.setpoint is None else decimal_text(state.setpoint, 3),
                "" if rated is None else decimal_text(rated, 2),
                "true" if asset in self.holdout else "false",
            ])
        return rows

    # -- site days ------------------------------------------------------
    def site_days(self):
        shifts = {}
        for index, (_name, row) in enumerate(rows_of_table(self.e, "shift")):
            key = (row["site"], row["day"], row["shift"])
            rank = (row["rev"], index)
            if key not in shifts or rank > shifts[key][0]:
                shifts[key] = (rank, row["status"])
        ambient = self._ambient_index()
        rows = []
        for site in self.sites:
            for day in self.days:
                operating = 0
                for shift in self.std.vocab["shift_code"]:
                    entry = shifts.get((site, day, shift))
                    if entry is not None and entry[1] == "operating":
                        operating += 1
                value = ambient.get((site, day))
                rows.append([site, date_str(day), str(operating),
                             "true" if operating >= 2 else "false",
                             "" if value is None else fmt_places(value, 2)])
        return rows

    def _ambient_index(self):
        """FPS-4 6.2: the day's mean of its min and max observation."""
        checks = {}
        for index, (_name, row) in enumerate(
                rows_of_table(self.e, "ambient_qc")):
            if row["at"] > self.freeze:
                continue
            key = row["obs_rid"]
            rank = (row["at"], index)
            if key not in checks or rank > checks[key][0]:
                checks[key] = (rank, row)
        primary = {}
        mirror = {}
        seen_primary = set()
        for name, row in rows_of_table(self.e, "ambient"):
            is_mirror = self.std.source_roles[name] == "reference_copy"
            tz = self.std.tz_of_site(row["site"])
            day = utc_to_local_day(tz, row["at"])
            key = (row["site"], day, row["kind"])
            if not is_mirror:
                seen_primary.add(key)
        order = 0
        for name, row in rows_of_table(self.e, "ambient"):
            order += 1
            is_mirror = self.std.source_roles[name] == "reference_copy"
            tz = self.std.tz_of_site(row["site"])
            day = utc_to_local_day(tz, row["at"])
            key = (row["site"], day, row["kind"])
            if is_mirror and key in seen_primary:
                continue
            check = checks.get(row["rid"])
            value = row["temp"]
            if check is not None:
                outcome = check[1]["outcome"]
                if outcome == "reject":
                    continue
                if outcome == "retest" and check[1]["temp"] is not None:
                    value = check[1]["temp"]
            store = mirror if is_mirror else primary
            rank = (row["at"], order)
            if key not in store or rank > store[key][0]:
                store[key] = (rank, value)
        out = {}
        for store in (primary, mirror):
            for (site, day, kind), (_rank, value) in store.items():
                out.setdefault((site, day), {})[kind] = value
        result = {}
        for key, kinds in out.items():
            low = kinds.get("min")
            high = kinds.get("max")
            if low is None or high is None:
                continue
            result[key] = (frac(low) + frac(high)) / 2
        return result

    # -- condition telemetry --------------------------------------------
    def _survivors(self, files):
        """FPS-4 4.1: one row survives per asset and interval instant."""
        best = {}
        order = 0
        for name in files:
            for row in self.e.records[name]:
                order += 1
                received = row.get("received_at")
                if received is not None and received > self.freeze:
                    continue
                key = (row["asset"], row["at"])
                rank = (row["seq"], order)
                if key not in best or rank > best[key][0]:
                    best[key] = (rank, row)
        return {key: value[1] for key, value in best.items()}

    def _gapfills(self, files, present):
        """FPS-4 2.6: resend rows for intervals the gateways never shipped."""
        best = {}
        for order, name in enumerate(files):
            for row in self.e.records[name]:
                if not row["gapfill"]:
                    continue
                key = (row["asset"], row["at"])
                if key in present:
                    continue
                rank = (row["seq"], order)
                if key not in best or rank > best[key][0]:
                    best[key] = (rank, row)
        return {key: value[1] for key, value in best.items()}

    def _sensor_index(self):
        moves = {}
        for index, (_name, row) in enumerate(
                rows_of_table(self.e, "sensor_move")):
            moves.setdefault((row["asset"], row["channel"]), []).append(
                (row["at"], index, row))
        index = {}
        for key, items in moves.items():
            items.sort(key=lambda item: (item[0], item[1]))
            serial = None
            history = []
            for at, _order, row in items:
                if row["action"] == "install":
                    serial = row["serial"]
                elif row["action"] == "remove":
                    if serial == row["serial"]:
                        serial = None
                else:
                    raise BuildError("unknown sensor move %r"
                                     % (row["action"],))
                history.append((at, serial))
            index[key] = history
        return index

    def sensor_at(self, key, epoch):
        serial = None
        for at, value in self._sensors.get(key, ()):
            if at > epoch:
                break
            serial = value
        return serial

    def _certificate_index(self):
        """FPS-4 4.3 with the pending list of 2.6."""
        reviews = {}
        for index, (_name, row) in enumerate(
                rows_of_table(self.e, "cert_review")):
            if row["at"] > self.freeze:
                continue
            key = row["cert_no"]
            rank = (row["at"], index)
            if key not in reviews or rank > reviews[key][0]:
                reviews[key] = (rank, row["outcome"])
        pending = {}
        for _name, row in rows_of_table(self.e, "cert_pending"):
            pending.setdefault(row["cert_no"], []).append(row)
        index = {}
        for order, (_name, row) in enumerate(rows_of_table(self.e, "cert")):
            if row["recorded_at"] > self.freeze:
                continue
            entry = reviews.get(row["cert_no"])
            if entry is not None and entry[1] == "revoke":
                continue
            gain, offset = row["gain"], row["offset"]
            effective_from = row["effective_from"]
            if row["status"] == "see_pending":
                rows = pending.get(row["cert_no"]) or []
                chosen = None
                for candidate in rows:
                    if candidate["approved_at"] is None:
                        continue
                    if candidate["approved_at"] > self.freeze:
                        continue
                    chosen = candidate
                    break
                if chosen is None:
                    continue
                gain = chosen["gain"]
                offset = chosen["offset"]
                effective_from = chosen["effective_from"]
            elif row["status"] != "approved":
                continue
            index.setdefault(row["serial"], []).append(
                (effective_from, row["rev"], order, gain, offset))
        for rows in index.values():
            rows.sort(key=lambda item: (item[0], item[1], item[2]))
        return index

    def certificate_at(self, serial, epoch):
        found = None
        for effective_from, _rev, _order, gain, offset in \
                self._certs.get(serial, ()):
            if effective_from > epoch:
                break
            found = (gain, offset)
        return found

    def _fault_index(self):
        index = {}
        for _name, row in rows_of_table(self.e, "fault_window"):
            if row["decision"] != "accepted" or row["decided_at"] > self.freeze:
                continue
            index.setdefault((row["asset"], row["channel"]), []).append(
                (row["start"], row["end"]))
        return index

    def _envelope_index(self):
        index = {}
        for order, (_name, row) in enumerate(
                rows_of_table(self.e, "envelope")):
            if row["status"] != "active":
                continue
            index.setdefault((row["asset"], row["channel"]), []).append(
                (row["effective_from"], order, row["lo"], row["hi"]))
        for rows in index.values():
            rows.sort(key=lambda item: (item[0], item[1]))
        return index

    def envelope_at(self, key, epoch):
        found = None
        for effective_from, _order, low, high in self._envelopes.get(key, ()):
            if effective_from > epoch:
                break
            found = (low, high)
        return found

    def _telemetry_files(self):
        """The gateway, historian, backfill and resend sources."""
        gateways = []
        historians = []
        backfill = []
        resend = []
        for name in sorted(self.e.segment_files):
            tables = self.std.tables.get(name) or []
            if "cm" in tables:
                gateways.append(name)
            elif "resend" in tables:
                resend.append(name)
            elif "hist" in tables:
                if any(field == "received_at"
                       for field, _type in self.e.fields_of(name, "hist")):
                    backfill.append(name)
                else:
                    historians.append(name)
        return gateways, historians + backfill, resend

    def _readings(self):
        """Every calibrated reading, grouped per asset and local day."""
        gateways, historians, resend = self._telemetry_files()
        cm = self._survivors(gateways)
        cm.update(self._gapfills(resend, cm))
        hist = self._survivors(historians)
        self._sensors = self._sensor_index()
        self._certs = self._certificate_index()
        self._faults = self._fault_index()
        self._envelopes = self._envelope_index()
        usable = {}
        quarantined = {}
        for group, channels in ((cm, CM_CHANNELS), (hist, HIST_CHANNELS)):
            for (asset, at), row in group.items():
                if asset not in self.fleet.timeline:
                    continue
                day = None
                for field, channel in channels:
                    raw = row[field]
                    if raw is None:
                        continue
                    serial = self.sensor_at((asset, channel), at)
                    if serial is None:
                        continue
                    cert = self.certificate_at(serial, at)
                    if cert is None:
                        continue
                    if self._in_fault(asset, channel, at):
                        continue
                    places = CHANNEL_PLACES[channel]
                    value = decimal_places(cert[0] * raw + cert[1], places)
                    if day is None:
                        day = self.fleet.local_day(asset, at)
                    window = self.envelope_at((asset, channel), at)
                    if window is not None and (value < window[0]
                                               or value > window[1]):
                        quarantined[(asset, day)] = \
                            quarantined.get((asset, day), 0) + 1
                        continue
                    usable.setdefault((asset, day), {}).setdefault(
                        channel, []).append(value)
        return usable, quarantined

    def _in_fault(self, asset, channel, at):
        for start, end in self._faults.get((asset, channel), ()):
            if start <= at < end:
                return True
        return False

    # -- availability ---------------------------------------------------
    def _embargo_index(self):
        best = {}
        for index, (_name, row) in enumerate(rows_of_table(self.e, "embargo")):
            if row["set_at"] > self.freeze:
                continue
            month = row["month"]
            year, mon, dayofmonth = civil_from_days(month)
            if dayofmonth != 1:
                continue
            key = (row["asset"], (year, mon))
            rank = (row["rev"], index)
            if key not in best or rank > best[key][0]:
                best[key] = (rank, row["flag"])
        return {key: value for key, (_rank, value) in best.items()}

    def _outage_index(self):
        index = {}
        for _name, row in rows_of_table(self.e, "outage"):
            if row["status"] != "logged":
                continue
            index.setdefault(row["asset"], []).append((row["start"],
                                                       row["end"]))
        return index

    def _standby_index(self):
        best = {}
        for index, (_name, row) in enumerate(rows_of_table(self.e, "standby")):
            key = row["rid"]
            rank = (row["seq"], index)
            if key not in best or rank > best[key][0]:
                best[key] = (rank, row)
        index = {}
        for _rank, row in best.values():
            if row["status"] != "confirmed":
                continue
            index.setdefault(row["asset"], []).append((row["start"],
                                                       row["end"]))
        return index

    def _hold_index(self):
        """FPS-4 2.6: the review_hold flag of the KP-23 export, nothing else."""
        holds = {}
        for _name, row in rows_of_table(self.e, "kp23_label"):
            if row["review_hold"]:
                holds[(row["asset"], row["day"])] = True
        return holds

    @staticmethod
    def _coverage(windows, start, end):
        spans = []
        for low, high in windows:
            low = max(low, start)
            high = min(high, end)
            if high > low:
                spans.append((low, high))
        spans.sort()
        total = 0
        current = None
        for low, high in spans:
            if current is None:
                current = [low, high]
                continue
            if low <= current[1]:
                current[1] = max(current[1], high)
            else:
                total += current[1] - current[0]
                current = [low, high]
        if current is not None:
            total += current[1] - current[0]
        return total

    def availability(self, asset, day, tz):
        year, mon, _d = civil_from_days(day)
        if self._embargoes.get((asset, (year, mon))):
            return "embargo"
        start = local_to_utc(tz, day * DAY)
        end = local_to_utc(tz, (day + 1) * DAY)
        if self._coverage(self._outages.get(asset, ()), start, end) >= 43200:
            return "outage"
        if self._coverage(self._standbys.get(asset, ()), start, end) >= 43200:
            return "standby"
        if self._holds.get((asset, day)):
            return "hold"
        return "ok"

    # -- alarms ---------------------------------------------------------
    def _alarm_dictionary(self):
        main = {}
        draft = {}
        for order, (name, row) in enumerate(
                rows_of_table(self.e, "alarm_code")):
            target = draft if self.std.source_roles[name] == "reference_copy" \
                else main
            target.setdefault((row["oem"], row["code"]), []).append(
                (row["min_fw"], order, row["class"]))
        return main, draft

    def alarm_class(self, oem, code, major):
        rows = self._dict_main.get((oem, code))
        if rows is None:
            rows = self._dict_draft.get((oem, code))
        if rows is None:
            return None
        best = None
        for min_fw, order, klass in rows:
            if min_fw > major:
                continue
            if best is None or min_fw > best[0] or \
                    (min_fw == best[0] and order < best[1]):
                best = (min_fw, order, klass)
        return None if best is None else best[2]

    def _firmware_index(self):
        index = {}
        for order, (_name, row) in enumerate(rows_of_table(self.e, "firmware")):
            if row["status"] not in ("done", "rolledback"):
                continue
            index.setdefault(row["asset"], []).append(
                (row["at"], order, row["version"]))
        for rows in index.values():
            rows.sort(key=lambda item: (item[0], item[1]))
        return index

    def firmware_major(self, asset, at):
        version = "1.0.0"
        for value, _order, text in self._firmware.get(asset, ()):
            if value > at:
                break
            version = text
        head = version.split(".")[0]
        if not head.isdigit():
            raise BuildError("bad firmware version %r" % (version,))
        return int(head)

    def _alarm_counts(self):
        acks = {}
        for _name, row in rows_of_table(self.e, "alarm_ack"):
            if row["kind"] not in ("nuisance", "test"):
                continue
            if row["acked_at"] > self.freeze:
                continue
            acks.setdefault(row["alarm_rid"], []).append(row["acked_at"])
        shelves = {}
        for _name, row in rows_of_table(self.e, "shelve"):
            if row["status"] != "active":
                continue
            shelves.setdefault((row["asset"], row["code"]), []).append(
                (row["start"], row["end"]))
        self._dict_main, self._dict_draft = self._alarm_dictionary()
        self._firmware = self._firmware_index()
        counts = {}
        for _name, row in rows_of_table(self.e, "alarm"):
            asset = row["asset"]
            if asset not in self.fleet.timeline:
                continue
            at = row["at"]
            state = self.fleet.state_at(asset, at)
            model = state.model or self.fleet.state_at(asset, self.freeze).model
            oem = self.std.models.get(model)
            if oem is None:
                raise BuildError("asset %r has unknown model %r"
                                 % (asset, model))
            major = self.firmware_major(asset, at)
            klass = self.alarm_class(oem, row["code"], major)
            if klass not in ("warning", "trip"):
                continue
            limit = at + 900
            if any(value <= limit for value in acks.get(row["rid"], ())):
                continue
            shelved = False
            for start, end in shelves.get((asset, row["code"]), ()):
                if start <= at < end:
                    shelved = True
                    break
            if shelved:
                continue
            day = self.fleet.local_day(asset, at)
            counts[(asset, day)] = counts.get((asset, day), 0) + 1
        return counts

    # -- sensor daily ---------------------------------------------------
    def sensor_daily(self):
        usable, quarantined = self._readings()
        alarms = self._alarm_counts()
        self._embargoes = self._embargo_index()
        self._outages = self._outage_index()
        self._standbys = self._standby_index()
        self._holds = self._hold_index()
        rows = []
        for asset in self.fleet.assets:
            for day in self.days:
                noon = day * DAY + 43200
                state = self.fleet.state_at(asset, noon)
                if not state.active:
                    continue
                site = state.site
                tz = self.std.tz_of_site(site)
                channels = usable.get((asset, day), {})
                vib = channels.get("vib") or []
                temp = channels.get("temp") or []
                prs = channels.get("prs") or []
                flw = channels.get("flw") or []
                cur = channels.get("cur") or []
                count = len(vib) + len(temp) + len(prs) + len(flw) + len(cur)
                rated = self.rated_flow_at(asset, noon)
                rows.append([
                    asset,
                    date_str(day),
                    site,
                    self.availability(asset, day, tz),
                    self._mean_text(vib, 3),
                    decimal_text(max(vib), 3) if vib else "",
                    self._mean_text(temp, 2),
                    self._mean_text(prs, 3),
                    self._mean_text(flw, 2),
                    self._mean_text(cur, 2),
                    "" if state.setpoint is None
                    else decimal_text(state.setpoint, 3),
                    "" if rated is None else decimal_text(rated, 2),
                    str(alarms.get((asset, day), 0)),
                    str(count),
                    str(quarantined.get((asset, day), 0)),
                ])
        return rows

    @staticmethod
    def _mean_text(values, places):
        if not values:
            return ""
        total = Fraction(0)
        for value in values:
            total += frac(value)
        return fmt_places(total / len(values), places)

    # -- failures -------------------------------------------------------
    def failure_events(self):
        decisions = self._decisions()
        rows = []
        for _name, row in rows_of_table(self.e, "notification"):
            if row["kind"] != "failure":
                continue
            asset = row["asset"]
            decided, pending = decisions.get(row["notif_no"], (None, None))
            status = "unconfirmed"
            mode = row["mode"]
            decided_at = ""
            if decided is not None:
                decision = decided["decision"]
                if decision in ("confirm", "reclassify"):
                    status = "confirmed"
                if decision == "reclassify" and decided["mode"]:
                    mode = decided["mode"]
                decided_at = instant_str(decided["at"])
            pending_decision = ""
            pending_mode = ""
            pending_at = ""
            if pending is not None:
                pending_decision = pending["decision"]
                if pending_decision == "reclassify" and pending["mode"]:
                    pending_mode = pending["mode"]
                pending_at = instant_str(pending["at"])
            rows.append([
                row["notif_no"], asset, instant_str(row["failed_at"]),
                date_str(self.fleet.local_day(asset, row["failed_at"])),
                status, mode or "", decided_at,
                pending_decision, pending_mode, pending_at,
            ])
        rows.sort(key=lambda row: row[0])
        return rows

    def _decisions(self):
        """FPS-4 7.1 and 7.2: the deciding and the deferred decision."""
        candidates = {}
        for order, (_name, row) in enumerate(rows_of_table(self.e, "rca")):
            if row["decided_at"] > self.freeze:
                continue
            candidates.setdefault(row["notif_no"], []).append({
                "at": row["decided_at"], "decision": row["decision"],
                "mode": row["mode"], "amendment": 0, "rank": row["rev"],
                "order": order})
        best = {}
        for order, (_name, row) in enumerate(
                rows_of_table(self.e, "amendment")):
            key = row["rid"]
            rank = (row["seq"], order)
            if key not in best or rank > best[key][0]:
                best[key] = (rank, row, order)
        deferred = {}
        for _rank, row, order in best.values():
            if row["status"] != "confirmed":
                continue
            entry = {"at": row["amended_at"], "decision": row["decision"],
                     "mode": row["mode"], "amendment": 1, "rank": row["seq"],
                     "order": order}
            if row["amended_at"] > self.freeze:
                key = row["notif_no"]
                current = deferred.get(key)
                if current is None or self._decision_rank(entry) > \
                        self._decision_rank(current):
                    deferred[key] = entry
            else:
                candidates.setdefault(row["notif_no"], []).append(entry)
        out = {}
        keys = set(candidates) | set(deferred)
        for key in keys:
            rows = candidates.get(key) or []
            winner = None
            for entry in rows:
                if winner is None or self._decision_rank(entry) > \
                        self._decision_rank(winner):
                    winner = entry
            out[key] = (winner, deferred.get(key))
        return out

    @staticmethod
    def _decision_rank(entry):
        return (entry["at"], entry["amendment"], entry["rank"],
                entry["order"])

    # -- maintenance ----------------------------------------------------
    def maintenance_log(self):
        rows = []
        for asset, at, kind, ref in self._services():
            rows.append([asset, instant_str(at),
                         date_str(self.fleet.local_day(asset, at)),
                         kind, "", ref])
        for asset, at, iron, ref in self._oil_samples():
            rows.append([asset, instant_str(at),
                         date_str(self.fleet.local_day(asset, at)),
                         "oil", str(iron), ref])
        rows.sort(key=lambda row: (row[0], row[1], row[5]))
        return rows

    def _services(self):
        """FPS-4 7.4: completed work orders become services."""
        revisions = {}
        for index, (_name, row) in enumerate(rows_of_table(self.e, "wo_rev")):
            if row["revised_at"] > self.freeze:
                continue
            key = row["wo_no"]
            rank = (row["rev"], row["revised_at"], index)
            if key not in revisions or rank > revisions[key][0]:
                revisions[key] = (rank, row)
        bookings = {}
        for _name, row in rows_of_table(self.e, "labour"):
            key = row["wo_no"]
            if key not in bookings or row["end"] > bookings[key]:
                bookings[key] = row["end"]
        mirror = {}
        for name, row in rows_of_table(self.e, "work_order"):
            if self.std.source_roles[name] != "reference_copy":
                continue
            mirror.setdefault(row["wo_no"], row["closed_at"])
        out = []
        cutoff = day_num("2025-03-01") * DAY
        for name, row in rows_of_table(self.e, "work_order"):
            if self.std.source_roles[name] != "in_scope":
                continue
            status = row["status"]
            closed_at = row["closed_at"]
            entry = revisions.get(row["wo_no"])
            if entry is not None:
                status = entry[1]["status"]
                closed_at = entry[1]["closed_at"]
            if closed_at is None and row["opened_at"] < cutoff:
                closed_at = mirror.get(row["wo_no"])
            if status != "completed":
                continue
            at = bookings.get(row["wo_no"], closed_at)
            if at is None or at > self.freeze:
                continue
            if row["asset"] not in self.fleet.timeline:
                continue
            out.append((row["asset"], at, row["kind"], row["wo_no"]))
        return out

    def _oil_samples(self):
        """FPS-4 7.5: oil samples with their lab check applied."""
        checks = {}
        for index, (_name, row) in enumerate(rows_of_table(self.e, "oil_qc")):
            if row["at"] > self.freeze:
                continue
            key = row["sample_no"]
            rank = (row["at"], index)
            if key not in checks or rank > checks[key][0]:
                checks[key] = (rank, row)
        out = []
        for _name, row in rows_of_table(self.e, "oil"):
            if row["status"] != "valid" or row["sampled_at"] > self.freeze:
                continue
            iron = row["iron"]
            entry = checks.get(row["sample_no"])
            if entry is not None:
                outcome = entry[1]["outcome"]
                if outcome == "reject":
                    continue
                if outcome == "retest" and entry[1]["iron"] is not None:
                    iron = entry[1]["iron"]
            if row["asset"] not in self.fleet.timeline:
                continue
            out.append((row["asset"], row["sampled_at"],
                        int(round_half_even(iron, 0)), row["sample_no"]))
        return out

    # -- run parameters file --------------------------------------------
    def run_parameters(self):
        sources = []
        for name in self.e.file_names:
            lines = self.e.canonical_lines(name)
            body = ("\n".join(lines) + "\n").encode("utf-8")
            sources.append({
                "file": name,
                "role": self.std.source_roles[name],
                "records": len(lines),
                "digest": hashlib.sha256(body).hexdigest(),
            })
        parameters = {name: value for name, value in self.params.items()
                      if name != "holdout_assets"}
        return {
            "run_id": "KP-24",
            "freeze": instant_str(self.freeze),
            "telemetry_window": [date_str(self.window[0]),
                                 date_str(self.window[1])],
            "parameters": parameters,
            "holdout_assets": list(self.holdout),
            "regions": {site: info["region"]
                        for site, info in self.std.sites.items()},
            "sources": sources,
        }


# --------------------------------------------------------------------------
# writing and reading the delivered files
# --------------------------------------------------------------------------

P1_HEADERS = {
    "asset_registry.csv": [
        "asset_id", "site", "model", "oem", "serial", "commissioned_on",
        "decommissioned_at", "criticality", "setpoint_bar", "rated_flow_m3h",
        "holdout"],
    "sensor_daily.csv": [
        "asset_id", "day", "site", "availability", "vib_mean_mm_s",
        "vib_max_mm_s", "temp_c", "pressure_bar", "flow_m3h", "current_a",
        "setpoint_bar", "rated_flow_m3h", "alarms", "readings", "quarantined"],
    "failure_events.csv": [
        "event_id", "asset_id", "failed_at", "failed_day", "status", "mode",
        "decided_at", "pending_decision", "pending_mode", "pending_at"],
    "maintenance_log.csv": [
        "asset_id", "event_at", "event_day", "kind", "value", "ref"],
    "site_days.csv": [
        "site", "day", "shifts_operating", "operating", "ambient_c"],
}

P1_FILES = ["asset_registry.csv", "failure_events.csv", "maintenance_log.csv",
            "run_parameters.json", "sensor_daily.csv", "site_days.csv"]

P2_FILES = ["bin_edges.json", "class_balance.json", "feature_matrix.json",
            "label_table.json", "quarantine_summary.json", "scaler_stats.json"]

P3_FILES = ["amendment_impact.json", "baseline_metrics.json",
            "drift_report.json", "release_manifest.json",
            "site_allocation.json", "train_ready.json"]


def write_csv(path, header, rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        if len(row) != len(header):
            raise BuildError("%s row has %d cells, expected %d"
                             % (path, len(row), len(header)))
        writer.writerow(row)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(buffer.getvalue())


def write_json(path, obj):
    text = json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text + "\n")


def read_csv(path):
    try:
        with open(path, "r", encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
    except OSError as exc:
        raise InputError("cannot read %s: %s" % (path, exc))
    if not rows:
        raise InputError("%s is empty" % path)
    header = rows[0]
    out = []
    for row in rows[1:]:
        if len(row) != len(header):
            raise InputError("%s has a malformed row" % path)
        out.append(dict(zip(header, row)))
    return header, out


def read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as exc:
        raise InputError("cannot read %s: %s" % (path, exc))
    except ValueError as exc:
        raise InputError("%s is not JSON: %s" % (path, exc))


def ensure_directory(path):
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as exc:
        raise InputError("cannot create %s: %s" % (path, exc))


def require_files(directory, names):
    if not os.path.isdir(directory):
        raise InputError("%s is not a directory" % directory)
    for name in names:
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            raise InputError("%s lacks %s" % (directory, name))
        if not os.access(path, os.R_OK):
            raise InputError("%s is not readable" % path)


def phase1(data_dir, out_dir):
    """Decode and reconcile the estate into the six phase 1 files."""
    if not os.path.isdir(data_dir):
        raise InputError("%s is not a directory" % data_dir)
    estate = Estate(data_dir)
    builder = Phase1(estate)
    tables = {
        "asset_registry.csv": builder.asset_registry(),
        "sensor_daily.csv": builder.sensor_daily(),
        "failure_events.csv": builder.failure_events(),
        "maintenance_log.csv": builder.maintenance_log(),
        "site_days.csv": builder.site_days(),
    }
    parameters = builder.run_parameters()
    if sorted(list(tables) + ["run_parameters.json"]) != P1_FILES:
        raise BuildError("phase 1 writes the wrong files")
    ensure_directory(out_dir)
    for name, rows in tables.items():
        write_csv(os.path.join(out_dir, name), P1_HEADERS[name], rows)
    write_json(os.path.join(out_dir, "run_parameters.json"), parameters)


# --------------------------------------------------------------------------
# lineage: the upstream digest and controls of FPS-4 13.1
# --------------------------------------------------------------------------

FEATURES = ["vib_mean_7d", "vib_max_7d", "temp_rise_7d", "pressure_dev_3d",
            "flow_ratio_7d", "current_7d", "days_since_service", "age_days",
            "iron_ppm", "alarms_7d"]

INT_FEATURES = {"days_since_service", "age_days", "iron_ppm", "alarms_7d"}

EXCLUSION_REASONS = ["non_operating", "embargo", "outage", "standby", "hold",
                     "low_coverage", "blackout", "maintenance", "purge"]

SPLITS = ["train", "val", "test"]

CSV_CONTROLS = {
    "asset_registry.csv": ("rated_flow_m3h", ("asset_id",)),
    "sensor_daily.csv": ("readings", ("asset_id", "day")),
    "failure_events.csv": (None, ("event_id",)),
    "maintenance_log.csv": ("value", ("ref",)),
    "site_days.csv": ("shifts_operating", ("site", "day")),
}


def sum_text(values):
    """Plain decimal text of a sum of decimal cells."""
    total = Decimal(0)
    for value in values:
        if value in (None, ""):
            continue
        total += Decimal(value)
    return str(total)


class Upstream:
    """The files a phase read, with their digest and controls."""

    def __init__(self):
        self.labels = []
        self.digests = {}
        self.controls = {}
        self.p1 = {}
        self.p2 = {}

    def read_phase1(self, directory):
        require_files(directory, P1_FILES)
        for name in P1_FILES:
            path = os.path.join(directory, name)
            label = "p1/" + name
            self.labels.append(label)
            self.digests[label] = file_digest(path)
            if name.endswith(".csv"):
                header, rows = read_csv(path)
                expected = P1_HEADERS[name]
                if header != expected:
                    raise InputError("%s has unexpected columns" % path)
                self.p1[name] = rows
                self.controls[label] = csv_control(name, rows)
            else:
                data = read_json(path)
                self.p1[name] = data
                self.controls[label] = run_parameters_control(data, path)
        return self

    def read_phase2(self, directory):
        require_files(directory, P2_FILES)
        for name in P2_FILES:
            path = os.path.join(directory, name)
            label = "p2/" + name
            self.labels.append(label)
            self.digests[label] = file_digest(path)
            data = read_json(path)
            self.p2[name] = data
            self.controls[label] = phase2_control(name, data, path)
        return self

    def digest(self):
        digest = hashlib.sha256()
        for label in sorted(self.labels):
            digest.update(("%s\n%s\n" % (label, self.digests[label]))
                          .encode("utf-8"))
        return digest.hexdigest()

    def lineage(self):
        return {"upstream_digest": self.digest(),
                "upstream_controls": {label: self.controls[label]
                                      for label in self.labels}}


def file_digest(path):
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError as exc:
        raise InputError("cannot read %s: %s" % (path, exc))


def csv_control(name, rows):
    column, key_columns = CSV_CONTROLS[name]
    if name == "failure_events.csv":
        total = str(sum(1 for row in rows if row["status"] == "confirmed"))
    else:
        total = sum_text([row[column] for row in rows])
    last = ""
    if rows:
        last = "|".join(rows[-1][column] for column in key_columns)
    return {"rows": len(rows), "total": total, "last_key": last}


def run_parameters_control(data, path):
    sources = data.get("sources")
    if not isinstance(sources, list):
        raise InputError("%s has no sources" % path)
    total = 0
    for source in sources:
        total += int(source["records"])
    last = sources[-1]["file"] if sources else ""
    return {"rows": len(sources), "total": str(total), "last_key": last}


def phase2_control(name, data, path):
    if name in ("label_table.json", "feature_matrix.json"):
        rows = data.get("rows")
        if not isinstance(rows, list):
            raise InputError("%s has no rows" % path)
        column = "label" if name == "label_table.json" else "alarms_7d"
        total = Decimal(0)
        for row in rows:
            value = row.get(column)
            if value is None:
                continue
            total += Decimal(str(value))
        last = ""
        if rows:
            last = "%s|%s" % (rows[-1]["asset_id"], rows[-1]["day"])
        return {"rows": len(rows), "total": str(total), "last_key": last}
    if name == "scaler_stats.json":
        features = data["features"]
        total = sum(int(features[key]["n"]) for key in features)
        names = sorted(features)
        return {"rows": len(features), "total": str(total),
                "last_key": names[-1] if names else ""}
    if name == "bin_edges.json":
        features = data["features"]
        total = sum(len(features[key]) for key in features)
        names = sorted(features)
        return {"rows": len(features), "total": str(total),
                "last_key": names[-1] if names else ""}
    if name == "class_balance.json":
        splits = data["splits"]
        total = sum(int(splits[key]["rows"]) for key in splits)
        names = sorted(splits)
        return {"rows": len(splits), "total": str(total),
                "last_key": names[-1] if names else ""}
    if name == "quarantine_summary.json":
        sites = data["sites"]
        total = sum(int(sites[key]["samples_kept"]) for key in sites)
        names = sorted(sites)
        return {"rows": len(sites), "total": str(total),
                "last_key": names[-1] if names else ""}
    raise BuildError("no control for %s" % name)


# --------------------------------------------------------------------------
# phase 2: samples, labels, features and fitted statistics
# --------------------------------------------------------------------------

def cell_decimal(value):
    """A CSV cell as a Decimal, or none when the cell is empty."""
    return None if value == "" else Decimal(value)


class Phase2:
    """Builds the samples, features and statistics from phase 1 files."""

    def __init__(self, upstream):
        self.up = upstream
        parameters = upstream.p1["run_parameters.json"]
        self.params = parameters["parameters"]
        self.holdout = set(parameters["holdout_assets"])
        self.regions = parameters["regions"]
        self.sample_start = day_num(self.text_param("sample_start"))
        self.sample_end = day_num(self.text_param("sample_end"))
        self.train_end = day_num(self.text_param("train_end"))
        self.val_end = day_num(self.text_param("val_end"))
        self.horizon = self.int_param("horizon_days")
        self.blackout = self.int_param("blackout_days")
        self.min_readings = self.int_param("min_readings")
        self.iron_lookback = self.int_param("iron_lookback_days")
        self.assets = {}
        for row in upstream.p1["asset_registry.csv"]:
            self.assets[row["asset_id"]] = row
        self.daily = {}
        self.site_quarantine = {}
        for row in upstream.p1["sensor_daily.csv"]:
            day = day_num(row["day"])
            self.daily.setdefault(row["asset_id"], {})[day] = row
            site = row["site"]
            self.site_quarantine[site] = self.site_quarantine.get(site, 0) \
                + int(row["quarantined"])
        self.ambient = {}
        self.operating = {}
        for row in upstream.p1["site_days.csv"]:
            key = (row["site"], day_num(row["day"]))
            self.ambient[key] = cell_decimal(row["ambient_c"])
            self.operating[key] = row["operating"] == "true"
        self.failure_days = {}
        self.events = upstream.p1["failure_events.csv"]
        for row in self.events:
            if row["status"] == "confirmed":
                self.failure_days.setdefault(row["asset_id"], set()).add(
                    day_num(row["failed_day"]))
        self.services = {}
        self.blocking_services = {}
        self.oil = {}
        for row in upstream.p1["maintenance_log.csv"]:
            asset = row["asset_id"]
            day = day_num(row["event_day"])
            if row["kind"] == "oil":
                self.oil.setdefault(asset, []).append(
                    (row["event_at"], day, int(row["value"])))
            else:
                if row["kind"] in SERVICE_KINDS:
                    self.services.setdefault(asset, set()).add(day)
                if row["kind"] in ("overhaul", "impeller"):
                    self.blocking_services.setdefault(asset, set()).add(day)
        for rows in self.oil.values():
            rows.sort()
        self.samples = []
        self.excluded = {}

    def text_param(self, name):
        if name not in self.params:
            raise InputError("run_parameters.json sets no %s" % name)
        return self.params[name].strip()

    def int_param(self, name):
        text = self.text_param(name)
        if not re.match(r"^[+-]?\d+$", text):
            raise InputError("run parameter %s is not an integer" % name)
        return int(text)

    # -- samples --------------------------------------------------------
    def build_samples(self):
        """FPS-4 8.1 and 8.2: the kept samples with split and label."""
        for asset in sorted(self.daily):
            days = self.daily[asset]
            for day in sorted(days):
                if day < self.sample_start or day > self.sample_end:
                    continue
                row = days[day]
                reason = self.exclusion(asset, day, row)
                if reason is not None:
                    site_counts = self.excluded.setdefault(row["site"], {})
                    site_counts[reason] = site_counts.get(reason, 0) + 1
                    continue
                self.samples.append({
                    "asset_id": asset,
                    "day": day,
                    "site": row["site"],
                    "split": self.split_of(asset, day),
                    "label": self.label_of(asset, day),
                })
        return self.samples

    def exclusion(self, asset, day, row):
        key = (row["site"], day)
        if key not in self.operating or not self.operating[key]:
            return "non_operating"
        if row["availability"] != "ok":
            return row["availability"]
        if int(row["readings"]) < self.min_readings:
            return "low_coverage"
        for failure in self.failure_days.get(asset, ()):
            if failure <= day < failure + self.blackout:
                return "blackout"
        services = self.blocking_services.get(asset)
        if services and (day in services or (day - 1) in services):
            return "maintenance"
        if asset not in self.holdout and \
                self.train_end - self.horizon < day <= self.train_end:
            return "purge"
        return None

    def split_of(self, asset, day):
        if asset in self.holdout:
            return "test"
        if day <= self.train_end:
            return "train"
        if day <= self.val_end:
            return "val"
        return "test"

    def label_of(self, asset, day):
        for failure in self.failure_days.get(asset, ()):
            if day < failure <= day + self.horizon:
                return 1
        return 0

    # -- features -------------------------------------------------------
    def features_of(self, asset, day):
        days = self.daily[asset]
        window = [days[value] for value in range(day - 6, day + 1)
                  if value in days]
        short = [days[value] for value in range(day - 2, day + 1)
                 if value in days]
        out = {}
        out["vib_mean_7d"] = self._mean(
            [cell_decimal(row["vib_mean_mm_s"]) for row in window])
        maxima = [cell_decimal(row["vib_max_mm_s"]) for row in window]
        maxima = [value for value in maxima if value is not None]
        out["vib_max_7d"] = max(maxima) if len(maxima) >= 4 else None
        rises = []
        for row in window:
            temp = cell_decimal(row["temp_c"])
            ambient = self.ambient.get((row["site"], day_num(row["day"])))
            if temp is None or ambient is None:
                continue
            rises.append(frac(temp) - frac(ambient))
        out["temp_rise_7d"] = mean(rises) if len(rises) >= 4 else None
        deviations = []
        for row in short:
            pressure = cell_decimal(row["pressure_bar"])
            setpoint = cell_decimal(row["setpoint_bar"])
            if pressure is None or setpoint is None:
                continue
            deviations.append(frac(pressure) - frac(setpoint))
        out["pressure_dev_3d"] = mean(deviations) if len(deviations) >= 2 \
            else None
        ratios = []
        for row in window:
            flow = cell_decimal(row["flow_m3h"])
            rated = cell_decimal(row["rated_flow_m3h"])
            if flow is None or rated is None or rated <= 0:
                continue
            ratios.append(frac(flow) / frac(rated))
        out["flow_ratio_7d"] = mean(ratios) if len(ratios) >= 4 else None
        out["current_7d"] = self._mean(
            [cell_decimal(row["current_a"]) for row in window])
        service = None
        for value in self.services.get(asset, ()):
            if value <= day and (service is None or value > service):
                service = value
        out["days_since_service"] = None if service is None else day - service
        registry = self.assets.get(asset)
        if registry is None:
            raise InputError("asset %s is not in the asset registry" % asset)
        out["age_days"] = day - day_num(registry["commissioned_on"])
        iron = None
        for _at, oil_day, value in self.oil.get(asset, ()):
            if oil_day <= day and day - oil_day < self.iron_lookback:
                iron = value
        out["iron_ppm"] = iron
        total = 0
        for value in range(day - 6, day + 1):
            row = days.get(value)
            if row is not None:
                total += int(row["alarms"])
        out["alarms_7d"] = total
        return out

    @staticmethod
    def _mean(values):
        """The mean of the window values, or none when too few."""
        kept = [value for value in values if value is not None]
        if len(kept) < 4:
            return None
        return mean(kept)

    def feature_rows(self):
        rows = []
        for sample in self.samples:
            values = self.features_of(sample["asset_id"], sample["day"])
            rows.append(values)
        return rows

    # -- statistics -----------------------------------------------------
    def scaler_stats(self, rows):
        out = {}
        for name in FEATURES:
            values = [frac(row[name]) for row in rows
                      if row[name] is not None]
            if len(values) < 2:
                out[name] = {"n": len(values), "mean": None, "std": None}
                continue
            average = mean(values)
            variance = Fraction(0)
            for value in values:
                variance += (value - average) ** 2
            variance = variance / (len(values) - 1)
            out[name] = {
                "n": len(values),
                "mean": fmt_places(average, 6),
                "std": fmt_places(sqrt_frac(variance, 6), 6),
            }
        return out

    def class_balance(self, samples):
        splits = {}
        for name in SPLITS:
            chosen = [s for s in samples if s["split"] == name]
            positives = sum(1 for s in chosen if s["label"] == 1)
            negatives = len(chosen) - positives
            prevalence = Fraction(positives, len(chosen)) if chosen \
                else Fraction(0)
            splits[name] = {
                "rows": len(chosen),
                "positives": positives,
                "negatives": negatives,
                "prevalence": fmt_places(prevalence, 6),
            }
        train = splits["train"]
        weights = {}
        for key, count in (("positive", train["positives"]),
                           ("negative", train["negatives"])):
            if count:
                weights[key] = fmt_places(
                    Fraction(train["rows"], 2 * count), 6)
            else:
                weights[key] = None
        return {"splits": splits, "class_weights": weights}

    def bin_edges(self, rows):
        out = {}
        for name in FEATURES:
            values = sorted(frac(row[name]) for row in rows
                            if row[name] is not None)
            if len(values) < 10:
                out[name] = []
                continue
            edges = []
            for k in range(1, 10):
                position = -(-k * len(values) // 10)
                value = values[position - 1]
                if name in INT_FEATURES:
                    edges.append(str(int(value)))
                else:
                    edges.append(fmt_places(value, 4))
            out[name] = edges
        return out

    def quarantine_summary(self):
        sites = {}
        for site, quarantined in self.site_quarantine.items():
            sites[site] = {
                "readings_quarantined": quarantined,
                "samples_kept": 0,
                "excluded": {reason: 0 for reason in EXCLUSION_REASONS},
            }
        for sample in self.samples:
            sites[sample["site"]]["samples_kept"] += 1
        for site, counts in self.excluded.items():
            for reason, count in counts.items():
                if reason not in EXCLUSION_REASONS:
                    raise BuildError("unknown exclusion %r" % (reason,))
                sites[site]["excluded"][reason] = count
        return {"sites": sites}


def feature_text(name, value):
    if value is None:
        return None
    if name in INT_FEATURES:
        return int(value)
    return fmt_places(value, 4)


def phase2(p1_dir, out_dir):
    """Build the samples, features and statistics of phase 2."""
    upstream = Upstream().read_phase1(p1_dir)
    builder = Phase2(upstream)
    samples = builder.build_samples()
    rows = builder.feature_rows()
    lineage = upstream.lineage()
    label_rows = [{"asset_id": s["asset_id"], "day": date_str(s["day"]),
                   "split": s["split"], "label": s["label"]}
                  for s in samples]
    matrix_rows = []
    for sample, values in zip(samples, rows):
        entry = {"asset_id": sample["asset_id"], "day": date_str(sample["day"])}
        for name in FEATURES:
            entry[name] = feature_text(name, values[name])
        matrix_rows.append(entry)
    train_rows = [values for sample, values in zip(samples, rows)
                  if sample["split"] == "train"]
    files = {
        "label_table.json": {"rows": label_rows},
        "feature_matrix.json": {"features": list(FEATURES),
                                "rows": matrix_rows},
        "scaler_stats.json": {"fit_split": "train",
                              "features": builder.scaler_stats(train_rows)},
        "class_balance.json": builder.class_balance(samples),
        "quarantine_summary.json": builder.quarantine_summary(),
        "bin_edges.json": {"features": builder.bin_edges(train_rows)},
    }
    if sorted(files) != P2_FILES:
        raise BuildError("phase 2 writes the wrong files")
    ensure_directory(out_dir)
    for name, body in files.items():
        body = dict(body)
        body.update(lineage)
        write_json(os.path.join(out_dir, name), body)


# --------------------------------------------------------------------------
# phase 3: training rows and the release reports
# --------------------------------------------------------------------------

class Phase3:
    """Builds the standardised rows and the reports of phase 3."""

    def __init__(self, upstream):
        self.up = upstream
        parameters = upstream.p1["run_parameters.json"]
        self.params = parameters["parameters"]
        self.regions = parameters["regions"]
        self.train_end = day_num(self.text_param("train_end"))
        self.half_life = self.int_param("decay_half_life_days")
        self.weight_cap = Decimal(self.text_param("asset_weight_cap"))
        self.horizon = self.int_param("horizon_days")
        self.budget = self.int_param("review_budget")
        self.site_cap_share = Decimal(self.text_param("site_cap_share"))
        self.region_cap_share = Decimal(self.text_param("region_cap_share"))
        self.score_bias = Decimal(self.text_param("score_bias"))
        self.score_weights = {}
        for name in FEATURES:
            self.score_weights[name] = Decimal(
                self.text_param("score_weight_" + name))
        self.criticality = {}
        for row in upstream.p1["asset_registry.csv"]:
            self.criticality[row["asset_id"]] = row["criticality"]
        self.site_of = {}
        for row in upstream.p1["sensor_daily.csv"]:
            self.site_of[(row["asset_id"], row["day"])] = row["site"]
        self.labels = upstream.p2["label_table.json"]["rows"]
        self.matrix = upstream.p2["feature_matrix.json"]["rows"]
        if len(self.labels) != len(self.matrix):
            raise InputError("the label table and feature matrix differ")
        self.scaler = upstream.p2["scaler_stats.json"]["features"]
        self.balance = upstream.p2["class_balance.json"]
        self.edges = upstream.p2["bin_edges.json"]["features"]
        self.events = upstream.p1["failure_events.csv"]

    def text_param(self, name):
        if name not in self.params:
            raise InputError("run_parameters.json sets no %s" % name)
        return self.params[name].strip()

    def int_param(self, name):
        text = self.text_param(name)
        if not re.match(r"^[+-]?\d+$", text):
            raise InputError("run parameter %s is not an integer" % name)
        return int(text)

    def crit_multiplier(self, asset):
        code = self.criticality.get(asset)
        if not code:
            raise InputError("asset %s has no criticality" % asset)
        return Decimal(self.text_param("crit_multiplier_" + code))

    # -- standardised rows ----------------------------------------------
    def standardise(self, values):
        out = {}
        for name in FEATURES:
            value = values.get(name)
            stats = self.scaler.get(name)
            if value is None or stats is None or stats["std"] is None:
                out[name] = None
                continue
            std = Fraction(Decimal(stats["std"]))
            if std == 0:
                out[name] = None
                continue
            mean_value = Fraction(Decimal(stats["mean"]))
            out[name] = quantize((frac_feature(name, value) - mean_value)
                                 / std, 4)
        return out

    def train_ready(self):
        rows = []
        weights_used = {}
        for label_row, feature_row in zip(self.labels, self.matrix):
            if label_row["asset_id"] != feature_row["asset_id"] or \
                    label_row["day"] != feature_row["day"]:
                raise InputError("the label table and feature matrix differ")
            z = self.standardise(feature_row)
            split = label_row["split"]
            if split == "train":
                weight = self.train_weight(label_row, weights_used)
            else:
                weight = Decimal(1)
            rows.append({
                "asset_id": label_row["asset_id"],
                "day": label_row["day"],
                "split": split,
                "label": label_row["label"],
                "z": {name: (None if z[name] is None
                             else fmt_places(z[name], 4))
                      for name in FEATURES},
                "sample_weight": fmt_places(weight, 6),
                "__z__": z,
            })
        return rows

    def train_weight(self, label_row, used):
        """FPS-4 11.2: class weight, recency and criticality under the cap."""
        key = "positive" if label_row["label"] == 1 else "negative"
        class_weight = self.balance["class_weights"][key]
        if class_weight is None:
            raise InputError("class_balance.json lacks the %s weight" % key)
        age = self.train_end - day_num(label_row["day"])
        recency = quantize(power_half(Fraction(age, self.half_life)), 6)
        weight = quantize(frac(Decimal(class_weight)) * recency
                          * frac(self.crit_multiplier(label_row["asset_id"])),
                          6)
        asset = label_row["asset_id"]
        spent = used.get(asset, Fraction(0))
        remaining = frac(self.weight_cap) - spent
        if remaining < 0:
            remaining = Fraction(0)
        if weight > remaining:
            weight = remaining
        used[asset] = spent + weight
        return weight

    # -- baseline -------------------------------------------------------
    def score(self, z):
        total = frac(self.score_bias)
        for name in FEATURES:
            value = z.get(name)
            if value is None:
                continue
            total += frac(self.score_weights[name]) * value
        return quantize(total, 6)

    def baseline_metrics(self, rows):
        scored = {"val": [], "test": []}
        for row in rows:
            if row["split"] not in scored:
                continue
            scored[row["split"]].append(
                (self.score(row["__z__"]), row["label"]))
        val = scored["val"]
        test = scored["test"]
        threshold, best_f1 = self.pick_threshold(val)
        tp, fp, fn, tn = confusion(test, threshold)
        precision = ratio(tp, tp + fp)
        recall = ratio(tp, tp + fn)
        f1 = f1_score(precision, recall)
        return {
            "val": {
                "rows": len(val),
                "positives": sum(1 for _s, label in val if label == 1),
                "auc": fmt_places(auc_score(val), 6),
                "threshold": fmt_places(threshold, 6),
                "f1": fmt_places(best_f1, 6),
            },
            "test": {
                "rows": len(test),
                "positives": sum(1 for _s, label in test if label == 1),
                "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                "auc": fmt_places(auc_score(test), 6),
                "precision": fmt_places(precision, 6),
                "recall": fmt_places(recall, 6),
                "f1": fmt_places(f1, 6),
            },
        }

    @staticmethod
    def pick_threshold(rows):
        best = None
        for threshold in sorted({score for score, _label in rows},
                                reverse=True):
            tp, fp, fn, _tn = confusion(rows, threshold)
            value = f1_score(ratio(tp, tp + fp), ratio(tp, tp + fn))
            if best is None or value > best[1]:
                best = (threshold, value)
        if best is None:
            return Fraction(0), Fraction(0)
        return best

    # -- drift ----------------------------------------------------------
    def drift_report(self):
        splits = {"train": [], "test": []}
        for label_row, feature_row in zip(self.labels, self.matrix):
            if label_row["split"] in splits:
                splits[label_row["split"]].append(feature_row)
        out = {}
        for name in FEATURES:
            edges = [Fraction(Decimal(text)) for text in self.edges[name]]
            shares = {}
            nulls = {}
            for split, rows in splits.items():
                counts = [0] * (len(edges) + 1)
                empty = 0
                for row in rows:
                    value = row.get(name)
                    if value is None:
                        empty += 1
                        continue
                    value = frac_feature(name, value)
                    index = 0
                    for edge in edges:
                        if value > edge:
                            index += 1
                    counts[index] += 1
                total = sum(counts)
                shares[split] = [
                    (Fraction(count, total) if total else Fraction(0))
                    for count in counts]
                nulls[split] = Fraction(empty, len(rows)) if rows \
                    else Fraction(0)
            psi = Fraction(0)
            floor = Fraction(1, 10000)
            for index in range(len(edges) + 1):
                train_share = shares["train"][index]
                test_share = shares["test"][index]
                train_share = floor if train_share == 0 else train_share
                test_share = floor if test_share == 0 else test_share
                psi += (test_share - train_share) * \
                    ln_fraction(test_share / train_share)
            out[name] = {
                "psi": fmt_places(psi, 6),
                "null_share_train": fmt_places(nulls["train"], 6),
                "null_share_test": fmt_places(nulls["test"], 6),
            }
        return {"features": out}

    # -- allocation -----------------------------------------------------
    def site_allocation(self):
        """FPS-4 12.1 to 12.3: the review budget under its caps."""
        positives = {site: 0 for site in self.regions}
        for label_row in self.labels:
            if label_row["split"] != "train" or label_row["label"] != 1:
                continue
            site = self.site_of.get((label_row["asset_id"], label_row["day"]))
            if site is None:
                raise InputError("no asset day for %s %s"
                                 % (label_row["asset_id"], label_row["day"]))
            positives[site] = positives.get(site, 0) + 1
        total = sum(positives.values())
        site_cap = int(frac(self.site_cap_share) * self.budget)
        region_cap = int(frac(self.region_cap_share) * self.budget)
        quotas = {}
        for site, count in positives.items():
            quotas[site] = Fraction(self.budget * count, total) if total \
                else Fraction(0)
        allocated = {site: 0 for site in positives}
        region_used = {}
        order = sorted(positives, key=lambda site: (-quotas[site], site))
        for site in order:
            whole = int(quotas[site])
            region = self.regions[site]
            room = min(site_cap, region_cap - region_used.get(region, 0))
            take = max(min(whole, room), 0)
            allocated[site] = take
            region_used[region] = region_used.get(region, 0) + take
        left = self.budget - sum(allocated.values())
        candidates = [site for site in positives if positives[site] > 0]
        candidates.sort(key=lambda site: (-(quotas[site] - int(quotas[site])),
                                          site))
        while left > 0:
            moved = False
            for site in candidates:
                if left <= 0:
                    break
                region = self.regions[site]
                if allocated[site] >= site_cap:
                    continue
                if region_used.get(region, 0) >= region_cap:
                    continue
                allocated[site] += 1
                region_used[region] = region_used.get(region, 0) + 1
                left -= 1
                moved = True
            if not moved:
                break
        sites = {}
        for site in sorted(positives):
            sites[site] = {
                "region": self.regions[site],
                "train_positives": positives[site],
                "allocated": allocated[site],
                "quota": fmt_places(quotas[site], 4),
                "capped": allocated[site] < int(quotas[site]),
            }
        return {
            "budget": self.budget,
            "site_cap": site_cap,
            "region_cap": region_cap,
            "unallocated": left,
            "sites": sites,
        }

    # -- amendments -----------------------------------------------------
    def amendment_impact(self):
        """FPS-4 12.4: the labels the deferred amendments would give."""
        pending = [row for row in self.events if row["pending_decision"]]
        after = {}
        for row in self.events:
            status = row["status"]
            if row["pending_decision"]:
                status = "confirmed" if row["pending_decision"] in \
                    ("confirm", "reclassify") else "unconfirmed"
            if status == "confirmed":
                after.setdefault(row["asset_id"], set()).add(
                    day_num(row["failed_day"]))
        changes = []
        by_split = {name: {"flipped_up": 0, "flipped_down": 0}
                    for name in SPLITS}
        for label_row in self.labels:
            asset = label_row["asset_id"]
            day = day_num(label_row["day"])
            new_label = 0
            for failure in after.get(asset, ()):
                if day < failure <= day + self.horizon:
                    new_label = 1
                    break
            if new_label == label_row["label"]:
                continue
            changes.append({
                "asset_id": asset,
                "day": label_row["day"],
                "split": label_row["split"],
                "old_label": label_row["label"],
                "new_label": new_label,
            })
            key = "flipped_up" if new_label == 1 else "flipped_down"
            by_split.setdefault(label_row["split"],
                                {"flipped_up": 0, "flipped_down": 0})[key] += 1
        changes.sort(key=lambda item: (item["asset_id"], item["day"]))
        return {
            "events_with_pending_amendment": len(pending),
            "label_changes": changes,
            "by_split": by_split,
        }

    def release_manifest(self, rows):
        counts = {name: 0 for name in SPLITS}
        for row in rows:
            counts[row["split"]] = counts.get(row["split"], 0) + 1
        return {
            "run_id": "KP-24",
            "files": dict(self.up.digests),
            "rows": counts,
            "features": list(FEATURES),
        }


def frac_feature(name, value):
    if name in INT_FEATURES:
        return Fraction(int(value))
    return Fraction(Decimal(value))


def power_half(exponent):
    """0.5 to the power of an exact fraction."""
    value = Decimal("0.5") ** (Decimal(exponent.numerator)
                               / Decimal(exponent.denominator))
    return Fraction(value)


def ln_fraction(value):
    return Fraction((Decimal(value.numerator) / Decimal(value.denominator)).ln())


def confusion(rows, threshold):
    tp = fp = fn = tn = 0
    for score, label in rows:
        predicted = score >= threshold
        if label == 1 and predicted:
            tp += 1
        elif label != 1 and predicted:
            fp += 1
        elif label == 1:
            fn += 1
        else:
            tn += 1
    return tp, fp, fn, tn


def ratio(top, bottom):
    if bottom == 0:
        return Fraction(0)
    return Fraction(top, bottom)


def f1_score(precision, recall):
    if precision + recall == 0:
        return Fraction(0)
    return 2 * precision * recall / (precision + recall)


def auc_score(rows):
    """The rank sum AUC with average ranks for ties (FPS-4 11.3)."""
    positives = sum(1 for _score, label in rows if label == 1)
    negatives = len(rows) - positives
    if positives == 0 or negatives == 0:
        return Fraction(0)
    ordered = sorted(rows, key=lambda item: item[0])
    ranks = {}
    index = 0
    while index < len(ordered):
        end = index
        while end + 1 < len(ordered) and ordered[end + 1][0] == ordered[index][0]:
            end += 1
        average = Fraction((index + 1) + (end + 1), 2)
        ranks[ordered[index][0]] = average
        index = end + 1
    total = Fraction(0)
    for score, label in rows:
        if label == 1:
            total += ranks[score]
    return (total - Fraction(positives * (positives + 1), 2)) / \
        Fraction(positives * negatives)


def phase3(p1_dir, p2_dir, out_dir):
    """Build the training rows and the reports of phase 3."""
    upstream = Upstream().read_phase1(p1_dir).read_phase2(p2_dir)
    builder = Phase3(upstream)
    rows = builder.train_ready()
    lineage = upstream.lineage()
    ready = {"features": list(FEATURES),
             "rows": [{key: value for key, value in row.items()
                       if key != "__z__"} for row in rows]}
    files = {
        "train_ready.json": ready,
        "baseline_metrics.json": builder.baseline_metrics(rows),
        "drift_report.json": builder.drift_report(),
        "site_allocation.json": builder.site_allocation(),
        "amendment_impact.json": builder.amendment_impact(),
        "release_manifest.json": builder.release_manifest(rows),
    }
    if sorted(files) != P3_FILES:
        raise BuildError("phase 3 writes the wrong files")
    ensure_directory(out_dir)
    for name, body in files.items():
        body = dict(body)
        body.update(lineage)
        write_json(os.path.join(out_dir, name), body)


def main(argv):
    stages = {"phase1": (2, phase1), "phase2": (2, phase2),
              "phase3": (3, phase3)}
    if len(argv) < 2 or argv[1] not in stages:
        sys.stderr.write("error: usage: build.py phase1|phase2|phase3 "
                         "DIRECTORY...\n")
        return EXIT_ARGS
    wanted, handler = stages[argv[1]]
    directories = argv[2:]
    if len(directories) != wanted:
        sys.stderr.write("error: %s takes %d directories, got %d\n"
                         % (argv[1], wanted, len(directories)))
        return EXIT_ARGS
    try:
        handler(*directories)
    except InputError as exc:
        sys.stderr.write("error: %s\n" % exc)
        return EXIT_INPUT
    except BuildError as exc:
        sys.stderr.write("error: %s\n" % exc)
        return EXIT_INPUT
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
