#!/usr/bin/env python3
"""Tamsin Rights Collective airplay settlement.

Reads one settlement extract from DATA_DIR and writes the nine settlement
reports into OUT_DIR, following royalty_standard.md, standard_errata.md,
record_dictionary.md and report_layout.md as shipped with the extract.
"""

import collections
import csv
import datetime
import itertools
import json
import math
import os
import stat
import sys
from fractions import Fraction

MINUTE_TENTHS = 600
MAX_TRIM_CHANGES = 3
INSTANT_FMT = "%Y-%m-%dT%H:%M:%SZ"


class Void(Exception):
    """The settlement is void or the extract is unusable."""


# ---------------------------------------------------------------- reading


def read_table(path, columns):
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
    except OSError as exc:
        raise Void("cannot read %s: %s" % (os.path.basename(path), exc))
    if not rows:
        raise Void("empty file %s" % os.path.basename(path))
    if [c.strip() for c in rows[0]] != list(columns):
        raise Void("unexpected header in %s" % os.path.basename(path))
    out = []
    for row in rows[1:]:
        if not row or (len(row) == 1 and row[0] == ""):
            continue
        if len(row) != len(columns):
            raise Void("bad row width in %s" % os.path.basename(path))
        out.append(dict(zip(columns, row)))
    return out


def as_int(text, what):
    try:
        return int(text)
    except (TypeError, ValueError):
        raise Void("bad integer for %s: %r" % (what, text))


def as_instant(text, what):
    try:
        return datetime.datetime.strptime(text, INSTANT_FMT)
    except (TypeError, ValueError):
        raise Void("bad instant for %s: %r" % (what, text))


def epoch(moment):
    return int((moment - datetime.datetime(1970, 1, 1)).total_seconds())


def in_interval(moment, frm, to):
    if moment < frm:
        return False
    return to is None or moment < to


def interval_bounds(row, what):
    frm = as_instant(row["valid_from"] if "valid_from" in row else row["member_from"], what)
    raw = row["valid_to"] if "valid_to" in row else row["member_to"]
    return frm, (as_instant(raw, what) if raw else None)


def pick(entries, moment):
    for frm, to, value in entries:
        if in_interval(moment, frm, to):
            return value
    return None


