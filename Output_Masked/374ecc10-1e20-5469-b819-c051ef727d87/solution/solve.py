#!/usr/bin/env python3
"""Settle one airplay extract into its nine royalty reports.

Usage: derive_report.py DATA_DIR OUT_DIR
"""
from __future__ import annotations

import calendar
import csv
import itertools
import json
import os
import sys
import time

POST_TRIMS = range(-24, 25)
VENDOR_TRIMS = range(-20, 21)
REGION_FILES = ("North", "South", "West", "East")
SEGMENT_FILES = ("commercial", "public")


UNKNOWN = "unknown"


class VoidSettlement(Exception):
    """The settlement cannot be issued for this extract."""


class BadExtract(Exception):
    """A required file is missing or malformed."""


# ----------------------------------------------------------------------------- reading
def instant(text: str) -> int:
    try:
        return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError as exc:
        raise BadExtract(f"bad instant {text!r}") from exc


def maybe_instant(text: str) -> int | None:
    return instant(text) if text else None


def table(data_dir: str, name: str, columns: tuple[str, ...]) -> list[dict[str, str]]:
    path = os.path.join(data_dir, name)
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            header = next(reader)
            missing = [c for c in columns if c not in header]
            if missing:
                raise BadExtract(f"{name}: missing columns {missing}")
            rows = []
            for line_no, row in enumerate(reader, start=2):
                if not row:
                    continue
                if len(row) != len(header):
                    raise BadExtract(f"{name}:{line_no}: expected {len(header)} fields, found {len(row)}")
                rows.append(dict(zip(header, row)))
            return rows
    except (OSError, StopIteration) as exc:
        raise BadExtract(f"{name}: unreadable") from exc


