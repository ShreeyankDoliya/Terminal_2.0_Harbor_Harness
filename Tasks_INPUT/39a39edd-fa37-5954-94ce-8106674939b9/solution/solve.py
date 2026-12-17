#!/usr/bin/env python3
"""Settle one period of the union's green coffee lots from an extract.

Usage: python3 derive_report.py DATA_DIR OUT_DIR

Reads only DATA_DIR, writes the nine reports of report_layout.md into OUT_DIR and prints their
paths. Exits non-zero, writing nothing, when the extract is malformed or not settled.
"""
from __future__ import annotations

import csv
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path

ATTRIBUTES = ["fragrance", "flavor", "aftertaste", "acidity", "body", "balance", "uniformity", "overall"]
REPORTS = ["data_quality.json", "policy_audit.json", "region_East.json", "region_North.json",
           "region_South.json", "region_West.json", "segment_commercial.json", "segment_public.json",
           "summary.json"]
REGIONS = ["East", "North", "South", "West"]
PERSONAL_RANGE = (-24, 24)
LAB_RANGE = (-30, 30)


class NotSettled(Exception):
    """The extract is malformed or the certificates do not settle it."""


# ----------------------------------------------------------------------------- parsing
def _int(text: str) -> int:
    t = text[1:] if text.startswith("-") else text
    if not t.isdigit() or not t.isascii():
        raise NotSettled(f"not an integer: {text!r}")
    return int(text)


def _instant(text: str) -> datetime:
    if len(text) != 20:
        raise NotSettled(f"not an instant: {text!r}")
    try:
        moment = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise NotSettled(f"not an instant: {text!r}") from exc
    return moment.replace(tzinfo=timezone.utc)


def _date(text: str):
    if len(text) != 10:
        raise NotSettled(f"not a date: {text!r}")
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise NotSettled(f"not a date: {text!r}") from exc


def _score(text: str) -> int:
    head, dot, tail = text.partition(".")
    if dot != "." or len(tail) != 2 or not tail.isdigit() or not head.isdigit():
        raise NotSettled(f"not a score: {text!r}")
    return int(head) * 100 + int(tail)


def _choice(text: str, allowed: tuple) -> str:
    if text not in allowed:
        raise NotSettled(f"unexpected value {text!r}")
    return text


class Extract:
    def __init__(self, root: Path) -> None:
        self.root = root

    def table(self, name: str, columns: list[str]) -> list[dict]:
        path = self.root / name
        if not path.is_file():
            raise NotSettled(f"missing {name}")
        reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8")))
        if reader.fieldnames is None or any(c not in reader.fieldnames for c in columns):
            raise NotSettled(f"{name} lacks a listed column")
        rows = []
        for row in reader:
            if any(row.get(c) is None for c in columns):
                raise NotSettled(f"{name} has a short row")
            rows.append(row)
        return rows

    def document(self, name: str, keys: list[str]) -> dict:
        path = self.root / name
        if not path.is_file():
            raise NotSettled(f"missing {name}")
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise NotSettled(f"{name} is not JSON") from exc
        if not isinstance(value, dict) or any(k not in value for k in keys):
            raise NotSettled(f"{name} lacks a listed key")
        return value


def _json_int(value) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise NotSettled("expected an integer")
    return value


def _json_text(value) -> str:
    if not isinstance(value, str):
        raise NotSettled("expected text")
    return value


# ----------------------------------------------------------------------------- calendar
class Calendar:
    def __init__(self, civil: dict, cycles: list[dict]) -> None:
        self.standard = timedelta(minutes=_json_int(civil["standard_offset_minutes"]))
        self.summer = timedelta(minutes=_json_int(civil["summer_offset_minutes"]))
        self.summer_from = _instant(_json_text(civil["summer_from_utc"]))
        self.summer_to = _instant(_json_text(civil["summer_to_utc"]))
        self.cycles = sorted((_date(r["start_date"]), _date(r["end_date"]), _int(r["cycle"])) for r in cycles)
        self.order = [c for _a, _b, c in self.cycles]

    def cycle_of(self, moment: datetime) -> int:
        offset = self.summer if self.summer_from <= moment < self.summer_to else self.standard
        day = (moment + offset).date()
        for first, after, number in self.cycles:
            if first <= day < after:
                return number
        raise NotSettled("an instant falls in no cycle")