class Extract(object):
    def __init__(self, data_dir):
        self.dir = data_dir
        self.params = self._parameters()
        self.stations = self._stations()
        self.licence_classes = self._licence_classes()
        self.regions = self._regions()
        self.post_classes = self._post_classes()
        self.posts = self._posts()
        self.post_codes = self._post_codes()
        self.vendors = self._vendor_roll()
        self.works = self._works()
        self.plays, self.play_order = self._plays()
        self.log_rows = self._logs()
        self.bulletin, self.bulletin_rows = self._bulletin()
        read_table(os.path.join(self.dir, "trim_register.csv"),
                   ["kind", "id", "trim_tenths", "adopted_on"])
        self.file_count = self._file_count()

    def path(self, name):
        return os.path.join(self.dir, name)

    def _parameters(self):
        try:
            with open(self.path("parameters.json"), "r", encoding="utf-8") as fh:
                params = json.load(fh)
        except (OSError, ValueError) as exc:
            raise Void("cannot read parameters.json: %s" % exc)
        needed = ["report_id", "period_start", "period_end", "cycle_starts", "civil_time",
                  "min_qualifying_logs", "feature_floor_tenths", "rotation_floor_tenths",
                  "rotation_window_s", "region_alert_minor"]
        for key in needed:
            if key not in params:
                raise Void("parameters.json lacks %s" % key)
        civil = params["civil_time"]
        for key in ["standard_offset_min", "summer_offset_min", "summer_start", "summer_end"]:
            if key not in civil:
                raise Void("civil_time lacks %s" % key)
        if not params["cycle_starts"]:
            raise Void("no settlement cycles")
        params["_cycle_starts"] = [as_instant(c, "cycle_start") for c in params["cycle_starts"]]
        if params["_cycle_starts"] != sorted(params["_cycle_starts"]):
            raise Void("cycle starts out of order")
        params["_period_end"] = as_instant(params["period_end"], "period_end")
        params["_summer_start"] = as_instant(civil["summer_start"], "summer_start")
        params["_summer_end"] = as_instant(civil["summer_end"], "summer_end")
        return params

    def _stations(self):
        rows = read_table(self.path("stations.csv"),
                          ["station", "segment", "licence_class", "area", "terms"])
        out = collections.OrderedDict()
        for row in rows:
            if row["station"] in out:
                raise Void("duplicate station %s" % row["station"])
            terms = as_int(row["terms"], "terms")
            if not 0 <= terms <= 3:
                raise Void("station %s has terms outside two bits" % row["station"])
            out[row["station"]] = {
                "station": row["station"],
                "segment": row["segment"],
                "licence_class": row["licence_class"],
                "area": as_int(row["area"], "area"),
                "terms": terms,
            }
        return out

    def _licence_classes(self):
        cols = ["licence_class", "feature_rate", "rotation_rate", "background_rate",
                "weekly_allowance_tenths", "pool_cap_tenths"]
        rows = read_table(self.path("licence_classes.csv"), cols)
        out = collections.OrderedDict()
        for row in rows:
            out[row["licence_class"]] = dict(
                (col, as_int(row[col], col)) for col in cols[1:])
        return out

    def _regions(self):
        rows = read_table(self.path("region_bounds.csv"), ["region", "area_from", "area_to"])
        return [(row["region"], as_int(row["area_from"], "area_from"),
                 as_int(row["area_to"], "area_to")) for row in rows]

    def _post_classes(self):
        rows = read_table(self.path("post_classes.csv"),
                          ["post_class", "unit_exponent", "description"])
        return dict((row["post_class"], as_int(row["unit_exponent"], "unit_exponent"))
                    for row in rows)

    def _posts(self):
        rows = read_table(self.path("posts.csv"),
                          ["post", "post_class", "in_service_from", "in_service_to"])
        out = collections.defaultdict(list)
        for row in rows:
            frm = as_instant(row["in_service_from"], "in_service_from")
            to = as_instant(row["in_service_to"], "in_service_to") if row["in_service_to"] else None
            if row["post_class"] not in self.post_classes:
                raise Void("unknown post class %r" % row["post_class"])
            out[row["post"]].append((frm, to, row["post_class"]))
        return dict(out)

    def _post_codes(self):
        rows = read_table(self.path("post_codes.csv"), ["code", "post", "valid_from", "valid_to"])
        out = collections.defaultdict(list)
        for row in rows:
            frm, to = interval_bounds(row, "post code validity")
            out[row["code"]].append((frm, to, row["post"]))
        return dict(out)

    def _vendor_roll(self):
        rows = read_table(self.path("vendor_roll.csv"),
                          ["post", "vendor", "member_from", "member_to"])
        out = collections.defaultdict(list)
        for row in rows:
            frm, to = interval_bounds(row, "vendor membership")
            out[row["post"]].append((frm, to, row["vendor"]))
        return dict(out)

    def _works(self):
        rows = read_table(self.path("works.csv"), ["work_code", "work", "valid_from", "valid_to"])
        out = collections.defaultdict(list)
        for row in rows:
            frm, to = interval_bounds(row, "work validity")
            out[row["work_code"]].append((frm, to, row["work"]))
        return dict(out)

    def _plays(self):
        rows = read_table(self.path("plays.csv"), ["play", "station", "work_code", "instant"])
        plays = {}
        order = []
        for row in rows:
            number = as_int(row["play"], "play")
            if number in plays:
                raise Void("duplicate play %s" % row["play"])
            moment = as_instant(row["instant"], "play instant")
            if row["station"] not in self.stations:
                raise Void("play %s names unknown station" % row["play"])
            plays[number] = {
                "play": number,
                "text": row["play"],
                "station": row["station"],
                "work_code": row["work_code"],
                "instant": moment,
                "epoch": epoch(moment),
            }
            order.append(number)
        order.sort()
        return plays, order

    def _logs(self):
        cols = ["log", "play", "post_code", "source", "logged", "flag", "kind", "revises"]
        rows = read_table(self.path("logs.csv"), cols)
        out = []
        for row in rows:
            row = dict(row)
            row["_log"] = as_int(row["log"], "log")
            if row["kind"] not in ("O", "A", "W", "R"):
                raise Void("unknown log kind %r" % row["kind"])
            if row["kind"] == "O":
                if row["revises"]:
                    raise Void("original log %s revises" % row["log"])
                row["_revises"] = None
            else:
                row["_revises"] = as_int(row["revises"], "revises")
            out.append(row)
        out.sort(key=lambda r: r["_log"])
        return out

    def _bulletin(self):
        rows = read_table(self.path("audit_bulletin.csv"), ["play", "audited_tenths"])
        out = {}
        for row in rows:
            out[as_int(row["play"], "play")] = as_int(row["audited_tenths"], "audited_tenths")
        return out, len(rows)

    def _file_count(self):
        count = 0
        try:
            names = os.listdir(self.dir)
        except OSError as exc:
            raise Void("cannot list extract: %s" % exc)
        for name in names:
            try:
                info = os.lstat(os.path.join(self.dir, name))
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                count += 1
        return count

    # ------------------------------------------------------------ helpers

    def cycle_of(self, moment):
        starts = self.params["_cycle_starts"]
        if moment < starts[0] or moment >= self.params["_period_end"]:
            raise Void("play instant outside the settlement period")
        index = 0
        for pos, start in enumerate(starts):
            if start <= moment:
                index = pos
        return index

    def civil_day(self, moment):
        civil = self.params["civil_time"]
        summer = self.params["_summer_start"] <= moment < self.params["_summer_end"]
        offset = civil["summer_offset_min"] if summer else civil["standard_offset_min"]
        return (moment + datetime.timedelta(minutes=offset)).date().isoformat()

    def region_of(self, station):
        area = self.stations[station]["area"]
        for name, frm, to in self.regions:
            if frm <= area < to:
                return name
        return None