def as_int(value: str, where: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise BadExtract(f"{where}: not an integer: {value!r}") from exc


def round_half_up(num: int, den: int) -> int:
    return (2 * num + den) // (2 * den)


class Interval:
    """Half-open validity interval; a blank end is open."""

    __slots__ = ("start", "stop")

    def __init__(self, start: int | None, stop: int | None) -> None:
        self.start, self.stop = start, stop

    def holds(self, t: int) -> bool:
        return (self.start is None or self.start <= t) and (self.stop is None or t < self.stop)


class Extract:
    def __init__(self, data_dir: str) -> None:
        self.data_dir = data_dir
        try:
            with open(os.path.join(data_dir, "parameters.json"), encoding="utf-8") as fh:
                self.params = json.load(fh)
            self.cycles = [instant(c) for c in self.params["cycle_starts"]]
            civ = self.params["civil_time"]
            self.std_off = int(civ["standard_offset_min"])
            self.sum_off = int(civ["summer_offset_min"])
            self.summer = Interval(instant(civ["summer_start"]), instant(civ["summer_end"]))
            self.min_logs = int(self.params["min_qualifying_logs"])
            self.feature_floor = int(self.params["feature_floor_tenths"])
            self.rotation_floor = int(self.params["rotation_floor_tenths"])
            self.window = int(self.params["rotation_window_s"])
            self.alert = int(self.params["region_alert_minor"])
            self.report_id = str(self.params["report_id"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise BadExtract(f"parameters.json: {exc}") from exc
        if not self.cycles or sorted(self.cycles) != self.cycles:
            raise BadExtract("parameters.json: cycle_starts must be ascending")

        self.codes: dict[str, list[tuple[str, Interval]]] = {}
        for r in table(data_dir, "post_codes.csv", ("code", "post", "valid_from", "valid_to")):
            self.codes.setdefault(r["code"], []).append(
                (r["post"], Interval(maybe_instant(r["valid_from"]), maybe_instant(r["valid_to"]))))
        exponents = {r["post_class"]: as_int(r["unit_exponent"], "post_classes.csv")
                     for r in table(data_dir, "post_classes.csv", ("post_class", "unit_exponent"))}
        self.posts: dict[str, tuple[int, Interval]] = {}
        for r in table(data_dir, "posts.csv", ("post", "post_class", "in_service_from", "in_service_to")):
            if r["post_class"] not in exponents:
                raise BadExtract(f"posts.csv: unknown class {r['post_class']}")
            self.posts[r["post"]] = (exponents[r["post_class"]],
                                     Interval(maybe_instant(r["in_service_from"]), maybe_instant(r["in_service_to"])))
        self.membership: dict[str, list[tuple[str, Interval]]] = {}
        for r in table(data_dir, "vendor_roll.csv", ("post", "vendor", "member_from", "member_to")):
            self.membership.setdefault(r["post"], []).append(
                (r["vendor"], Interval(maybe_instant(r["member_from"]), maybe_instant(r["member_to"]))))
        self.stations: dict[str, dict] = {}
        for r in table(data_dir, "stations.csv", ("station", "segment", "licence_class", "area", "terms")):
            terms = as_int(r["terms"], "stations.csv terms")
            if terms not in (0, 1, 2, 3):
                raise BadExtract(f"stations.csv: terms {terms}")
            self.stations[r["station"]] = {"segment": r["segment"], "licence": r["licence_class"],
                                           "area": as_int(r["area"], "stations.csv area"), "terms": terms}
        cols = ("licence_class", "feature_rate", "rotation_rate", "background_rate", "weekly_allowance_tenths", "pool_cap_tenths")
        self.licences = {r["licence_class"]: {c: as_int(r[c], "licence_classes.csv") for c in cols[1:]}
                         for r in table(data_dir, "licence_classes.csv", cols)}
        self.works: dict[str, list[tuple[str, Interval]]] = {}
        for r in table(data_dir, "works.csv", ("work_code", "work", "valid_from", "valid_to")):
            self.works.setdefault(r["work_code"], []).append(
                (r["work"], Interval(maybe_instant(r["valid_from"]), maybe_instant(r["valid_to"]))))
        self.regions = [(r["region"], as_int(r["area_from"], "region_bounds.csv"), as_int(r["area_to"], "region_bounds.csv"))
                        for r in table(data_dir, "region_bounds.csv", ("region", "area_from", "area_to"))]
        self.audit = {}
        for r in table(data_dir, "audit_bulletin.csv", ("play", "audited_tenths")):
            self.audit[as_int(r["play"], "audit_bulletin.csv")] = as_int(r["audited_tenths"], "audit_bulletin.csv")
        self.plays: dict[int, dict] = {}
        for r in table(data_dir, "plays.csv", ("play", "station", "work_code", "instant")):
            no = as_int(r["play"], "plays.csv")
            if r["station"] not in self.stations:
                raise BadExtract(f"plays.csv: unknown station {r['station']}")
            self.plays[no] = {"play": no, "station": r["station"], "work_code": r["work_code"], "t": instant(r["instant"])}
        self.log_rows = table(data_dir, "logs.csv", ("log", "play", "post_code", "source", "logged", "flag", "kind", "revises"))
        for st in self.stations.values():
            if st["licence"] not in self.licences:
                raise BadExtract(f"stations.csv: unknown licence class {st['licence']}")
        self.file_count = sum(1 for name in os.listdir(data_dir) if os.path.isfile(os.path.join(data_dir, name)))

    def cycle_of(self, t: int) -> int:
        idx = 0
        for i, c in enumerate(self.cycles):
            if c <= t:
                idx = i
        return idx

    def lookup(self, table_: dict, key: str, t: int):
        for value, iv in table_.get(key, ()):
            if iv.holds(t):
                return value
        return None


# ----------------------------------------------------------------------------- log screening
class Ledger:
    """Logs in force after revisions, screened for qualification."""

    def __init__(self, ex: Extract) -> None:
        self.ex = ex
        originals: dict[int, dict] = {}
        current: dict[int, dict] = {}
        self.revisions = {"amend": 0, "revert": 0, "withdraw": 0}
        for row in sorted(ex.log_rows, key=lambda r: as_int(r["log"], "logs.csv log")):
            no = int(row["log"])
            kind = row["kind"]
            if kind == "O":
                originals[no] = row
                current[no] = row
                continue
            target = as_int(row["revises"], "logs.csv revises")
            if target not in originals:
                raise BadExtract(f"logs.csv: log {no} revises unknown log {target}")
            if kind == "A":
                current[target] = row
                self.revisions["amend"] += 1
            elif kind == "W":
                current.pop(target, None)
                self.revisions["withdraw"] += 1
            elif kind == "R":
                current[target] = originals[target]
                self.revisions["revert"] += 1
            else:
                raise BadExtract(f"logs.csv: unknown kind {kind!r}")
        self.in_force = current
        self.flagged = self.unresolved = self.out_of_service = 0
        self.issues: list[str] = []
        self.qualifying: dict[int, list[dict]] = {no: [] for no in ex.plays}
        for no in sorted(current):
            row = current[no]
            play_no = as_int(row["play"], "logs.csv play")
            if play_no not in ex.plays:
                raise BadExtract(f"logs.csv: log {no} names unknown play {play_no}")
            t = ex.plays[play_no]["t"]
            if row["flag"]:
                self.flagged += 1
                continue
            post = ex.lookup(ex.codes, row["post_code"], t)
            if post is None:
                self.unresolved += 1
                self.issues.append(f"log {no}: code {row['post_code']} unresolved at play instant")
                continue
            if post not in ex.posts:
                raise BadExtract(f"post_codes.csv names unknown post {post}")
            exponent, service = ex.posts[post]
            if not service.holds(t):
                self.out_of_service += 1
                continue
            written = as_int(row["logged"], "logs.csv logged")
            tenths = written if exponent == 1 else round_half_up(written, 10 ** (exponent - 1))
            relay = row["source"] == "R"
            if relay:
                tenths = round_half_up(tenths, 2)
            elif row["source"] != "A":
                raise BadExtract(f"logs.csv: log {no} source {row['source']!r}")
            vendor = ex.lookup(ex.membership, post, t)
            if vendor is None:
                raise BadExtract(f"vendor_roll.csv: post {post} has no vendor at log {no}")
            self.qualifying[play_no].append({"post": post, "vendor": vendor, "relay": relay, "base": tenths,
                                             "cycle": ex.cycle_of(t)})


# ----------------------------------------------------------------------------- trim recovery
class Model:
    """Bulletin windows over trim variables for one placement of changes.

    Windows over the same trims are intersected, and pairs of windows whose trims differ in at
    most three places are subtracted into narrow difference rules; bounds are then tightened by
    interval propagation and the remaining choices settled by a pruned depth-first search.
    """

    def __init__(self, windows: list, placement: dict[str, tuple[int, ...]], max_support: int = 3) -> None:
        self.index: dict[tuple[str, int], int] = {}
        self.lo: list[int] = []
        self.hi: list[int] = []
        self.placement = placement
        self.max_support = max_support
        merged: dict[tuple, list[int]] = {}
        for cycle, terms, low, high in windows:
            agg: dict[int, int] = {}
            for key, coef in terms.items():
                v = self.var(key, cycle)
                agg[v] = agg.get(v, 0) + coef
            sig = tuple(sorted(agg.items()))
            if sig in merged:
                merged[sig][0] = max(merged[sig][0], low)
                merged[sig][1] = min(merged[sig][1], high)
            else:
                merged[sig] = [low, high]
        self.cons: list[tuple[tuple[tuple[int, int], ...], int, int]] = [(sig, b[0], b[1]) for sig, b in merged.items()]
        groups = list(merged.items()) if self.max_support else []
        masks = [sum(1 << v for v, _ in sig) for sig, _ in groups]
        for i in range(len(groups)):
            si, (li, ui) = groups[i]
            mi = masks[i]
            for j in range(i + 1, len(groups)):
                if (mi ^ masks[j]).bit_count() > self.max_support:
                    continue
                sj, (lj, uj) = groups[j]
                diff = dict(si)
                for v, c in sj:
                    diff[v] = diff.get(v, 0) - c
                support = tuple(sorted((v, c) for v, c in diff.items() if c))
                if 0 < len(support) <= self.max_support:
                    self.cons.append((support, li - uj, ui - lj))
        self.uses: list[list[int]] = [[] for _ in self.lo]
        for ci, (terms, _, _) in enumerate(self.cons):
            for v, _ in terms:
                self.uses[v].append(ci)

    def run(self, key: str, cycle: int) -> int:
        return sum(1 for c in self.placement.get(key, ()) if c <= cycle)

    def var(self, key: str, cycle: int) -> int:
        k = (key, self.run(key, cycle))
        if k not in self.index:
            self.index[k] = len(self.lo)
            rng = POST_TRIMS if key.startswith("P") else VENDOR_TRIMS
            self.lo.append(rng.start)
            self.hi.append(rng.stop - 1)
        return self.index[k]

    def tighten(self, lo: list[int], hi: list[int], pending) -> bool:
        queued = set(pending)
        stack = list(queued)
        cons, uses = self.cons, self.uses
        while stack:
            ci = stack.pop()
            queued.discard(ci)
            terms, low, high = cons[ci]
            while True:
                least = most = 0
                for v, a in terms:
                    if a > 0:
                        least += a * lo[v]
                        most += a * hi[v]
                    else:
                        least += a * hi[v]
                        most += a * lo[v]
                if least > high or most < low:
                    return False
                if most - least <= high - low:
                    break  # every assignment inside the box meets this window
                moved = []
                for v, a in terms:
                    if a > 0:
                        new_lo = -((most - a * hi[v] - low) // a)
                        new_hi = (high - least + a * lo[v]) // a
                    else:
                        new_hi = (most - a * lo[v] - low) // -a
                        new_lo = -((high - least + a * hi[v]) // -a)
                    if new_lo > lo[v] or new_hi < hi[v]:
                        if new_lo > lo[v]:
                            lo[v] = new_lo
                        if new_hi < hi[v]:
                            hi[v] = new_hi
                        if lo[v] > hi[v]:
                            return False
                        moved.append(v)
                if not moved:
                    break
                for v in moved:
                    for other in uses[v]:
                        if other != ci and other not in queued:
                            queued.add(other)
                            stack.append(other)
        return True

    def find(self, lo: list[int] | None = None, hi: list[int] | None = None, budget: int = 0):
        """A solution, None when there is none, or UNKNOWN when a positive node budget runs out."""
        lo = list(self.lo if lo is None else lo)
        hi = list(self.hi if hi is None else hi)
        if not self.tighten(lo, hi, range(len(self.cons))):
            return None
        live = [v for v in range(len(lo)) if self.uses[v]]
        stack = [(lo, hi)]
        nodes = 0
        while stack:
            nodes += 1
            if budget and nodes > budget:
                return UNKNOWN
            lo, hi = stack.pop()
            best = None
            for v in live:
                width = hi[v] - lo[v]
                if width and (best is None or (width, -len(self.uses[v])) < best[0]):
                    best = ((width, -len(self.uses[v])), v)
            if best is None:
                return lo
            v = best[1]
            mid = (lo[v] + hi[v]) // 2
            for value in sorted(range(lo[v], hi[v] + 1), key=lambda x: -abs(x - mid)):
                nlo, nhi = list(lo), list(hi)
                nlo[v] = nhi[v] = value
                if self.tighten(nlo, nhi, self.uses[v]):
                    stack.append((nlo, nhi))
        return None

    def pinned(self, solution: list[int], needed: set[int]) -> bool:
        """True when every solution agrees with `solution` on the needed variables."""
        if any(not self.uses[v] for v in needed):
            return False
        lo, hi = list(self.lo), list(self.hi)
        if not self.tighten(lo, hi, range(len(self.cons))):
            return False
        live = [v for v in range(len(lo)) if self.uses[v]]
        stack = [(lo, hi)]
        while stack:
            lo, hi = stack.pop()
            if all(lo[v] == hi[v] == solution[v] for v in needed):
                continue  # every completion of this box agrees on the needed variables
            best = None
            for v in live:
                width = hi[v] - lo[v]
                if width and (best is None or (width, -len(self.uses[v])) < best[0]):
                    best = ((width, -len(self.uses[v])), v)
            if best is None:
                return False  # a full solution that differs on a needed variable
            v = best[1]
            mid = (lo[v] + hi[v]) // 2
            for value in sorted(range(lo[v], hi[v] + 1), key=lambda x: -abs(x - mid)):
                nlo, nhi = list(lo), list(hi)
                nlo[v] = nhi[v] = value
                if self.tighten(nlo, nhi, self.uses[v]):
                    stack.append((nlo, nhi))
        return True


class TrimFit:
    def __init__(self, ex: Extract, ledger: Ledger) -> None:
        self.ex = ex
        self.ncycles = len(ex.cycles)
        self.windows: list = []
        for play_no, listed in sorted(ex.audit.items()):
            if play_no not in ex.plays:
                raise VoidSettlement(f"bulletin names unknown play {play_no}")
            logs = ledger.qualifying[play_no]
            n = len(logs)
            if n < ex.min_logs:
                raise VoidSettlement(f"bulletin play {play_no} has no credited airtime")
            base = sum(lg["base"] for lg in logs)
            terms: dict[str, int] = {}
            for lg in logs:
                terms["P" + lg["post"]] = terms.get("P" + lg["post"], 0) + 1
                if lg["relay"]:
                    terms["V" + lg["vendor"]] = terms.get("V" + lg["vendor"], 0) + 1
            # half up: 2n*listed - n <= 2*sum < 2n*listed + n
            low = -((n - 2 * n * listed) // 2) - base
            high = -((-(2 * n * listed + n)) // 2) - 1 - base
            self.windows.append((logs[0]["cycle"], terms, low, high))
        self.needed: set[tuple[str, int]] = set()
        for logs in ledger.qualifying.values():
            for lg in logs:
                self.needed.add(("P" + lg["post"], lg["cycle"]))
                if lg["relay"]:
                    self.needed.add(("V" + lg["vendor"], lg["cycle"]))
        self.keys = sorted({k for _, terms, _, _ in self.windows for k in terms} | {k for k, _ in self.needed})
        self._seen: dict = {}

    def keys_seen(self, first: int, last: int) -> set[str]:
        key = (first, last)
        if key not in self._seen:
            self._seen[key] = {k for c, terms, _, _ in self.windows if first <= c < last for k in terms}
        return self._seen[key]

    def fits(self, placement: dict[str, tuple[int, ...]], budget: int = 0):
        quick = Model(self.windows, placement, max_support=0)
        lo, hi = list(quick.lo), list(quick.hi)
        if not quick.tighten(lo, hi, range(len(quick.cons))):
            return None
        model = Model(self.windows, placement)
        sol = model.find(budget=budget)
        if sol is None or sol is UNKNOWN:
            return sol
        return model, sol

    def placements(self, k: int):
        """Change placements with k changes.

        A history whose changes all fall on the trims of a set K is admitted by the model that
        leaves every trim of K free in every cycle, so only sets K passing that test are expanded.
        """
        n = self.ncycles
        every = tuple(range(1, n))
        for keys in itertools.combinations_with_replacement(self.keys, k):
            distinct = sorted(set(keys))
            if self.fits({key: every for key in distinct}, budget=12) is None:
                continue
            slots = {key: [c for c in every if key in self.keys_seen(0, c) and key in self.keys_seen(c, n)]
                     for key in distinct}
            per_key = []
            for key in distinct:
                per_key.append([(key, cs) for cs in itertools.combinations(slots[key], keys.count(key))])
            for combo in itertools.product(*per_key):
                pl = {key: cs for key, cs in combo}
                if any(key not in self.keys_seen(a, b)
                       for key, cs in pl.items() for a, b in zip((0,) + cs, cs + (n,))):
                    continue
                yield pl

    def solve(self) -> dict[tuple[str, int], int]:
        every = tuple(range(1, self.ncycles))
        loose = Model(self.windows, {key: every for key in self.keys}, max_support=0)
        if not loose.tighten(list(loose.lo), list(loose.hi), range(len(loose.cons))):
            raise VoidSettlement("no trim history agrees with the audit bulletin")
        for k in range(0, len(self.keys) * (self.ncycles - 1) + 1):
            cands = [{}] if k == 0 else self.placements(k)
            adopted = [fit for fit in map(self.fits, cands) if fit is not None]
            if not adopted:
                continue
            values: dict[tuple[str, int], int] | None = None
            for model, sol in adopted:
                needed_vars = set()
                mine: dict[tuple[str, int], int] = {}
                for key, cycle in self.needed:
                    v = model.var(key, cycle) if (key, model.run(key, cycle)) in model.index else None
                    if v is None or v >= len(model.uses):
                        raise VoidSettlement(f"trim {key[1:]} in cycle {cycle + 1} is not settled by the bulletin")
                    needed_vars.add(v)
                    mine[(key, cycle)] = sol[v]
                if not model.pinned(sol, needed_vars):
                    raise VoidSettlement("the audit bulletin admits two trim histories")
                if values is None:
                    values = mine
                elif values != mine:
                    raise VoidSettlement("the audit bulletin admits two trim histories")
            return values or {}
        raise VoidSettlement("no trim history agrees with the audit bulletin")


# ----------------------------------------------------------------------------- settlement
class Settlement:
    def __init__(self, data_dir: str) -> None:
        ex = self.ex = Extract(data_dir)
        led = self.ledger = Ledger(ex)
        self.trims = TrimFit(ex, led).solve()
        self.short: list[int] = []
        for no, play in ex.plays.items():
            logs = led.qualifying[no]
            play["n"] = len(logs)
            play["total"] = sum(lg["base"] + self.trims[("P" + lg["post"], lg["cycle"])]
                                + (self.trims[("V" + lg["vendor"], lg["cycle"])] if lg["relay"] else 0) for lg in logs)
            if len(logs) < ex.min_logs:
                play["credited"] = None
                self.short.append(no)
                led.issues.append(f"play {no}: {len(logs)} qualifying logs")
            elif no in ex.audit:
                play["credited"] = ex.audit[no]
            else:
                play["credited"] = round_half_up(play["total"], len(logs))
            play["work"] = ex.lookup(ex.works, play["work_code"], play["t"])
            if play["work"] is None:
                raise BadExtract(f"works.csv: code {play['work_code']} unresolved for play {no}")
        self.roles: dict[int, str] = {}
        self.covered: dict[int, int] = {}
        self.station_royalty: dict[str, int] = {}
        for sid in sorted(ex.stations):
            self.settle_station(sid)

    # stage 1
    def screen(self, feats: list[dict], window: int) -> dict[int, str]:
        roles: dict[int, str] = {}
        ranked = sorted(feats, key=lambda p: (p["credited"], p["n"], p["t"], p["play"]), reverse=True)
        for lead in ranked:
            if lead["play"] in roles:
                continue
            roles[lead["play"]] = "lead"
            for other in feats:
                if other["play"] in roles or other["work"] != lead["work"]:
                    continue
                if lead["t"] <= other["t"] < lead["t"] + window and other["total"] >= self.ex.rotation_floor * other["n"]:
                    roles[other["play"]] = "rotation"
        return roles

    # stage 2
    def draw(self, items: list[dict], licence: dict, drawing) -> dict[int, int]:
        taken: dict[int, int] = {}
        balance = 0
        starts = list(self.ex.cycles)
        for play in sorted(items, key=lambda p: (p["t"], p["play"])):
            while starts and starts[0] <= play["t"]:
                starts.pop(0)
                balance = min(balance + licence["weekly_allowance_tenths"], licence["pool_cap_tenths"])
            if drawing(play):
                got = min(balance, play["credited"])
                balance -= got
                taken[play["play"]] = got
        return taken

    def settle_station(self, sid: str) -> None:
        ex = self.ex
        st = ex.stations[sid]
        licence = ex.licences[st["licence"]]
        mine = [p for p in ex.plays.values() if p["station"] == sid and p["credited"] is not None]
        feats = [p for p in mine if p["credited"] >= ex.feature_floor]
        if st["terms"] == 3:
            cover = self.draw(feats, licence, lambda p: True)
            roles = {p["play"]: "lead" for p in feats}
            roles.update(self.screen([p for p in feats if p["credited"] > cover.get(p["play"], 0)], ex.window))
        else:
            roles = self.screen(feats, ex.window * (2 if st["terms"] == 1 else 1))
            if st["terms"] == 2:
                cover = self.draw(feats, licence, lambda p: True)
            else:
                cover = self.draw(feats, licence, lambda p: roles[p["play"]] == "lead")
        parts = []
        for p in mine:
            role = roles.get(p["play"], "background")
            got = cover.get(p["play"], 0)
            self.roles[p["play"]] = role
            self.covered[p["play"]] = got
            if role == "lead":
                parts.append((p["credited"] - got) * licence["feature_rate"])
            elif role == "rotation":
                parts.append((p["credited"] - got) * licence["rotation_rate"])
            else:
                parts.append(p["credited"] * licence["background_rate"])
        if st["segment"] == "public":
            self.station_royalty[sid] = sum(round_half_up(x, 600) for x in parts)
        else:
            self.station_royalty[sid] = round_half_up(sum(parts), 600)

    # reports
    def region(self, sid: str) -> str | None:
        area = self.ex.stations[sid]["area"]
        for name, lo, hi in self.ex.regions:
            if lo <= area < hi:
                return name
        return None

    def civil_day(self, t: int) -> str:
        off = self.ex.sum_off if self.ex.summer.holds(t) else self.ex.std_off
        return time.strftime("%Y-%m-%d", time.gmtime(t + 60 * off))

    def figures(self, sids: set[str]) -> dict:
        plays = [p for p in self.ex.plays.values() if p["station"] in sids]
        credited = [p for p in plays if p["credited"] is not None]
        kinds = {"background": 0, "lead": 0, "rotation": 0}
        for p in credited:
            kinds[self.roles[p["play"]]] += 1
        return {"stations": len(sids), "plays": len(plays), "credited_plays": len(credited),
                "credited_tenths": sum(p["credited"] for p in credited),
                "royalty_minor": sum(self.station_royalty[s] for s in sids), "kinds": kinds,
                "pool_covered_tenths": sum(self.covered[p["play"]] for p in credited)}

    def reports(self) -> dict[str, dict]:
        ex = self.ex
        out: dict[str, dict] = {}
        members: dict[str | None, set[str]] = {}
        for sid in ex.stations:
            members.setdefault(self.region(sid), set()).add(sid)
        for name in REGION_FILES:
            sids = members.get(name, set())
            body = self.figures(sids)
            per_day: dict[str, int] = {}
            for p in ex.plays.values():
                if p["station"] in sids and self.roles.get(p["play"]) == "lead":
                    day = self.civil_day(p["t"])
                    per_day[day] = per_day.get(day, 0) + 1
            busiest = None
            for day in sorted(per_day):
                if busiest is None or per_day[day] > busiest["lead_plays"]:
                    busiest = {"date": day, "lead_plays": per_day[day]}
            body.update(name=name, lead_plays_by_day=per_day, busiest_day=busiest,
                        alert=body["royalty_minor"] >= ex.alert)
            out[f"region_{name}.json"] = body
        for seg in SEGMENT_FILES:
            body = self.figures({s for s, st in ex.stations.items() if st["segment"] == seg})
            body.update(name=seg, rounding="play" if seg == "public" else "station")
            out[f"segment_{seg}.json"] = body
        whole = self.figures(set(ex.stations))
        longest = None
        for p in ex.plays.values():
            if p["credited"] is None:
                continue
            if longest is None or (p["credited"], -p["play"]) > (longest["credited_tenths"], -longest["play"]):
                longest = {"play": p["play"], "credited_tenths": p["credited"]}
        by_region = {name: sum(self.station_royalty[s] for s in members.get(name, set())) for name, _, _ in ex.regions}
        by_region["unassigned"] = sum(self.station_royalty[s] for s in members.get(None, set()))
        out["summary.json"] = {
            "report_id": ex.report_id, "plays": whole["plays"], "credited_plays": whole["credited_plays"],
            "credited_tenths": whole["credited_tenths"], "royalty_minor": whole["royalty_minor"],
            "royalty_by_region": by_region, "kinds": whole["kinds"],
            "pool_covered_tenths": whole["pool_covered_tenths"], "longest_play": longest,
            "audited_plays": len(ex.audit),
        }
        terms = {str(k): 0 for k in range(4)}
        for st in ex.stations.values():
            terms[str(st["terms"])] += 1
        out["policy_audit.json"] = {
            "report_id": ex.report_id, "cycles": len(ex.cycles),
            "rounding": {"commercial": "station", "community": "station", "public": "play"},
            "terms_stations": terms, "licence_classes": ex.licences,
            "feature_floor_tenths": ex.feature_floor, "rotation_floor_tenths": ex.rotation_floor,
            "rotation_window_s": ex.window, "min_qualifying_logs": ex.min_logs, "region_alert_minor": ex.alert,
            "station_royalty_minor": self.station_royalty,
        }
        led = self.ledger
        out["data_quality.json"] = {
            "input_file_count": ex.file_count, "log_rows": len(ex.log_rows), "revision_rows": led.revisions,
            "logs_in_force": len(led.in_force), "flagged_logs": led.flagged,
            "unresolved_code_logs": led.unresolved, "out_of_service_logs": led.out_of_service,
            "qualifying_logs": sum(len(v) for v in led.qualifying.values()), "short_plays": len(self.short),
            "issues": sorted(led.issues),
        }
        return out


# ----------------------------------------------------------------------------- what-if copies
def _read_all(data_dir: str) -> dict[str, str]:
    files = {}
    for name in sorted(os.listdir(data_dir)):
        path = os.path.join(data_dir, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                files[name] = fh.read()
    return files


def _flag_logs(files: dict[str, str], numbers: set[int]) -> dict[str, str]:
    lines = files["logs.csv"].splitlines()
    for i in range(1, len(lines)):
        fields = lines[i].split(",")
        if int(fields[0]) in numbers:
            fields[5] = "F"
            lines[i] = ",".join(fields)
    return dict(files, **{"logs.csv": "\n".join(lines) + "\n"})


def _append(files: dict[str, str], name: str, rows: list[str]) -> dict[str, str]:
    return dict(files, **{name: files[name] + "".join(r + "\n" for r in rows)})


def _with_param(files: dict[str, str], key: str, value: int) -> dict[str, str]:
    params = json.loads(files["parameters.json"])
    params[key] = value
    return dict(files, **{"parameters.json": json.dumps(params, indent=2, sort_keys=True) + "\n"})


def _settle(files: dict[str, str], work: str, tag: str) -> Settlement:
    folder = os.path.join(work, tag)
    os.makedirs(folder)
    for name, text in files.items():
        with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
            fh.write(text)
    return Settlement(folder)


def what_ifs(data_dir: str) -> dict[int, int]:
    import tempfile
    shipped = _read_all(data_dir)
    copy_a = _flag_logs(shipped, {18539, 12580, 46, 47})
    copy_b = _append(copy_a, "logs.csv", ["22995,13431,SKFN,A,1905,,A,22006"])
    copy_c = _with_param(copy_a, "rotation_window_s", 43200)
    copy_d = _append(copy_c, "audit_bulletin.csv", ["12199,1871", "12203,205"])
    answers: dict[int, int] = {}
    with tempfile.TemporaryDirectory() as work:
        rb = _settle(copy_b, work, "b").reports()
        answers[1] = rb["summary.json"]["royalty_minor"]
        answers[2] = rb["summary.json"]["pool_covered_tenths"]
        south = rb["region_South.json"]["royalty_minor"] // 100 * 100
        for limit, expect in ((south, True), (south + 100, False)):
            rep = _settle(_with_param(copy_b, "region_alert_minor", limit), work, f"b_alert_{limit}").reports()
            assert rep["region_South.json"]["alert"] is expect
        answers[3] = south
        answers[4] = rb["segment_commercial.json"]["royalty_minor"]
        d = _settle(copy_d, work, "d")
        rd = d.reports()
        play = d.ex.plays[12687]
        floor = play["total"] // play["n"] // 10 * 10
        for limit, expect in ((floor, "rotation"), (floor + 10, "lead")):
            probe = _settle(_with_param(copy_d, "rotation_floor_tenths", limit), work, f"d_rot_{limit}")
            assert probe.roles[12687] == expect, (limit, probe.roles[12687])
        answers[5] = floor
        answers[6] = rd["summary.json"]["royalty_minor"]
        answers[7] = _settle(copy_c, work, "c").reports()["summary.json"]["kinds"]["rotation"]
        feature = d.ex.plays[12225]["credited"]
        for limit, expect in ((feature, True), (feature + 1, False)):
            probe = _settle(_with_param(copy_d, "feature_floor_tenths", limit), work, f"d_feat_{limit}")
            assert (probe.roles[12225] != "background") is expect
        answers[8] = feature
        answers[9] = rd["segment_commercial.json"]["royalty_minor"]
        answers[10] = rd["region_East.json"]["royalty_minor"]
    return answers


def render(obj: dict) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "--what-ifs":
        for number, value in sorted(what_ifs(argv[2]).items()):
            print(f"{number}: {value}")
        return 0
    if len(argv) != 3:
        print("usage: derive_report.py DATA_DIR OUT_DIR", file=sys.stderr)
        return 2
    data_dir, out_dir = argv[1], argv[2]
    try:
        reports = Settlement(data_dir).reports()
    except (VoidSettlement, BadExtract) as exc:
        print(f"settlement not issued: {exc}", file=sys.stderr)
        return 1
    texts = {name: render(body) for name, body in reports.items()}
    os.makedirs(out_dir, exist_ok=True)
    for name in sorted(texts):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(texts[name])
    for name in sorted(texts):
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