class Intervals:
    """Half-open validity intervals keyed by one column; a blank stop leaves the interval open
    only where the record dictionary allows the stop to be blank."""

    def __init__(self, rows: list[dict], key: str, start: str, stop: str, value: str,
                 open_end: bool = True) -> None:
        self.by_key: dict = {}
        for row in rows:
            begin = _instant(row[start])
            end = _instant(row[stop]) if row[stop] != "" or not open_end else None
            self.by_key.setdefault(row[key], []).append((begin, end, row[value]))

    def at(self, key: str, moment: datetime) -> list:
        return [v for begin, end, v in self.by_key.get(key, ()) if begin <= moment and (end is None or moment < end)]


# ----------------------------------------------------------------------------- the search
class Constraint:
    __slots__ = ("terms", "low", "high")

    def __init__(self, terms: dict, low: int, high: int) -> None:
        self.terms = terms
        self.low = low
        self.high = high


def _ceil_div(a: int, b: int) -> int:
    return -((-a) // b)


def _narrow(domains: dict, constraints: list[Constraint]) -> bool:
    changed = True
    while changed:
        changed = False
        for con in constraints:
            least = most = 0
            for v, k in con.terms.items():
                lo, hi = domains[v]
                least += k * lo if k > 0 else k * hi
                most += k * hi if k > 0 else k * lo
            if least > con.high or most < con.low:
                return False
            for v, k in con.terms.items():
                lo, hi = domains[v]
                low_part = k * lo if k > 0 else k * hi
                high_part = k * hi if k > 0 else k * lo
                top = con.high - (least - low_part)
                bottom = con.low - (most - high_part)
                if k > 0:
                    new_lo, new_hi = max(lo, _ceil_div(bottom, k)), min(hi, top // k)
                else:
                    new_lo, new_hi = max(lo, _ceil_div(top, k)), min(hi, bottom // k)
                if new_lo > new_hi:
                    return False
                if (new_lo, new_hi) != (lo, hi):
                    domains[v] = (new_lo, new_hi)
                    nl = k * new_lo if k > 0 else k * new_hi
                    nh = k * new_hi if k > 0 else k * new_lo
                    least += nl - low_part
                    most += nh - high_part
                    changed = True
    return True


def _strengthen(constraints: list[Constraint]) -> list[Constraint]:
    """Intersect windows of identical sums and add differences of sums that share most terms."""
    merged: dict = {}
    for con in constraints:
        key = tuple(sorted(con.terms.items()))
        lo, hi = merged.get(key, (con.low, con.high))
        merged[key] = (max(lo, con.low), min(hi, con.high))
    out = [Constraint(dict(k), lo, hi) for k, (lo, hi) in merged.items()]
    base = list(out)
    for i in range(len(base)):
        for j in range(i + 1, len(base)):
            a, b = base[i], base[j]
            diff = dict(a.terms)
            for v, k in b.terms.items():
                diff[v] = diff.get(v, 0) - k
            diff = {v: k for v, k in diff.items() if k}
            if diff and len(diff) <= 4:
                out.append(Constraint(diff, a.low - b.high, a.high - b.low))
    return out


def enumerate_assignments(domains: dict, constraints: list[Constraint]) -> list[dict]:
    found: list[dict] = []

    def descend(current: dict) -> None:
        if not _narrow(current, constraints):
            return
        open_vars = [v for v, (lo, hi) in current.items() if lo != hi]
        if not open_vars:
            found.append({v: lo for v, (lo, _hi) in current.items()})
            return
        pivot = min(open_vars, key=lambda v: (current[v][1] - current[v][0], v))
        lo, hi = current[pivot]
        for value in range(lo, hi + 1):
            branch = dict(current)
            branch[pivot] = (value, value)
            descend(branch)

    descend(dict(domains))
    return found


def corrections_in_force(order: list[int], items: list[tuple]) -> dict:
    """items: (cycle, terms, low, high). Returns {(variable, cycle): value or None}; None marks a
    pair that the assignments with the fewest revisions do not agree on."""
    per_cycle: dict = {c: [] for c in order}
    variables: set = set()
    for cyc, terms, low, high in items:
        per_cycle[cyc].append(Constraint(terms, low, high))
        variables.update(terms)
    readings = {}
    for cyc in order:
        cons = _strengthen(per_cycle[cyc])
        involved = sorted({v for con in cons for v in con.terms})
        domains = {v: (LAB_RANGE if v[0] == "L" else PERSONAL_RANGE) for v in involved}
        sols = enumerate_assignments(domains, cons) if involved else [{}]
        if not sols:
            raise NotSettled(f"no admissible assignment in cycle {cyc}")
        readings[cyc] = (involved, sols)

    # fewest revisions: dynamic programme over cycles, state = last observed value per variable
    names = sorted(variables)
    index = {v: i for i, v in enumerate(names)}
    layer = {tuple([None] * len(names)): (0, [])}
    history = []
    for cyc in order:
        involved, sols = readings[cyc]
        nxt: dict = {}
        for state, (cost, _back) in layer.items():
            for k, sol in enumerate(sols):
                add = 0
                new = list(state)
                for v in involved:
                    i = index[v]
                    if new[i] is not None and new[i] != sol[v]:
                        add += 1
                    new[i] = sol[v]
                key = tuple(new)
                total = cost + add
                if key not in nxt or total < nxt[key][0]:
                    nxt[key] = (total, [(state, k)])
                elif total == nxt[key][0]:
                    nxt[key][1].append((state, k))
        history.append(nxt)
        layer = nxt
    best = min(c for c, _b in layer.values())
    paths: list[list[int]] = []

    def walk(step: int, state: tuple, suffix: list[int]) -> None:
        if step < 0:
            paths.append(list(reversed(suffix)))
            return
        for prev, k in history[step][state][1]:
            walk(step - 1, prev, suffix + [k])

    for state, (cost, _b) in layer.items():
        if cost == best:
            walk(len(order) - 1, state, [])

    options: dict = {}
    for path in paths:
        seen: dict = {v: [] for v in names}
        for pos, cyc in enumerate(order):
            involved, sols = readings[cyc]
            for v in involved:
                seen[v].append((pos, sols[path[pos]][v]))
        for v in names:
            obs = seen[v]
            for pos, cyc in enumerate(order):
                before = [val for p, val in obs if p <= pos]
                after = [val for p, val in obs if p >= pos]
                if before and after:
                    vals = {before[-1], after[0]}
                elif before:
                    vals = {before[-1]}
                elif after:
                    vals = {after[0]}
                else:
                    vals = {"free"}
                options.setdefault((v, cyc), set()).update(vals)
    return {key: (next(iter(vals)) if len(vals) == 1 and "free" not in vals else None)
            for key, vals in options.items()}


# ----------------------------------------------------------------------------- settlement
def _half_up(value: Fraction) -> int:
    return (value + Fraction(1, 2)).__floor__()


def settle(root: Path) -> dict:
    x = Extract(root)
    calendar = Calendar(x.document("civil_time.json", ["standard_offset_minutes", "summer_offset_minutes",
                                                      "summer_from_utc", "summer_to_utc"]),
                        x.table("cycles.csv", ["cycle", "start_date", "end_date"]))
    min_sheets = _json_int(x.document("thresholds.json", ["min_sheets"])["min_sheets"])
    terms = x.document("settlement_terms.json", ["moisture_max_pm", "moisture_penalty_cents_per_bag_pm",
                                                 "certification_premium_minor", "certification_premium_class",
                                                 "standard_recovery_bps", "prefinance_recovery_bps",
                                                 "cycle_cap_cents"])
    for key in ("moisture_max_pm", "moisture_penalty_cents_per_bag_pm", "certification_premium_minor",
                "standard_recovery_bps", "prefinance_recovery_bps", "cycle_cap_cents"):
        _json_int(terms[key])
    _json_text(terms["certification_premium_class"])

    exponent = {r["price_class"]: _int(r["minor_exponent"])
                for r in x.table("price_classes.csv", ["price_class", "minor_exponent"])}
    tare = {r["bag_type"]: _int(r["tare_g"]) for r in x.table("bag_types.csv", ["bag_type", "tare_g"])}
    alert_at = {r["region"]: _int(r["value_alert_cents"])
                for r in x.table("regions.csv", ["region", "value_alert_cents"])}
    for region in REGIONS:
        if region not in alert_at:
            raise NotSettled("a report region is missing from regions.csv")
    coops = {}
    for r in x.table("cooperatives.csv", ["cooperative", "region", "mode", "opening_advance_cents"]):
        mode = _int(r["mode"])
        if not 0 <= mode <= 3 or r["region"] not in alert_at:
            raise NotSettled("bad cooperative row")
        coops[r["cooperative"]] = {"region": r["region"], "mode": mode, "advance": _int(r["opening_advance_cents"])}
    forms = {}
    for r in x.table("score_forms.csv", ["class", "species", "base_centi"] + ["w_" + a for a in ATTRIBUTES]
                     + ["taint_centi", "fault_centi"]):
        forms[r["class"]] = {"species": _choice(r["species"], ("arabica", "robusta")), "base": _int(r["base_centi"]),
                             "weights": [_int(r["w_" + a]) for a in ATTRIBUTES],
                             "taint": _int(r["taint_centi"]), "fault": _int(r["fault_centi"])}
    cupper_class = {}
    for r in x.table("cuppers.csv", ["cupper", "class"]):
        if r["class"] not in forms:
            raise NotSettled("cupper class without a form")
        cupper_class[r["cupper"]] = r["class"]
    heads = {}
    for r in x.table("labs.csv", ["lab", "head_cupper"]):
        if r["head_cupper"] not in cupper_class:
            raise NotSettled("head cupper unknown")
        heads[r["lab"]] = r["head_cupper"]
    head_set = set(heads.values())
    code_rows = x.table("cupper_codes.csv", ["code", "cupper", "valid_from_utc", "valid_to_utc"])
    if any(r["cupper"] not in cupper_class for r in code_rows):
        raise NotSettled("a code names an unknown cupper")
    codes = Intervals(code_rows, "code", "valid_from_utc", "valid_to_utc", "cupper")
    licences = Intervals(x.table("licences.csv", ["cupper", "valid_from_utc", "valid_to_utc"]),
                         "cupper", "valid_from_utc", "valid_to_utc", "cupper", open_end=False)
    assignments = Intervals(x.table("lab_assignments.csv", ["cupper", "lab", "from_utc", "to_utc"]),
                            "cupper", "from_utc", "to_utc", "lab")
    bands = [(r["species"], r["grade"], _score(r["from_score"]), _score(r["to_score"]))
             for r in x.table("grade_bands.csv", ["species", "grade", "from_score", "to_score"])]
    spot = {}
    for r in x.table("spot_prices.csv", ["cycle", "species", "grade", "price_minor", "price_class"]):
        if r["price_class"] not in exponent:
            raise NotSettled("spot price class unknown")
        spot[(_int(r["cycle"]), r["species"], r["grade"])] = (_int(r["price_minor"]), r["price_class"])
    contracts = []
    for r in x.table("contracts.csv", ["contract", "buyer", "segment", "priority", "species", "floor",
                                       "capacity_bags", "window_open_utc", "window_close_utc", "price_minor",
                                       "price_class", "certified_only"]):
        if r["price_class"] not in exponent:
            raise NotSettled("contract price class unknown")
        contracts.append({"id": r["contract"], "segment": _choice(r["segment"], ("commercial", "public")),
                          "priority": _int(r["priority"]), "species": _choice(r["species"], ("arabica", "robusta")),
                          "floor": _score(r["floor"]), "capacity": _int(r["capacity_bags"]),
                          "open": _instant(r["window_open_utc"]), "close": _instant(r["window_close_utc"]),
                          "price": (_int(r["price_minor"]), r["price_class"]),
                          "certified_only": _choice(r["certified_only"], ("Y", "N")) == "Y"})
    contracts.sort(key=lambda k: (k["priority"], k["id"]))

    lots = {}
    for r in x.table("lots.csv", ["lot", "cooperative", "species", "session_utc", "ready_utc", "bags", "bag_type",
                                  "gross_g", "moisture_pm", "haul_rt_cents"]):
        if r["cooperative"] not in coops or r["bag_type"] not in tare:
            raise NotSettled("lot names an unknown cooperative or bag type")
        session, ready = _instant(r["session_utc"]), _instant(r["ready_utc"])
        lots[_int(r["lot"])] = {
            "coop": r["cooperative"], "species": _choice(r["species"], ("arabica", "robusta")),
            "session": session, "ready": ready, "session_cycle": calendar.cycle_of(session),
            "ready_cycle": calendar.cycle_of(ready), "bags": _int(r["bags"]), "bag_type": r["bag_type"],
            "gross": _int(r["gross_g"]), "moisture": _int(r["moisture_pm"]), "haul": _int(r["haul_rt_cents"])}

    # cupping sheets: revisions, orphans, duplicates, qualification
    sheet_rows = x.table("sheets.csv", ["sheet", "lot", "code"] + ATTRIBUTES + ["taint_cups", "fault_cups",
                                                                               "flag", "replaces"])
    numbered = {}
    for r in sheet_rows:
        number = _int(r["sheet"])
        _int(r["lot"])
        withdrawal = all(r[a] == "" for a in ATTRIBUTES)
        for a in ATTRIBUTES + ["taint_cups", "fault_cups"]:
            if not withdrawal or r[a] != "":
                _int(r[a])
        _choice(r["flag"], ("Y", "N"))
        if r["replaces"] != "":
            _int(r["replaces"])
        numbered[number] = (r, withdrawal)
    superseded = {_int(r["replaces"]) for r, _w in numbered.values() if r["replaces"] != ""}
    candidates: dict = {}
    for number, (r, withdrawal) in numbered.items():
        if number in superseded or withdrawal:
            continue
        lot = _int(r["lot"])
        if lot not in lots:
            continue
        hits = codes.at(r["code"], lots[lot]["session"])
        if not hits:
            continue
        cupper = hits[0]
        candidates.setdefault((lot, cupper), []).append((number, r))
    qualifying: dict = {lot: [] for lot in lots}
    for (lot, cupper), group in candidates.items():
        _number, r = max(group, key=lambda g: g[0])
        when = lots[lot]["session"]
        form = forms[cupper_class[cupper]]
        if r["flag"] != "N" or form["species"] != lots[lot]["species"]:
            continue
        if not licences.at(cupper, when):
            continue
        labs_now = assignments.at(cupper, when)
        if not labs_now:
            continue
        raw = form["base"] + sum(w * _int(r[a]) for w, a in zip(form["weights"], ATTRIBUTES))
        raw -= _int(r["taint_cups"]) * form["taint"] + _int(r["fault_cups"]) * form["fault"]
        qualifying[lot].append({"cupper": cupper, "lab": labs_now[0], "raw": raw})
    scored = {lot for lot, qs in qualifying.items() if len(qs) >= min_sheets}

    def unknowns(sheet: dict) -> list:
        keys = [("L", sheet["lab"])]
        if sheet["cupper"] not in head_set:
            keys.append(("P", sheet["cupper"]))
        return keys

    # evidence: the Board's certificates
    items = []
    for r in x.table("board_certificates.csv", ["lot", "certified_score"]):
        lot = _int(r["lot"])
        certified = _score(r["certified_score"])
        if lot not in lots:
            continue
        if lot not in scored:
            raise NotSettled("a certificate names a lot without a cup score")
        qs = qualifying[lot]
        n = len(qs)
        raw = sum(q["raw"] for q in qs)
        coeff: dict = {}
        for q in qs:
            for key in unknowns(q):
                coeff[key] = coeff.get(key, 0) + 1
        items.append((lots[lot]["session_cycle"], coeff, n * certified - n // 2 - raw,
                      n * certified + (n + 1) // 2 - 1 - raw))
    in_force = corrections_in_force(calendar.order, items)

    for r in x.table("calibration_register.csv", ["subject", "kind", "correction", "adopted"]):
        _choice(r["kind"], ("personal", "laboratory"))
        _date(r["adopted"])
        whole, dot, cents = r["correction"].lstrip("-").partition(".")
        if dot != "." or len(cents) != 2 or not (whole + cents).isdigit():
            raise NotSettled("register correction is not a two-decimal number")

    cup, mean = {}, {}
    for lot in sorted(scored):
        total = 0
        for q in qualifying[lot]:
            for key in unknowns(q):
                value = in_force.get((key, lots[lot]["session_cycle"]))
                if value is None:
                    raise NotSettled(f"the certificates do not settle {key} for lot {lot}")
                total += value
            total += q["raw"]
        mean[lot] = Fraction(total, len(qualifying[lot]))
        cup[lot] = _half_up(mean[lot])

    grade = {}
    for lot in scored:
        match = [b for b in bands if b[0] == lots[lot]["species"] and b[2] <= cup[lot] < b[3]]
        if not match:
            raise NotSettled("a scored lot has no grade band")
        grade[lot] = match[0]
        if (lots[lot]["ready_cycle"], lots[lot]["species"], match[0][1]) not in spot:
            raise NotSettled("a scored lot has no spot price")

    premium = (_json_int(terms["certification_premium_minor"]), _json_text(terms["certification_premium_class"]))
    if premium[1] not in exponent:
        raise NotSettled("premium class unknown")

    def cents_per_kg(price: tuple) -> Fraction:
        return Fraction(price[0] * 100, 10 ** exponent[price[1]])

    def money(lot: int, price: tuple, per_kilogram_rounding: bool) -> int:
        info = lots[lot]
        certified = coops[info["coop"]]["mode"] & 1
        kilograms = Fraction(info["gross"] - info["bags"] * tare[info["bag_type"]], 1000)
        if per_kilogram_rounding:
            amount = _half_up(_half_up(cents_per_kg(price)) * kilograms)
            if certified:
                amount += _half_up(_half_up(cents_per_kg(premium)) * kilograms)
        else:
            rate = cents_per_kg(price) + (cents_per_kg(premium) if certified else 0)
            amount = _half_up(rate * kilograms)
        excess = info["moisture"] - _json_int(terms["moisture_max_pm"])
        moisture = excess * info["bags"] * _json_int(terms["moisture_penalty_cents_per_bag_pm"]) if excess > 0 else 0
        return amount - moisture - info["haul"] * 2 // 3

    def spot_of(lot: int) -> tuple:
        return spot[(lots[lot]["ready_cycle"], lots[lot]["species"], grade[lot][1])]

    def recovery(coop_id: str, members: list[int], value_of) -> tuple[dict, dict, int]:
        coop = coops[coop_id]
        rate = _json_int(terms["prefinance_recovery_bps"] if coop["mode"] & 2 else terms["standard_recovery_bps"])
        balance = coop["advance"]
        allowance: dict = {}
        kept, after = {}, {}
        for lot in sorted(members, key=lambda m: (lots[m]["ready"], m)):
            worth = value_of(lot)
            due = worth * rate // 10000 if worth > 0 else 0
            cycle = lots[lot]["ready_cycle"]
            room = allowance.get(cycle, _json_int(terms["cycle_cap_cents"]))
            take = min(due, balance, room)
            balance -= take
            allowance[cycle] = room - take
            kept[lot] = take
            after[lot] = balance
        return kept, after, balance

    members: dict = {}
    for lot in sorted(scored):
        members.setdefault(lots[lot]["coop"], []).append(lot)
    withheld, closing, role = {}, {}, {}
    for coop_id, ms in members.items():
        if coops[coop_id]["mode"] == 3:
            kept, after, closing[coop_id] = recovery(coop_id, ms, lambda m: money(m, spot_of(m), False))
            withheld.update(kept)
            for lot in ms:
                if after[lot] > 0:
                    role[lot] = "pledged"
    remaining = {k["id"]: k["capacity"] for k in contracts}
    queue = sorted((m for m in scored if m not in role), key=lambda m: (cup[m], lots[m]["ready"], m), reverse=True)
    for lot in queue:
        info = lots[lot]
        role[lot] = "spot"
        for k in contracts:
            if k["species"] != info["species"] or k["floor"] > mean[lot]:
                continue
            if not k["open"] <= info["ready"] < k["close"] or remaining[k["id"]] < info["bags"]:
                continue
            if k["certified_only"] and not coops[info["coop"]]["mode"] & 1:
                continue
            remaining[k["id"]] -= info["bags"]
            role[lot] = k["id"]
            break
    by_id = {k["id"]: k for k in contracts}
    value = {}
    for m in scored:
        k = by_id.get(role[m])
        value[m] = money(m, k["price"], k["segment"] == "public") if k else money(m, spot_of(m), False)
    for coop_id, ms in members.items():
        if coops[coop_id]["mode"] != 3:
            kept, _after, closing[coop_id] = recovery(coop_id, ms, lambda m: value[m])
            withheld.update(kept)

    # reports
    out = {}
    out["data_quality.json"] = {
        "unscored": [{"lot": m, "qualifying_sheets": len(qualifying[m])} for m in sorted(lots) if m not in scored],
        "on_band_bound": sorted(m for m in scored if cup[m] == grade[m][2]),
        "spot_with_open_floor": sorted(
            m for m in scored if role[m] == "spot" and any(
                k["species"] == lots[m]["species"] and k["floor"] <= mean[m] and k["open"] <= lots[m]["ready"] < k["close"]
                for k in contracts)),
    }
    audit = []
    for m in sorted(lots):
        if m in scored:
            audit.append({"lot": m, "cup_score": f"{cup[m] // 100}.{cup[m] % 100:02d}", "grade": grade[m][1],
                          "role": role[m], "value_cents": value[m]})
        else:
            audit.append({"lot": m, "cup_score": None, "grade": None, "role": "unscored", "value_cents": None})
    out["policy_audit.json"] = {"lots": audit}
    for region in REGIONS:
        coop_rows = []
        bags_by_cycle: dict = {}
        for coop_id in sorted(c for c in members if coops[c]["region"] == region):
            ms = members[coop_id]
            coop_rows.append({
                "cooperative": coop_id, "scored_lots": len(ms),
                "contract_lots": len([m for m in ms if role[m] in by_id]),
                "spot_lots": len([m for m in ms if role[m] == "spot"]),
                "pledged_lots": len([m for m in ms if role[m] == "pledged"]),
                "value_cents": sum(value[m] for m in ms), "withheld_cents": sum(withheld[m] for m in ms),
                "net_cents": sum(value[m] - withheld[m] for m in ms), "closing_balance_cents": closing[coop_id]})
            for m in ms:
                if role[m] in by_id:
                    c = lots[m]["ready_cycle"]
                    bags_by_cycle[c] = bags_by_cycle.get(c, 0) + lots[m]["bags"]
        busiest = None
        for c in calendar.order:
            if c in bags_by_cycle and (busiest is None or bags_by_cycle[c] > bags_by_cycle[busiest]):
                busiest = c
        total_value = sum(r["value_cents"] for r in coop_rows)
        out[f"region_{region}.json"] = {
            "region": region, "cooperatives": coop_rows, "value_cents": total_value,
            "withheld_cents": sum(r["withheld_cents"] for r in coop_rows),
            "net_cents": sum(r["net_cents"] for r in coop_rows), "busiest_cycle": busiest,
            "value_alert": total_value >= alert_at[region]}
    for segment in ("commercial", "public"):
        rows = []
        for k in sorted((k for k in contracts if k["segment"] == segment), key=lambda k: k["id"]):
            ms = sorted(m for m in scored if role[m] == k["id"])
            rows.append({"contract": k["id"], "lots": ms, "bags": sum(lots[m]["bags"] for m in ms),
                         "value_cents": sum(value[m] for m in ms), "withheld_cents": sum(withheld[m] for m in ms)})
        out[f"segment_{segment}.json"] = {"segment": segment, "contracts": rows,
                                          "bags": sum(r["bags"] for r in rows),
                                          "value_cents": sum(r["value_cents"] for r in rows),
                                          "withheld_cents": sum(r["withheld_cents"] for r in rows)}
    grades = {sp: {b[1]: 0 for b in bands if b[0] == sp} for sp in ("arabica", "robusta")}
    for m in scored:
        grades[lots[m]["species"]][grade[m][1]] += 1
    contract_lots = [m for m in scored if role[m] in by_id]
    out["summary.json"] = {
        "scored_lots": len(scored), "unscored_lots": len(lots) - len(scored), "grades": grades,
        "contract_lots": len(contract_lots), "contract_bags": sum(lots[m]["bags"] for m in contract_lots),
        "spot_lots": len([m for m in scored if role[m] == "spot"]),
        "pledged_lots": len([m for m in scored if role[m] == "pledged"]),
        "value_cents": sum(value.values())}
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: derive_report.py DATA_DIR OUT_DIR", file=sys.stderr)
        return 2
    data_dir, out_arg = Path(argv[1]), argv[2]
    try:
        reports = settle(data_dir)
    except NotSettled as exc:
        print(f"not settled: {exc}", file=sys.stderr)
        return 1
    out_dir = Path(out_arg)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in REPORTS:
        (out_dir / name).write_text(json.dumps(reports[name], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    sys.stdout.write("".join(f"{out_arg}/{name}\n" for name in REPORTS))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