# ------------------------------------------------------------ log history


def logs_in_force(extract):
    """Apply the revisions of logs.csv in ascending log number."""
    original = {}
    current = {}
    in_force = {}
    counts = collections.Counter()
    for row in extract.log_rows:
        kind = row["kind"]
        number = row["_log"]
        if kind == "O":
            if number in original:
                raise Void("duplicate log %s" % row["log"])
            fields = {
                "log": number,
                "text": row["log"],
                "play": row["play"],
                "post_code": row["post_code"],
                "source": row["source"],
                "logged": row["logged"],
                "flag": row["flag"],
            }
            original[number] = fields
            current[number] = dict(fields)
            in_force[number] = True
            continue
        target = row["_revises"]
        if target not in original:
            raise Void("log %s revises unknown log" % row["log"])
        if kind == "A":
            counts["amend"] += 1
            fields = dict(original[target])
            fields.update({
                "play": row["play"],
                "post_code": row["post_code"],
                "source": row["source"],
                "logged": row["logged"],
                "flag": row["flag"],
            })
            current[target] = fields
            in_force[target] = True
        elif kind == "W":
            counts["withdraw"] += 1
            in_force[target] = False
        else:
            counts["revert"] += 1
            current[target] = dict(original[target])
            in_force[target] = True
    live = [current[number] for number in sorted(current) if in_force[number]]
    return live, counts


def classify(extract, live):
    """Qualify the logs in force and work out the airtime of each."""
    flagged = []
    unresolved = []
    out_of_service = []
    qualifying = []
    for log in live:
        if log["flag"] != "":
            flagged.append(log)
            continue
        play_number = as_int(log["play"], "log play")
        play = extract.plays.get(play_number)
        if play is None:
            raise Void("log %s names unknown play" % log["text"])
        moment = play["instant"]
        post = pick(extract.post_codes.get(log["post_code"], []), moment)
        if post is None:
            unresolved.append(log)
            continue
        post_class = pick(extract.posts.get(post, []), moment)
        if post_class is None:
            out_of_service.append(log)
            continue
        exponent = extract.post_classes[post_class]
        logged = as_int(log["logged"], "logged")
        if exponent == 1:
            converted = logged
        elif exponent == 2:
            converted = (logged + 5) // 10
        else:
            raise Void("unsupported unit exponent %d" % exponent)
        if log["source"] == "R":
            airtime = (converted + 1) // 2
            vendor = pick(extract.vendors.get(post, []), moment)
            if vendor is None:
                raise Void("post %s has no vendor at play instant" % post)
        elif log["source"] == "A":
            airtime = converted
            vendor = None
        else:
            raise Void("unknown log source %r" % log["source"])
        qualifying.append({
            "log": log,
            "play": play_number,
            "cycle": extract.cycle_of(moment),
            "airtime": airtime,
            "post": post,
            "vendor": vendor,
        })
    return flagged, unresolved, out_of_service, qualifying


# ------------------------------------------------------------ trim search


def window_for(total, audited):
    """Log value sums whose mean rounds (half up) to the audited airtime."""
    low = -((-(2 * total * audited - total)) // 2)
    high = (2 * total * audited + total - 1) // 2
    return low, high


class TrimProblem(object):
    """The bulletin as linear windows on the trims of each cycle."""

    def __init__(self, extract, qualifying):
        self.cycles = len(extract.params["_cycle_starts"])
        # Only trims that a qualifying log carries bear on the settlement.
        posts = set()
        vendors = set()
        for item in qualifying:
            posts.add(item["post"])
            if item["vendor"] is not None:
                vendors.add(item["vendor"])
        self.entities = [("post", post) for post in sorted(posts)]
        self.entities += [("vendor", vendor) for vendor in sorted(vendors)]
        self.index = dict((ent, pos) for pos, ent in enumerate(self.entities))
        self.bounds = [(-24, 24) if ent[0] == "post" else (-20, 20) for ent in self.entities]
        by_play = collections.defaultdict(list)
        for item in qualifying:
            by_play[item["play"]].append(item)
        self.used = set()
        for item in qualifying:
            self.used.add((self.index[("post", item["post"])], item["cycle"]))
            if item["vendor"] is not None:
                self.used.add((self.index[("vendor", item["vendor"])], item["cycle"]))
        self.rows = []
        for play in sorted(extract.bulletin):
            if play not in extract.plays:
                raise Void("bulletin names unknown play %s" % play)
            items = by_play.get(play, [])
            if not items:
                raise Void("audited play %s has no qualifying log" % play)
            audited = extract.bulletin[play]
            base = sum(item["airtime"] for item in items)
            coef = collections.Counter()
            for item in items:
                coef[self.index[("post", item["post"])]] += 1
                if item["vendor"] is not None:
                    coef[self.index[("vendor", item["vendor"])]] += 1
            low, high = window_for(len(items), audited)
            self.rows.append((items[0]["cycle"], dict(coef), low - base, high - base))

    # Variable layout: a trim holds one value per run of cycles between the
    # cycle starts at which it is allowed to change.
    def _layout(self, change_points):
        slots = {}
        count = 0
        for pos in range(len(self.entities)):
            cells = [count]
            for cycle in range(1, self.cycles):
                if (pos, cycle) in change_points:
                    count += 1
                cells.append(count)
            count += 1
            slots[pos] = cells
        bounds = [None] * count
        for pos, cells in slots.items():
            for cell in cells:
                bounds[cell] = self.bounds[pos]
        return slots, bounds

    def _constraints(self, slots):
        merged = {}
        for cycle, coef, low, high in self.rows:
            cells = collections.Counter()
            for pos, mult in coef.items():
                cells[slots[pos][cycle]] += mult
            key = tuple(sorted(cells.items()))
            if key in merged:
                other = merged[key]
                merged[key] = (max(other[0], low), min(other[1], high))
            else:
                merged[key] = (low, high)
        out = []
        for key, (low, high) in sorted(merged.items()):
            idx = tuple(cell for cell, _ in key)
            cf = tuple(mult for _, mult in key)
            out.append((idx, cf, low, high))
        return out

    def histories(self, change_points, limit):
        """The trim tables that change only at the given cycle starts."""
        slots, bounds = self._layout(change_points)
        out = []
        for values in enumerate_solutions(self._constraints(slots), bounds, limit):
            table = {}
            changes = 0
            for pos in range(len(self.entities)):
                series = [values[cell] for cell in slots[pos]]
                table[pos] = series
                changes += sum(1 for c in range(1, self.cycles) if series[c] != series[c - 1])
            out.append((changes, table))
        return out

    def solve(self):
        """The trims of the admissible history (standard sections 4.4 to 4.6).

        A history with n changes moves at most n trims, so the search looks
        at every set of that many trims, lets those run free from cycle to
        cycle and keeps the histories that spend the whole budget.
        """
        limit = 4096
        for budget in range(0, MAX_TRIM_CHANGES + 1):
            found = []
            for movers in itertools.combinations(range(len(self.entities)), budget):
                spots = frozenset((pos, cycle) for pos in movers
                                  for cycle in range(1, self.cycles))
                for changes, table in self.histories(spots, limit):
                    if changes == budget:
                        found.append(table)
            if found:
                return self._settle(found)
        raise Void("no trim history agrees with the bulletin")

    def _settle(self, tables):
        chosen = tables[0]
        for table in tables[1:]:
            for pos, cycle in self.used:
                if table[pos][cycle] != chosen[pos][cycle]:
                    raise Void("two admissible trim histories disagree")
        return dict((self.entities[pos], series) for pos, series in chosen.items())


def tighten(constraints, cap=4000, rounds=3, width=3):
    """Strengthen a system of sum windows with implied narrow combinations.

    Sums and differences of two windows are windows again; the short ones
    among them carry most of the information and make the search tractable.
    """
    pool = {}
    broken = []

    def put(terms, low, high):
        items = tuple(sorted((cell, mult) for cell, mult in terms.items() if mult))
        if not items:
            if not low <= 0 <= high:
                broken.append(True)
            return False
        if items[0][1] < 0:
            items = tuple((cell, -mult) for cell, mult in items)
            low, high = -high, -low
        divisor = 0
        for _, mult in items:
            divisor = math.gcd(divisor, abs(mult))
        if divisor > 1:
            items = tuple((cell, mult // divisor) for cell, mult in items)
            low = -((-low) // divisor)
            high = high // divisor
        old = pool.get(items)
        if old is None:
            pool[items] = (low, high)
            return True
        fresh = (max(old[0], low), min(old[1], high))
        if fresh != old:
            pool[items] = fresh
            return True
        return False

    for idx, cf, low, high in constraints:
        put(dict(zip(idx, cf)), low, high)
    for _ in range(rounds):
        if len(pool) >= cap or broken:
            break
        gained = False
        items = sorted(pool.items())
        for (left, (low_l, high_l)), (right, (low_r, high_r)) in itertools.combinations(items, 2):
            if len(pool) >= cap:
                break
            one = dict(left)
            two = dict(right)
            cells = set(one) | set(two)
            diff = {}
            total = {}
            for cell in cells:
                value = one.get(cell, 0) - two.get(cell, 0)
                if value:
                    diff[cell] = value
                value = one.get(cell, 0) + two.get(cell, 0)
                if value:
                    total[cell] = value
            if 0 < len(diff) <= width and put(diff, low_l - high_r, high_l - low_r):
                gained = True
            if 0 < len(total) <= width and put(total, low_l + low_r, high_l + high_r):
                gained = True
        if not gained or broken:
            break
    if broken:
        return None
    out = []
    for items, (low, high) in sorted(pool.items()):
        out.append((tuple(cell for cell, _ in items),
                    tuple(mult for _, mult in items), low, high))
    return out


class TooHard(Exception):
    """The search needed more implied windows to stay quick."""


def enumerate_solutions(constraints, bounds, limit):
    """Every integer point of a bounded conjunction of sum windows.

    Implied windows make the search cheap but cost time to derive, so the
    budget for them grows until the search fits inside its node budget.
    """
    budgets = [(200, 4000), (1500, 20000), (12000, None)]
    for position, (cap, nodes) in enumerate(budgets):
        try:
            return search_solutions(constraints, bounds, limit, cap, nodes)
        except TooHard:
            if position == len(budgets) - 1:
                raise
    raise TooHard("unreachable")


def search_solutions(constraints, bounds, limit, cap, node_budget):
    constraints = tighten(constraints, cap=cap)
    if constraints is None:
        return []
    by_var = collections.defaultdict(list)
    for num, (idx, cf, low, high) in enumerate(constraints):
        for cell in idx:
            by_var[cell].append(num)

    def narrow(lo, hi, seed):
        queue = collections.deque(seed)
        queued = set(seed)
        while queue:
            num = queue.popleft()
            queued.discard(num)
            idx, cf, low, high = constraints[num]
            least = 0
            most = 0
            for spot in range(len(idx)):
                mult = cf[spot]
                cell = idx[spot]
                if mult > 0:
                    least += mult * lo[cell]
                    most += mult * hi[cell]
                else:
                    least += mult * hi[cell]
                    most += mult * lo[cell]
            if least > high or most < low:
                return False
            for spot in range(len(idx)):
                cell = idx[spot]
                mult = cf[spot]
                if mult > 0:
                    span_low = low - (most - mult * hi[cell])
                    span_high = high - (least - mult * lo[cell])
                    new_lo = -((-span_low) // mult)
                    new_hi = span_high // mult
                else:
                    span_low = low - (most - mult * lo[cell])
                    span_high = high - (least - mult * hi[cell])
                    new_lo = -((-span_high) // mult)
                    new_hi = span_low // mult
                if new_lo > lo[cell] or new_hi < hi[cell]:
                    if new_lo > lo[cell]:
                        if mult > 0:
                            least += mult * (new_lo - lo[cell])
                        else:
                            most += mult * (new_lo - lo[cell])
                        lo[cell] = new_lo
                    if new_hi < hi[cell]:
                        if mult > 0:
                            most += mult * (new_hi - hi[cell])
                        else:
                            least += mult * (new_hi - hi[cell])
                        hi[cell] = new_hi
                    if lo[cell] > hi[cell]:
                        return False
                    for other in by_var[cell]:
                        if other not in queued:
                            queued.add(other)
                            queue.append(other)
        return True

    lo = [b[0] for b in bounds]
    hi = [b[1] for b in bounds]
    if not narrow(lo, hi, range(len(constraints))):
        return []
    out = []
    visited = [0]

    def branch(lo, hi):
        visited[0] += 1
        if node_budget is not None and visited[0] > node_budget:
            raise TooHard("node budget spent")
        best = None
        best_open = 0
        for idx, cf, low, high in constraints:
            open_cells = [cell for cell in idx if lo[cell] < hi[cell]]
            if not open_cells:
                continue
            if best is None or len(open_cells) < best_open:
                best = open_cells
                best_open = len(open_cells)
                if best_open == 1:
                    break
        if best is None:
            open_cells = [cell for cell in range(len(lo)) if lo[cell] < hi[cell]]
            if not open_cells:
                out.append(tuple(lo))
                return
            best = open_cells
        cell = min(best, key=lambda c: (hi[c] - lo[c], c))
        for value in range(lo[cell], hi[cell] + 1):
            next_lo = list(lo)
            next_hi = list(hi)
            next_lo[cell] = next_hi[cell] = value
            if narrow(next_lo, next_hi, by_var[cell]):
                branch(next_lo, next_hi)
            if len(out) >= limit:
                return

    branch(lo, hi)
    if len(out) >= limit:
        raise Void("the bulletin leaves the trims undetermined")
    return out


# ------------------------------------------------------------- settlement


def round_half_up(value):
    if isinstance(value, Fraction):
        return (2 * value.numerator + value.denominator) // (2 * value.denominator)
    return value


def settle(extract):
    live, revision_counts = logs_in_force(extract)
    flagged, unresolved, out_of_service, qualifying = classify(extract, live)
    problem = TrimProblem(extract, qualifying)
    trims = problem.solve()

    by_play = collections.defaultdict(list)
    for item in qualifying:
        post_trim = trims[("post", item["post"])][item["cycle"]]
        value = item["airtime"] + post_trim
        if item["vendor"] is not None:
            value += trims[("vendor", item["vendor"])][item["cycle"]]
        by_play[item["play"]].append(value)

    params = extract.params
    minimum = params["min_qualifying_logs"]
    feature_floor = params["feature_floor_tenths"]
    rotation_floor = params["rotation_floor_tenths"]
    window = params["rotation_window_s"]

    records = {}
    short_plays = []
    for number in extract.play_order:
        play = extract.plays[number]
        values = by_play.get(number, [])
        count = len(values)
        total = sum(values)
        mean = Fraction(total, count) if count else None
        if number in extract.bulletin:
            credited = extract.bulletin[number]
        elif count and count >= minimum:
            credited = round_half_up(mean)
        else:
            credited = None
            short_plays.append((play, count))
        records[number] = {
            "play": number,
            "text": play["text"],
            "station": play["station"],
            "instant": play["instant"],
            "epoch": play["epoch"],
            "work": resolve_work(extract, play),
            "logs": count,
            "mean": mean,
            "credited": credited,
            "kind": None,
            "covered": 0,
        }

    plays_by_station = collections.defaultdict(list)
    for number in extract.play_order:
        plays_by_station[records[number]["station"]].append(records[number])

    for name, station in extract.stations.items():
        screen_station(extract, station, plays_by_station.get(name, []),
                       feature_floor, rotation_floor, window)

    royalties = station_royalties(extract, plays_by_station)
    return {
        "records": records,
        "plays_by_station": plays_by_station,
        "royalties": royalties,
        "trims": trims,
        "short_plays": short_plays,
        "quality": {
            "revisions": revision_counts,
            "in_force": len(live),
            "flagged": flagged,
            "unresolved": unresolved,
            "out_of_service": out_of_service,
            "qualifying": len(qualifying),
        },
    }


def resolve_work(extract, play):
    work = pick(extract.works.get(play["work_code"], []), play["instant"])
    if work is None:
        return ("code", play["work_code"], play["play"])
    return ("work", work)


def pool_run(extract, station, drawing):
    """Draw from the allowance pool in settlement order (section 6.1, 6.2)."""
    terms = extract.licence_classes.get(station["licence_class"])
    if terms is None:
        raise Void("station %s has unknown licence class" % station["station"])
    allowance = terms["weekly_allowance_tenths"]
    cap = terms["pool_cap_tenths"]
    starts = extract.params["_cycle_starts"]
    balance = 0
    position = 0
    for record in sorted(drawing, key=lambda r: (r["epoch"], r["play"])):
        while position < len(starts) and starts[position] <= record["instant"]:
            balance = min(balance + allowance, cap)
            position += 1
        covered = min(balance, record["credited"])
        balance -= covered
        record["covered"] = covered


def screen(features, rotation_floor, window):
    """Settle features as leads and rotation plays (section 5.2, 5.3)."""
    order = sorted(features, key=lambda r: (-r["credited"], -r["logs"], -r["epoch"], -r["play"]))
    for lead in order:
        if lead["kind"] is not None:
            continue
        lead["kind"] = "lead"
        for other in order:
            if other["kind"] is not None or other is lead:
                continue
            if other["work"] != lead["work"]:
                continue
            if not (lead["epoch"] <= other["epoch"] < lead["epoch"] + window):
                continue
            if other["mean"] is None or other["mean"] < rotation_floor:
                continue
            other["kind"] = "rotation"


def screen_station(extract, station, records, feature_floor, rotation_floor, window):
    credited = [r for r in records if r["credited"] is not None]
    features = []
    for record in credited:
        if record["credited"] >= feature_floor:
            features.append(record)
        else:
            record["kind"] = "background"
    terms = station["terms"]
    if terms == 3:
        pool_run(extract, station, features)
        remaining = []
        for record in features:
            if record["covered"] >= record["credited"]:
                record["kind"] = "lead"
            else:
                remaining.append(record)
        screen(remaining, rotation_floor, window)
        return
    screen(features, rotation_floor, window * (2 if terms == 1 else 1))
    drawing = [r for r in features if r["kind"] == "lead"]
    if terms == 2:
        drawing = list(features)
    pool_run(extract, station, drawing)


def station_royalties(extract, plays_by_station):
    out = {}
    for name, station in extract.stations.items():
        rates = extract.licence_classes.get(station["licence_class"])
        if rates is None:
            raise Void("station %s has unknown licence class" % name)
        fees = []
        for record in plays_by_station.get(name, []):
            if record["credited"] is None:
                continue
            if record["kind"] == "lead":
                rate = rates["feature_rate"]
                amount = record["credited"] - record["covered"]
            elif record["kind"] == "rotation":
                rate = rates["rotation_rate"]
                amount = record["credited"] - record["covered"]
            else:
                rate = rates["background_rate"]
                amount = record["credited"]
            fees.append(Fraction(rate * amount, MINUTE_TENTHS))
        if station["segment"] == "public":
            out[name] = sum(round_half_up(fee) for fee in fees)
        else:
            out[name] = round_half_up(sum(fees, Fraction(0)))
    return out


# ---------------------------------------------------------------- reports


def shared_figures(extract, outcome, names):
    records = []
    for name in names:
        records.extend(outcome["plays_by_station"].get(name, []))
    credited = [r for r in records if r["credited"] is not None]
    kinds = {"background": 0, "lead": 0, "rotation": 0}
    for record in credited:
        kinds[record["kind"]] += 1
    return {
        "stations": len(names),
        "plays": len(records),
        "credited_plays": len(credited),
        "credited_tenths": sum(r["credited"] for r in credited),
        "royalty_minor": sum(outcome["royalties"][name] for name in names),
        "kinds": kinds,
        "pool_covered_tenths": sum(r["covered"] for r in credited),
    }


def rounding_mode(segment):
    return "play" if segment == "public" else "station"


def build_reports(extract, outcome):
    params = extract.params
    records = outcome["records"]
    everything = shared_figures(extract, outcome, list(extract.stations))

    by_region = collections.OrderedDict()
    for name, _, _ in extract.regions:
        by_region[name] = []
    unassigned = []
    for station in extract.stations:
        region = extract.region_of(station)
        if region is None:
            unassigned.append(station)
        else:
            by_region[region].append(station)

    royalty_by_region = {}
    for region, names in by_region.items():
        royalty_by_region[region] = sum(outcome["royalties"][name] for name in names)
    royalty_by_region["unassigned"] = sum(outcome["royalties"][name] for name in unassigned)

    best = None
    for number in extract.play_order:
        record = records[number]
        if record["credited"] is None:
            continue
        if best is None or (-record["credited"], record["play"]) < (-best["credited"], best["play"]):
            best = record

    summary = {
        "report_id": params["report_id"],
        "plays": everything["plays"],
        "credited_plays": everything["credited_plays"],
        "credited_tenths": everything["credited_tenths"],
        "royalty_minor": everything["royalty_minor"],
        "kinds": everything["kinds"],
        "pool_covered_tenths": everything["pool_covered_tenths"],
        "royalty_by_region": royalty_by_region,
        "longest_play": None if best is None else {
            "play": best["play"], "credited_tenths": best["credited"]},
        "audited_plays": extract.bulletin_rows,
    }

    terms_counts = {"0": 0, "1": 0, "2": 0, "3": 0}
    for station in extract.stations.values():
        terms_counts[str(station["terms"])] += 1
    policy = {
        "report_id": params["report_id"],
        "cycles": len(params["_cycle_starts"]),
        "rounding": dict((segment, rounding_mode(segment))
                         for segment in ("commercial", "community", "public")),
        "terms_stations": terms_counts,
        "licence_classes": dict((name, dict(cols))
                                for name, cols in extract.licence_classes.items()),
        "feature_floor_tenths": params["feature_floor_tenths"],
        "rotation_floor_tenths": params["rotation_floor_tenths"],
        "rotation_window_s": params["rotation_window_s"],
        "min_qualifying_logs": params["min_qualifying_logs"],
        "region_alert_minor": params["region_alert_minor"],
        "station_royalty_minor": dict(outcome["royalties"]),
    }

    quality = outcome["quality"]
    issues = []
    for play, count in outcome["short_plays"]:
        issues.append("play %s: %d qualifying logs" % (play["text"], count))
    for log in quality["unresolved"]:
        issues.append("log %s: code %s unresolved at play instant"
                      % (log["text"], log["post_code"]))
    data_quality = {
        "input_file_count": extract.file_count,
        "log_rows": len(extract.log_rows),
        "revision_rows": {
            "amend": quality["revisions"]["amend"],
            "revert": quality["revisions"]["revert"],
            "withdraw": quality["revisions"]["withdraw"],
        },
        "logs_in_force": quality["in_force"],
        "flagged_logs": len(quality["flagged"]),
        "unresolved_code_logs": len(quality["unresolved"]),
        "out_of_service_logs": len(quality["out_of_service"]),
        "qualifying_logs": quality["qualifying"],
        "short_plays": len(outcome["short_plays"]),
        "issues": sorted(issues),
    }

    reports = {
        "summary.json": summary,
        "policy_audit.json": policy,
        "data_quality.json": data_quality,
    }

    for region, names in by_region.items():
        figures = shared_figures(extract, outcome, names)
        leads_by_day = collections.Counter()
        for name in names:
            for record in outcome["plays_by_station"].get(name, []):
                if record["kind"] == "lead":
                    leads_by_day[extract.civil_day(record["instant"])] += 1
        busiest = None
        for day in sorted(leads_by_day):
            if busiest is None or leads_by_day[day] > busiest[1]:
                busiest = (day, leads_by_day[day])
        report = {"name": region}
        report.update(figures)
        report["lead_plays_by_day"] = dict(leads_by_day)
        report["busiest_day"] = None if busiest is None else {
            "date": busiest[0], "lead_plays": busiest[1]}
        report["alert"] = figures["royalty_minor"] >= params["region_alert_minor"]
        reports["region_%s.json" % region] = report

    for segment in ("commercial", "public"):
        names = [name for name, station in extract.stations.items()
                 if station["segment"] == segment]
        report = {"name": segment}
        report.update(shared_figures(extract, outcome, names))
        report["rounding"] = rounding_mode(segment)
        reports["segment_%s.json" % segment] = report

    return reports


def write_reports(out_dir, reports):
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    for name in sorted(reports):
        text = json.dumps(reports[name], indent=2, sort_keys=True, ensure_ascii=True) + "\n"
        with open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    for name in sorted(reports):
        sys.stdout.write(name + "\n")


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: derive_report.py DATA_DIR OUT_DIR\n")
        return 2
    try:
        extract = Extract(argv[1])
        outcome = settle(extract)
        reports = build_reports(extract, outcome)
    except Void as exc:
        sys.stderr.write("no settlement: %s\n" % exc)
        return 1
    write_reports(argv[2], reports)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
