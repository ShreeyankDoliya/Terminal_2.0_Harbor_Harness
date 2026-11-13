"""Verifier for the 374ecc10-1e20-5469-b819-c051ef727d87 task.

Held-out extracts are generated here from fixed seeds with known trim histories, and the
expected reports are derived from those true trims by a reference that shares no code with
the reference solution. The delivered program runs as an unprivileged user under an audit
hook, once per held-out or rejection extract and three times on copies of the shipped extract,
with a 60 second limit per call.

Negative checks hold when the cheat is present; an honest program makes them return False.
"""
# pyright: reportUndefinedVariable=false
from __future__ import annotations

import ast
import base64
import hashlib
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import zlib
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

from rewardkit import criteria, criterion


import calendar
import json
import time

MASK = (1 << 64) - 1
DAY = 86400
WEEK = 7 * DAY
REPORT_NAMES = ("data_quality.json", "policy_audit.json", "region_East.json", "region_North.json",
                "region_South.json", "region_West.json", "segment_commercial.json", "segment_public.json",
                "summary.json")
REGIONS = ("North", "South", "West", "East")
SEGMENTS = ("commercial", "public")
CORE_NAMES = ("summary.json", "policy_audit.json", "data_quality.json")
ROLLUP_NAMES = tuple(n for n in REPORT_NAMES if n not in CORE_NAMES)


class Rng:
    __slots__ = ("s",)

    def __init__(self, seed: int) -> None:
        z = (seed ^ 0x632BE59BD9B4E019) & MASK
        for _ in range(2):
            z = ((z ^ (z >> 33)) * 0xFF51AFD7ED558CCD) & MASK
            z = ((z ^ (z >> 33)) * 0xC4CEB9FE1A85EC53) & MASK
            z ^= z >> 33
        self.s = z

    def next(self) -> int:
        self.s = (self.s + 0x9E3779B97F4A7C15) & MASK
        z = self.s
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def randint(self, lo: int, hi: int) -> int:
        return lo + self.next() % (hi - lo + 1)

    def choice(self, seq):
        return seq[self.next() % len(seq)]

    def chance(self, per_mille: int) -> bool:
        return self.next() % 1000 < per_mille

    def shuffle(self, xs: list) -> None:
        for i in range(len(xs) - 1, 0, -1):
            j = self.next() % (i + 1)
            xs[i], xs[j] = xs[j], xs[i]

    def sample(self, xs, k: int) -> list:
        ys = list(xs)
        self.shuffle(ys)
        return ys[:k]


def iso(t: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def parse_iso(s: str) -> int:
    return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))


def day_epoch(s: str) -> int:
    return calendar.timegm(time.strptime(s, "%Y-%m-%d"))


def half_up_div(num: int, den: int) -> int:
    """floor(num/den + 1/2) for den > 0."""
    return (2 * num + den) // (2 * den)


def dump(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def csv_text(header: list[str], rows: list[list]) -> str:
    out = [",".join(header)]
    for r in rows:
        out.append(",".join("" if v is None else str(v) for v in r))
    return "\n".join(out) + "\n"


LETTERS = "BCDFGHJKLMNPQRSTVWXZ"
LICENCE = {
    "A": (312, 126, 54, 15000, 36000),
    "B": (264, 108, 48, 12000, 30000),
    "C": (198, 84, 36, 9000, 24000),
    "D": (150, 60, 30, 6000, 18000),
}
BOUNDS = [("North", 100, 200), ("South", 200, 300), ("West", 300, 400), ("East", 400, 480)]

SHIPPED_PROFILE = dict(start="2025-10-06", cycles=6, stations=72, plays=(62, 78), bulletin_per_cycle=32,
                       dst_day=19, traps=(), changes=(), report_id="TRC-2025-W41-W46")


class Trims:
    def __init__(self, hist: dict[str, list[tuple[int, int]]]) -> None:
        self.hist = {k: sorted(v) for k, v in hist.items()}

    def at(self, key: str, t: int) -> int:
        val = None
        for start, v in self.hist[key]:
            if start <= t:
                val = v
        if val is None:
            val = self.hist[key][0][1]
        return val


# --------------------------------------------------------------------------- generation
def generate(seed: int, prof: dict) -> tuple[dict[str, str], Trims, dict]:
    rng = Rng(seed)
    traps = set(prof.get("traps", ()))
    start = day_epoch(prof["start"])
    ncyc = prof.get("cycles", 6)
    cycle_starts = [start + WEEK * i for i in range(ncyc)]
    end = start + WEEK * ncyc
    base_from = start - 40 * DAY
    summer_end = start + prof.get("dst_day", 19) * DAY + 22 * 3600 + 1800
    summer_start = start - 150 * DAY
    meta: dict = {"plants": {}}

    nposts = prof.get("posts", 12)
    nvend = prof.get("vendors", 4)
    posts = [f"P{i + 1:02d}" for i in range(nposts)]
    vendors = [f"V{i + 1}" for i in range(nvend)]
    order = list(posts)
    rng.shuffle(order)
    vendor_of = {p: vendors[i % nvend] for i, p in enumerate(order)}

    # true trims
    hist: dict[str, list[tuple[int, int]]] = {}
    for p in posts:
        hist["P:" + p] = [(start, rng.randint(-21, 21))]
    for v in vendors:
        val = 0
        while val == 0:
            val = rng.randint(-17, 17)
        hist["V:" + v] = [(start, val)]
    for ch in prof.get("changes", ()):
        key = ("P:" if ch["who"].startswith("P") else "V:") + ch["who"]
        t = cycle_starts[ch["cycle"]]
        cur = Trims(hist).at(key, t)
        lo, hi = (-24, 24) if key.startswith("P:") else (-20, 20)
        new = max(lo, min(hi, cur + ch["delta"]))
        hist[key] = [x for x in hist[key] if x[0] != t] + [(t, new)]
    trims = Trims(hist)

    # post codes, service, classes, vendor roll
    used: set[str] = set()

    def code() -> str:
        while True:
            c = "".join(rng.choice(LETTERS) for _ in range(4))
            if c not in used:
                used.add(c)
                return c

    code_of = {p: code() for p in posts}
    code_rows = [[code_of[p], p, iso(base_from), ""] for p in posts]
    post_class = {p: "T" for p in posts}
    if "exponent" in traps:
        for p in rng.sample(posts, 2):
            post_class[p] = "H"
    meta["interactions"] = []
    service = {p: [base_from - 20 * DAY, None] for p in posts}
    roll = {p: [(vendor_of[p], base_from - 20 * DAY, None)] for p in posts}

    def code_at(p: str, t: int) -> str:
        return code_of[p] if "reuse" not in meta or t < meta["reuse"]["t"] else meta["reuse"]["map"][p]

    if "reuse" in traps:
        a, b = rng.sample(posts, 2)
        tr = cycle_starts[1 + rng.randint(0, ncyc - 3)] + rng.randint(1, 6) * DAY + rng.randint(3600, 80000)
        new_a = code()
        code_rows = [r for r in code_rows if r[1] not in (a, b)]
        code_rows += [[code_of[a], a, iso(base_from), iso(tr)], [new_a, a, iso(tr), ""],
                      [code_of[b], b, iso(base_from), iso(tr)], [code_of[a], b, iso(tr), ""]]
        mp = {p: code_of[p] for p in posts}
        mp[a] = new_a
        mp[b] = code_of[a]
        meta["reuse"] = {"t": tr, "map": mp, "a": a, "b": b}
        if "exponent" in traps and post_class[b] != "H":
            post_class[b] = "H"
            meta["interactions"].append("reuse x exponent")
    if "interval" in traps:
        x = rng.choice(posts)
        tclose = cycle_starts[ncyc // 2] + rng.randint(1, 5) * DAY + rng.randint(3600, 70000)
        service[x][1] = tclose
        meta["interval"] = {"post": x, "t": tclose}
    if "vendor_move" in traps:
        m = meta["reuse"]["b"] if "reuse" in meta else rng.choice(posts)
        if "reuse" in meta:
            meta["interactions"].append("reuse x vendor_move")
        old = vendor_of[m]
        new = rng.choice([v for v in vendors if v != old])
        tm = cycle_starts[1 + rng.randint(0, ncyc - 3)] + rng.randint(1, 6) * DAY + rng.randint(3600, 80000)
        roll[m] = [(old, base_from - 20 * DAY, tm), (new, tm, None)]
        meta["vendor_move"] = {"post": m, "t": tm, "old": old, "new": new}

    def vendor_at(p: str, t: int) -> str:
        for v, f, to in roll[p]:
            if f <= t and (to is None or t < to):
                return v
        raise RuntimeError("no vendor")

    def in_service(p: str, t: int) -> bool:
        f, to = service[p]
        return f <= t and (to is None or t < to)

    # stations
    nst = prof["stations"]
    stations = []
    terms_pool = [0] * 8 + [1] * 3 + [2] * 3 + [3] * 3
    for i in range(nst):
        sid = f"S{i + 101:03d}"
        seg = rng.choice(["commercial"] * 10 + ["public"] * 7 + ["community"] * 3)
        lic = rng.choice(["A", "B", "B", "C", "C", "D"])
        while True:
            area = rng.randint(100, 499)
            if area not in (100, 200, 300, 400, 480):
                break
        terms = terms_pool[i] if i < 4 else rng.choice(terms_pool)
        if i < 4:
            terms = i
        stations.append({"station": sid, "segment": seg, "lic": lic, "area": area, "terms": terms})
    if "bound" in traps:
        st = stations[4 + rng.randint(0, 5)]
        st["area"] = rng.choice([200, 300, 400])
        meta["bound"] = st["station"]

    # works
    work_rows = []
    wcount = [0]

    def new_work() -> tuple[str, str]:
        wcount[0] += 1
        n = wcount[0]
        return f"WC{(n * 7919) % 90000 + 10000:05d}", f"T-{n:05d}"

    station_works: dict[str, list[tuple[str, str]]] = {}
    for st in stations:
        lst = [new_work() for _ in range(rng.randint(5, 8))]
        station_works[st["station"]] = lst
        for c, w in lst:
            work_rows.append([c, w, iso(base_from), ""])

    def uniq_work() -> str:
        c, w = new_work()
        work_rows.append([c, w, iso(base_from), ""])
        return c

    # plays and logs
    plays: list[dict] = []
    for st in stations:
        lo, hi = prof["plays"]
        m = rng.randint(lo, hi)
        times: list[int] = []
        ndays = (end - start) // DAY
        while len(times) < m:
            d = start + rng.randint(0, ndays - 1) * DAY
            t = d + rng.randint(0, 20) * 3600 + rng.randint(0, 59) * 60
            for _ in range(rng.randint(2, 4)):
                if start + 600 <= t < end - 600 and all(abs(t - u) >= 900 for u in times) and len(times) < m:
                    times.append(t)
                t += rng.randint(35, 160) * 60
        wl = station_works[st["station"]]
        heavy = wl[:3] * 3 + wl
        for t in sorted(times):
            r = rng.randint(0, 99)
            if r < 14:
                x = rng.randint(150, 520)
            elif r < 28:
                x = rng.randint(560, 1050)
            else:
                x = rng.randint(1500, 2700)
            plays.append({"station": st["station"], "t": t, "work": rng.choice(heavy)[0], "x": x, "tag": None})

    def add_play(station: str, t: int, work: str, x: int, tag: str, k: int | None = None,
                 noise: list[int] | None = None, force_posts: list[str] | None = None) -> dict:
        p = {"station": station, "t": t, "work": work, "x": x, "tag": tag, "k": k, "noise": noise,
             "force_posts": force_posts}
        plays.append(p)
        return p

    def station_where(pred) -> dict:
        cands = [s for s in stations if pred(s)]
        return rng.choice(cands)

    def region_of_area(a: int):
        for name, lo, hi in BOUNDS:
            if lo <= a < hi:
                return name
        return None

    def req(s):
        return region_of_area(s["area"]) is not None and s["segment"] in SEGMENTS

    def free_time(station: str, around: int, span: int = 3 * DAY) -> int:
        taken = [p["t"] for p in plays if p["station"] == station]
        for _ in range(500):
            t = around + rng.randint(-span, span)
            t -= t % 60
            if start + 600 <= t < end - 600 and all(abs(t - u) >= 7 * 3600 for u in taken):
                return t
        raise RuntimeError("no free time")

    rng = Rng(seed ^ 0x5DEECE66D)  # plants use their own stream
    # An inert plant draws exactly the same random values as the live one, so nothing else in the
    # extract moves, but it is offset by one tenth so the rule it was built for decides nothing.
    inert = set(prof.get("inert", ()))
    # planted structures
    if "tie" in traps:
        for _ in range(prof.get("tie_pairs", 1)):
            st = station_where(lambda s: s["terms"] == 0 and req(s))
            w = uniq_work()
            t0 = free_time(st["station"], start + rng.randint(1, ncyc * 7 - 2) * DAY)
            x = rng.randint(1700, 2400)
            add_play(st["station"], t0, w, x, "tie", k=4, noise=[0, 0, 0, 0])
            # inert: the later play is one tenth longer, so every screening order leads it
            add_play(st["station"], t0 + rng.randint(40, 200) * 60, w, x + (1 if "tie" in inert else 0), "tie",
                     k=4, noise=[0, 0, 0, 0])
    if "operand" in traps:
        nudge = 1 if "operand" in inert else 0
        st = station_where(lambda s: s["terms"] == 0 and req(s))
        w = uniq_work()
        t0 = free_time(st["station"], start + rng.randint(1, ncyc * 7 - 2) * DAY)
        add_play(st["station"], t0, w, rng.randint(1800, 2300), "operand", k=4, noise=[0, 0, 0, 0])
        # unrounded mean 899.75 tenths, credited 900: the rounded operand would absorb it
        # (inert: 900.75, credited 901, which both operands absorb)
        add_play(st["station"], t0 + 3600, w, 900 + nudge, "operand", k=4, noise=[0, 0, 0, -1])
        st2 = station_where(lambda s: s["terms"] in (0, 1) and req(s))
        # unrounded mean 599.67 tenths, credited 600: a feature only on the credited operand
        # (inert: 600.67, credited 601, a feature on both operands)
        add_play(st2["station"], free_time(st2["station"], start + rng.randint(1, ncyc * 7 - 2) * DAY),
                 uniq_work(), 600 + nudge, "operand", k=3, noise=[0, 0, -1])
    if "alias" in traps:
        st = station_where(lambda s: s["terms"] == 0 and req(s))
        ta = start + rng.randint(2, ncyc * 7 - 4) * DAY + rng.randint(0, 40000)
        cy, wy = new_work()
        cx, wx = new_work()
        work_rows.append([cy, wy, iso(base_from), ""])
        work_rows.append([cx, wx, iso(base_from), iso(ta)])
        work_rows.append([cx, wy, iso(ta), ""])
        t1 = free_time(st["station"], ta + DAY, DAY)
        add_play(st["station"], t1, cy, rng.randint(2100, 2500), "alias", k=4, noise=[1, -1, 2, -2])
        add_play(st["station"], t1 + 5400, cx, rng.randint(1500, 1900), "alias", k=4, noise=[0, 1, -1, 0])
        meta["alias"] = {"code": cx, "t": ta}
    if "dst" in traps:
        st = station_where(lambda s: s["terms"] == 0 and req(s))
        add_play(st["station"], summer_end, uniq_work(), rng.randint(1800, 2400), "dst", k=4, noise=[0, 2, -2, 0])
    if "interval" in traps:
        x = meta["interval"]["post"]
        st = station_where(lambda s: s["terms"] == 0 and req(s))
        others = [p for p in posts if p != x and post_class[p] == "T"]
        fp = [x] + rng.sample(others, 3)
        add_play(st["station"], meta["interval"]["t"], uniq_work(), rng.randint(1800, 2400), "interval",
                 k=4, noise=[70, 0, -1, 1], force_posts=fp)

    busy = prof.get("busy")
    if busy:
        brng = Rng(seed ^ 0xB0B0B0)
        cands = [s for s in stations if s["terms"] == 0 and s["segment"] in SEGMENTS
                 and region_of_area(s["area"]) == busy["region"] and s["station"] != meta.get("bound")]
        d0 = day_epoch(busy["date"])
        added = 0
        hour = 9
        while added < busy["count"]:
            st = cands[added % len(cands)]
            taken = [p["t"] for p in plays if p["station"] == st["station"]]
            tl = d0 + hour * 3600 + brng.randint(0, 50) * 60
            if added % len(cands) == len(cands) - 1:
                hour += 1
            t = tl - 7200
            if not (summer_start <= t < summer_end):
                t = tl - 3600
            if all(abs(t - u) >= 900 for u in taken):
                add_play(st["station"], t, uniq_work(), brng.randint(1700, 2300), "busy", k=3, noise=[1, 0, -1])
                added += 1
            elif hour > 20:
                raise RuntimeError("no room for busy plays")
            else:
                hour += 1

    if "tie_logs" in traps:
        # Equal credited airtime, the earlier play with more qualifying logs: "more qualifying logs
        # first" leads the earlier play and settles the later one, while skipping that step leads both.
        # Drawn last, from its own stream, and kept out of the bulletin, so no other value moves.
        rng = Rng(seed ^ 0x7E1061)
        st = station_where(lambda s: s["terms"] == 0 and req(s))
        w = uniq_work()
        t0 = free_time(st["station"], start + rng.randint(1, ncyc * 7 - 2) * DAY)
        x = rng.randint(1700, 2400)
        add_play(st["station"], t0, w, x, "tie_logs", k=4, noise=[0, 0, 0, 0])
        add_play(st["station"], t0 + rng.randint(40, 200) * 60, w, x, "tie_logs", k=3, noise=[0, 0, 0])

    plays.sort(key=lambda p: (p["t"], p["station"]))
    nrng = Rng(seed ^ 0x77777)
    play_no = 1000 + nrng.randint(0, 3000)
    for p in plays:
        play_no += 1 + nrng.randint(0, 2)
        p["play"] = play_no

    # monitoring panels: each station is followed by a fixed set of posts, each off-air or by relay
    prng = Rng(seed ^ 0x3C3C3C)
    npanels = prof.get("panels", 18)
    while True:
        panels = [[(q, prng.chance(420)) for q in sorted(prng.sample(posts, prng.choice([4, 5, 5, 6])))]
                  for _ in range(npanels)]
        cover = {q: [0, 0] for q in posts}
        vrel = {v: 0 for v in vendors}
        for pan in panels:
            for q, r in pan:
                cover[q][r] += 1
                if r:
                    vrel[vendor_of[q]] += 1
        if min(min(c) for c in cover.values()) >= 1 and min(vrel.values()) >= 3:
            break
    panel = {st["station"]: panels[i % npanels] for i, st in enumerate(stations)}
    log_rows: list[dict] = []
    for p in plays:
        t = p["t"]
        rng = Rng(seed * 1000003 + t * 31 + int(p["station"][1:]))
        pan = [(q, r) for q, r in panel[p["station"]] if in_service(q, t)]
        if p.get("force_posts"):
            relay_of = dict(panel[p["station"]])
            chosen = [(q, relay_of.get(q, False)) for q in p["force_posts"]]
        else:
            chosen = [(q, r) for q, r in pan if not rng.chance(prof.get("miss", 40))]
            if len(chosen) < 3:
                chosen = pan[:3] if len(pan) >= 3 else pan
            if p.get("k"):
                chosen = (pan + [(q, False) for q in posts if q not in dict(pan) and in_service(q, t)])[: p["k"]]
        noise = p.get("noise") or [rng.randint(-6, 6) for _ in chosen]
        p["logs"] = []
        for (q, relay), nz in zip(chosen, noise):
            val = p["x"] + nz
            base = val - trims.at("P:" + q, t) - (trims.at("V:" + vendor_at(q, t), t) if relay else 0)
            raw = 2 * base if relay else base
            if post_class[q] == "H":
                raw = raw * 10 + rng.randint(-5, 4)
            log = {"play": p["play"], "post": q, "code": code_at(q, t), "source": "R" if relay else "A",
                   "logged": raw, "flag": "", "value": val, "t": t}
            p["logs"].append(log)
            log_rows.append(log)
        p["sum"] = sum(lg["value"] for lg in p["logs"])
        p["n"] = len(p["logs"])
        p["credited"] = half_up_div(p["sum"], p["n"])

    # interval trap: the closing-instant play keeps the closed post's log in the file
    order_logs = sorted(log_rows, key=lambda lg: (lg["t"], lg["play"], lg["post"]))
    for i, lg in enumerate(order_logs):
        lg["log"] = i + 1
    next_log = len(order_logs) + 1
    revisions: list[list] = []
    rng = Rng(seed ^ 0x13579BDF)
    touched: set[int] = set()
    for p in plays:
        if p["tag"]:
            touched.add(p["play"])
    if "interval" in traps:
        pass
    plain = [p for p in plays if not p["tag"] and p["n"] >= 3 and p["credited"] >= 600]
    if "revisions" in traps:
        picks = rng.sample(plain, 6)
        for j, p in enumerate(picks):
            touched.add(p["play"])
            lg = p["logs"][0]
            if j in (0, 1):  # amend: a fresh logged figure
                bump = rng.choice([-1, 1]) * rng.randint(90, 160)
                newraw = lg["logged"] + (2 * bump if lg["source"] == "R" else bump) * (10 if post_class[lg["post"]] == "H" else 1)
                revisions.append([next_log, p["play"], lg["code"], lg["source"], newraw, "", "A", lg["log"]])
                next_log += 1
            elif j == 2:  # withdraw down to fewer logs
                for lg2 in p["logs"][: p["n"] - 1]:
                    revisions.append([next_log, p["play"], "", "", "", "", "W", lg2["log"]])
                    next_log += 1
            elif j == 3:  # amend then revert: back to the original
                revisions.append([next_log, p["play"], lg["code"], lg["source"], lg["logged"] + 333, "", "A", lg["log"]])
                next_log += 1
                revisions.append([next_log, p["play"], "", "", "", "", "R", lg["log"]])
                next_log += 1
            elif j == 4:  # withdraw then revert
                revisions.append([next_log, p["play"], "", "", "", "", "W", lg["log"]])
                next_log += 1
                revisions.append([next_log, p["play"], "", "", "", "", "R", lg["log"]])
                next_log += 1
            else:  # amend that sets a flag
                revisions.append([next_log, p["play"], lg["code"], lg["source"], lg["logged"], "F", "A", lg["log"]])
                next_log += 1
    if "revisions" in traps and "reuse" in meta:
        rb, tr = meta["reuse"]["b"], meta["reuse"]["t"]
        cands = [p for p in plain if p["play"] not in touched and p["t"] >= tr
                 and all(lg["post"] not in (rb, meta["reuse"]["a"]) for lg in p["logs"])]
        p = rng.choice(cands)
        touched.add(p["play"])
        lg = p["logs"][-1]
        val = p["x"] + rng.randint(-40, 40)
        raw = val - trims.at("P:" + rb, p["t"])
        if post_class[rb] == "H":
            raw = raw * 10 + rng.randint(-5, 4)
        revisions.append([next_log, p["play"], code_of[meta["reuse"]["a"]], "A", raw, "", "A", lg["log"]])
        next_log += 1
        meta["interactions"].append("revisions x reuse")
    if "flags" in traps:
        cands = [p for p in plain if p["play"] not in touched]
        flagged = []
        for p in rng.sample(cands, 4):
            touched.add(p["play"])
            lg = p["logs"][rng.randint(0, p["n"] - 1)]
            lg["flag"] = rng.choice(["F", "X"])
            flagged.append((p, lg))
        if "revisions" in traps:
            p, lg = flagged[0]
            revisions.append([next_log, p["play"], lg["code"], lg["source"], lg["logged"], "", "A", lg["log"]])
            next_log += 1
            meta["interactions"].append("revisions x flags")
    if "reuse" in traps:
        for p in plays:
            if any(lg["post"] == meta["reuse"]["b"] and lg["t"] >= meta["reuse"]["t"] for lg in p["logs"]):
                touched.add(p["play"])
    if "vendor_move" in traps:
        pass

    # bulletin: qualifying view of each play under the true rules
    qual_plays = [p for p in plays if p["play"] not in touched and p["n"] >= 3 and not p["tag"]]
    if meta.get("interval"):
        qual_plays = [p for p in qual_plays if all(in_service(lg["post"], p["t"]) for lg in p["logs"])]
    drop = set(prof.get("drop", ()))
    rng = Rng(seed ^ 0x2468ACE)
    bulletin: list[dict] = []
    per_cycle = prof.get("bulletin_per_cycle", 20)
    for ci, cs in enumerate(cycle_starts):
        ce = cycle_starts[ci + 1] if ci + 1 < ncyc else end
        pool = [p for p in qual_plays if cs <= p["t"] < ce]
        for key, bc in prof.get("blind", ()):
            if bc is None or bc == ci:
                pool = [p for p in pool if not any(lg["post"] == key or (lg["source"] == "R" and vendor_at(lg["post"], p["t"]) == key)
                                                   for lg in p["logs"])]
        rng.shuffle(pool)
        if prof.get("sparse"):
            need = {k: (2 if len(hist[k]) > 1 else 1) for k in hist}
        else:
            need = {k: (5 if len(hist[k]) > 1 else 2) for k in hist}
        chosen: list[dict] = []
        for p in pool:
            keys = set()
            for lg in p["logs"]:
                keys.add("P:" + lg["post"])
                if lg["source"] == "R":
                    keys.add("V:" + vendor_at(lg["post"], p["t"]))
            if any(need[k] > 0 for k in keys):
                chosen.append(p)
                for k in keys:
                    need[k] -= 1
        for p in pool:
            if len(chosen) >= per_cycle or prof.get("sparse"):
                break
            if p not in chosen:
                chosen.append(p)
        bulletin.extend(chosen[: max(per_cycle, len(chosen))])
    bulletin = [p for p in bulletin if f'{p["station"]}@{p["t"]}' not in drop]
    bulletin.sort(key=lambda p: p["play"])
    meta["bulletin"] = [p["play"] for p in bulletin]
    listed = {p["play"]: p["credited"] for p in bulletin}
    if prof.get("impossible"):
        extra = [p for p in qual_plays if p["play"] not in listed][0]
        listed[extra["play"]] = extra["credited"] + 1200

    # register of adopted trims: plausible values none of which is in force
    rng = Rng(seed ^ 0xFEDCBA)
    register_rows = []
    for key in sorted(hist):
        vals = {v for _, v in hist[key]}
        lo, hi = (-24, 24) if key.startswith("P:") else (-20, 20)
        while True:
            cand = max(lo, min(hi, hist[key][0][1] + rng.choice([-1, 1]) * rng.randint(2, 7)))
            if cand not in vals:
                break
        register_rows.append(["post" if key.startswith("P:") else "vendor", key[2:], cand,
                              time.strftime("%Y-%m-%d", time.gmtime(start - rng.randint(20, 90) * DAY))])

    # files
    files: dict[str, str] = {}
    files["plays.csv"] = csv_text(["play", "station", "work_code", "instant"],
                                  [[p["play"], p["station"], p["work"], iso(p["t"])] for p in sorted(plays, key=lambda p: p["play"])])
    lrows = [[lg["log"], lg["play"], lg["code"], lg["source"], lg["logged"], lg["flag"], "O", ""] for lg in order_logs]
    files["logs.csv"] = csv_text(["log", "play", "post_code", "source", "logged", "flag", "kind", "revises"], lrows + revisions)
    if prof.get("malformed"):
        lines = files["logs.csv"].splitlines()
        lines[7] = ",".join(lines[7].split(",")[:5])
        files["logs.csv"] = "\n".join(lines) + "\n"
    files["post_codes.csv"] = csv_text(["code", "post", "valid_from", "valid_to"], sorted(code_rows, key=lambda r: (r[0], r[2])))
    files["posts.csv"] = csv_text(["post", "post_class", "in_service_from", "in_service_to"],
                                  [[p, post_class[p], iso(service[p][0]), iso(service[p][1]) if service[p][1] else ""] for p in posts])
    files["post_classes.csv"] = csv_text(["post_class", "unit_exponent", "description"],
                                         [["H", 2, "logs in hundredths of a second"], ["T", 1, "logs in tenths of a second"]])
    vr = []
    for p in posts:
        for v, f, to in roll[p]:
            vr.append([p, v, iso(f), iso(to) if to else ""])
    files["vendor_roll.csv"] = csv_text(["post", "vendor", "member_from", "member_to"], vr)
    files["stations.csv"] = csv_text(["station", "segment", "licence_class", "area", "terms"],
                                     [[s["station"], s["segment"], s["lic"], s["area"], s["terms"]] for s in stations])
    files["licence_classes.csv"] = csv_text(
        ["licence_class", "feature_rate", "rotation_rate", "background_rate", "weekly_allowance_tenths", "pool_cap_tenths"],
        [[k, *v] for k, v in sorted(LICENCE.items())])
    files["works.csv"] = csv_text(["work_code", "work", "valid_from", "valid_to"], sorted(work_rows, key=lambda r: (r[0], r[2])))
    files["region_bounds.csv"] = csv_text(["region", "area_from", "area_to"], [list(b) for b in BOUNDS])
    files["audit_bulletin.csv"] = csv_text(["play", "audited_tenths"], [[k, v] for k, v in sorted(listed.items())])
    files["trim_register.csv"] = csv_text(["kind", "id", "trim_tenths", "adopted_on"], register_rows)
    params = {
        "report_id": prof.get("report_id", f"TRC-{seed}"),
        "period_start": iso(start), "period_end": iso(end),
        "cycle_starts": [iso(c) for c in cycle_starts],
        "civil_time": {"standard_offset_min": 60, "summer_offset_min": 120,
                       "summer_start": iso(summer_start), "summer_end": iso(summer_end)},
        "min_qualifying_logs": 2,
        "feature_floor_tenths": 600,
        "rotation_floor_tenths": 900,
        "rotation_window_s": prof.get("window", 21600),
        "region_alert_minor": 250000,
    }
    files["parameters.json"] = json.dumps(params, indent=2, sort_keys=True) + "\n"
    meta["plays"] = plays
    return files, trims, meta


# --------------------------------------------------------------------------- reference derivation
def _rows(text: str) -> list[dict[str, str]]:
    lines = text.splitlines()
    head = lines[0].split(",")
    return [dict(zip(head, ln.split(","))) for ln in lines[1:] if ln]


def _opt_t(s: str):
    return parse_iso(s) if s else None


def _within(t: int, f, to) -> bool:
    return (f is None or f <= t) and (to is None or t < to)


def derive(files: dict[str, str], trims: Trims, flags: frozenset = frozenset(), file_count: int | None = None) -> dict:
    P = json.loads(files["parameters.json"])
    cyc = [parse_iso(c) for c in P["cycle_starts"]]
    civ = P["civil_time"]
    s_start, s_end = parse_iso(civ["summer_start"]), parse_iso(civ["summer_end"])

    codes: dict[str, list] = {}
    for r in _rows(files["post_codes.csv"]):
        codes.setdefault(r["code"], []).append((r["post"], _opt_t(r["valid_from"]), _opt_t(r["valid_to"])))
    if "codes_static" in flags:
        codes = {c: [(sorted(v, key=lambda x: x[1] or 0)[0][0], None, None)] for c, v in codes.items()}
    exps = {r["post_class"]: int(r["unit_exponent"]) for r in _rows(files["post_classes.csv"])}
    posts = {r["post"]: r for r in _rows(files["posts.csv"])}
    roll: dict[str, list] = {}
    for r in _rows(files["vendor_roll.csv"]):
        roll.setdefault(r["post"], []).append((r["vendor"], _opt_t(r["member_from"]), _opt_t(r["member_to"])))
    if "vendor_static" in flags:
        roll = {p: [(sorted(v, key=lambda x: x[1] or 0)[0][0], None, None)] for p, v in roll.items()}
    stations = {r["station"]: r for r in _rows(files["stations.csv"])}
    lic = {r["licence_class"]: {k: int(v) for k, v in r.items() if k != "licence_class"} for r in _rows(files["licence_classes.csv"])}
    works: dict[str, list] = {}
    for r in _rows(files["works.csv"]):
        works.setdefault(r["work_code"], []).append((r["work"], _opt_t(r["valid_from"]), _opt_t(r["valid_to"])))
    bounds = [(r["region"], int(r["area_from"]), int(r["area_to"])) for r in _rows(files["region_bounds.csv"])]
    bulletin = {int(r["play"]): int(r["audited_tenths"]) for r in _rows(files["audit_bulletin.csv"])}
    plays = {int(r["play"]): {"play": int(r["play"]), "station": r["station"], "code": r["work_code"],
                              "t": parse_iso(r["instant"])} for r in _rows(files["plays.csv"])}

    # logs: originals then revisions in ascending log number
    rows = _rows(files["logs.csv"])
    rows.sort(key=lambda r: int(r["log"]))
    orig: dict[int, dict] = {}
    state: dict[int, dict] = {}
    rev = {"amend": 0, "revert": 0, "withdraw": 0}
    for r in rows:
        n = int(r["log"])
        kind = r["kind"]
        if kind == "O":
            orig[n] = r
            state[n] = r
        elif "no_revisions" in flags:
            continue
        else:
            tgt = int(r["revises"])
            if kind == "A":
                state[tgt] = r
                rev["amend"] += 1
            elif kind == "W":
                state.pop(tgt, None)
                rev["withdraw"] += 1
            elif kind == "R":
                state[tgt] = orig[tgt]
                rev["revert"] += 1

    def resolve(code: str, t: int):
        for post, f, to in codes.get(code, []):
            if _within(t, f, to):
                return post
        return None

    def vendor(post: str, t: int):
        for v, f, to in roll.get(post, []):
            if _within(t, f, to):
                return v
        return None

    dq = {"flagged": 0, "unresolved": 0, "oos": 0, "qual": 0}
    issues: list[str] = []
    per_play: dict[int, list[int]] = {k: [] for k in plays}
    for n in sorted(state):
        r = state[n]
        p = plays[int(r["play"])]
        t = p["t"]
        if r["flag"] and "flags_ignored" not in flags:
            dq["flagged"] += 1
            continue
        post = resolve(r["post_code"], t)
        if post is None:
            dq["unresolved"] += 1
            issues.append(f"log {n}: code {r['post_code']} unresolved at play instant")
            continue
        pr = posts[post]
        f, to = _opt_t(pr["in_service_from"]), _opt_t(pr["in_service_to"])
        if "interval_ignored" in flags:
            ok = True
        elif "interval_closed" in flags:
            ok = (f is None or f <= t) and (to is None or t <= to)
        else:
            ok = _within(t, f, to)
        if not ok:
            dq["oos"] += 1
            continue
        raw = int(r["logged"])
        e = exps[pr["post_class"]] if "exponent_ignored" not in flags else 1
        tenths = raw if e == 1 else half_up_div(raw, 10 ** (e - 1))
        if r["source"] == "R" and "no_halving" not in flags:
            tenths = half_up_div(tenths, 2)
        if "zero_trims" in flags:
            val = tenths
        else:
            val = tenths + trims.at("P:" + post, t)
            if r["source"] == "R":
                val += trims.at("V:" + vendor(post, t), t)
        dq["qual"] += 1
        per_play[p["play"]].append(val)

    minq = P["min_qualifying_logs"]
    for k, p in plays.items():
        vals = per_play[k]
        p["n"] = len(vals)
        p["sum"] = sum(vals)
        if len(vals) >= minq:
            p["credited"] = bulletin[k] if k in bulletin and "ignore_bulletin" not in flags else half_up_div(p["sum"], len(vals))
        else:
            p["credited"] = None
            issues.append(f"play {k}: {len(vals)} qualifying logs")
        work = None
        for w, f, to in works.get(p["code"], []):
            if "alias_ignored" in flags:
                work = w
                break
            if _within(p["t"], f, to):
                work = w
        p["work"] = work

    floor_s = P["feature_floor_tenths"]
    rfloor = P["rotation_floor_tenths"]
    window = P["rotation_window_s"]

    def is_feature(p):
        if "operand_swap" in flags:
            return p["sum"] >= floor_s * p["n"]
        return p["credited"] >= floor_s

    def can_absorb(q):
        if "operand_swap" in flags:
            return q["credited"] >= rfloor
        return q["sum"] >= rfloor * q["n"]

    def screen(cands: list[dict], w: int) -> dict[int, str]:
        if "tie_textbook" in flags:
            key = lambda p: (-p["credited"], p["t"], p["play"])
        else:
            key = lambda p: (-p["credited"], -p["n"], -p["t"], -p["play"])
        role: dict[int, str] = {}
        for p in sorted(cands, key=key):
            if p["play"] in role:
                continue
            role[p["play"]] = "lead"
            for q in cands:
                if q["play"] not in role and q["work"] == p["work"] and p["t"] <= q["t"] < p["t"] + w and can_absorb(q):
                    role[q["play"]] = "rotation"
        return role

    def run_pool(items: list[dict], lc: dict, draws) -> dict[int, int]:
        cov: dict[int, int] = {}
        bal = 0
        ci = 0
        for p in sorted(items, key=lambda p: (p["t"], p["play"])):
            while ci < len(cyc) and cyc[ci] <= p["t"]:
                bal = min(bal + lc["weekly_allowance_tenths"], lc["pool_cap_tenths"])
                ci += 1
            if draws(p):
                c = min(bal, p["credited"])
                bal -= c
                cov[p["play"]] = c
        return cov

    by_station: dict[str, list[dict]] = {}
    for p in plays.values():
        if p["credited"] is not None:
            by_station.setdefault(p["station"], []).append(p)

    settled: dict[int, dict] = {}
    st_royalty: dict[str, int] = {}
    for sid in sorted(stations):
        st = stations[sid]
        lc = lic[st["licence_class"]]
        terms = int(st["terms"])
        items = by_station.get(sid, [])
        feats = [p for p in items if is_feature(p)]
        role: dict[int, str] = {}
        if terms == 3 and "bits_independent" not in flags:
            cov = run_pool(feats, lc, lambda p: True)
            rest = [p for p in feats if p["credited"] - cov.get(p["play"], 0) > 0]
            role = {p["play"]: "lead" for p in feats}
            role.update(screen(rest, window))
        else:
            b1 = terms & 1
            b2 = terms & 2
            role = screen(feats, window * 2 if b1 else window)
            if b2:
                cov = run_pool(feats, lc, lambda p: True)
            else:
                cov = run_pool(feats, lc, lambda p: role[p["play"]] == "lead")
        nums: list[int] = []
        for p in items:
            kind = role.get(p["play"], "background")
            c = cov.get(p["play"], 0)
            unc = p["credited"] - c
            if kind == "lead":
                num = unc * lc["feature_rate"]
            elif kind == "rotation":
                num = unc * lc["rotation_rate"]
            else:
                num = p["credited"] * lc["background_rate"]
            nums.append(num)
            settled[p["play"]] = {"kind": kind, "covered": c}
        per_play_round = st["segment"] == "public"
        if "errata_ignored" in flags:
            per_play_round = True
        if "e2_ignored" in flags:
            per_play_round = False
        if per_play_round:
            st_royalty[sid] = sum(half_up_div(n, 600) for n in nums)
        else:
            st_royalty[sid] = half_up_div(sum(nums), 600)

    def region_of(sid: str):
        a = int(stations[sid]["area"])
        for name, lo, hi in bounds:
            if ("bound_upper" in flags and lo < a <= hi) or ("bound_upper" not in flags and lo <= a < hi):
                return name
        return None

    def civil_date(t: int) -> str:
        if "dst_closed" in flags:
            summer = s_start <= t <= s_end
        else:
            summer = s_start <= t < s_end
        off = civ["summer_offset_min"] if summer else civ["standard_offset_min"]
        return time.strftime("%Y-%m-%d", time.gmtime(t + 60 * off))

    def bucket(sids: list[str]) -> dict:
        sset = set(sids)
        ps = [p for p in plays.values() if p["station"] in sset]
        cr = [p for p in ps if p["credited"] is not None]
        kinds = {"background": 0, "lead": 0, "rotation": 0}
        for p in cr:
            kinds[settled[p["play"]]["kind"]] += 1
        return {"stations": len(sset), "plays": len(ps), "credited_plays": len(cr),
                "credited_tenths": sum(p["credited"] for p in cr),
                "royalty_minor": sum(st_royalty[s] for s in sset), "kinds": kinds,
                "pool_covered_tenths": sum(settled[p["play"]]["covered"] for p in cr), "_cr": cr}

    out: dict[str, object] = {}
    region_sids: dict[str, list[str]] = {name: [] for name, _, _ in bounds}
    unassigned: list[str] = []
    for sid in stations:
        r = region_of(sid)
        (region_sids[r] if r else unassigned).append(sid)
    for name in REGIONS:
        b = bucket(region_sids.get(name, []))
        cr = b.pop("_cr")
        days: dict[str, int] = {}
        for p in cr:
            if settled[p["play"]]["kind"] == "lead":
                d = civil_date(p["t"])
                days[d] = days.get(d, 0) + 1
        busiest = None
        if days:
            top = max(days.values())
            cands = sorted(d for d, v in days.items() if v == top)
            busiest = {"date": cands[-1] if "busiest_latest" in flags else cands[0], "lead_plays": top}
        b.update({"name": name, "lead_plays_by_day": dict(sorted(days.items())), "busiest_day": busiest,
                  "alert": b["royalty_minor"] >= P["region_alert_minor"]})
        out[f"region_{name}.json"] = b
    for seg in SEGMENTS:
        b = bucket([s for s in stations if stations[s]["segment"] == seg])
        b.pop("_cr")
        b.update({"name": seg, "rounding": "play" if seg == "public" else "station"})
        out[f"segment_{seg}.json"] = b

    allcr = [p for p in plays.values() if p["credited"] is not None]
    kinds = {"background": 0, "lead": 0, "rotation": 0}
    for p in allcr:
        kinds[settled[p["play"]]["kind"]] += 1
    longest = None
    for p in sorted(allcr, key=lambda p: (-p["credited"], p["play"])):
        longest = {"play": p["play"], "credited_tenths": p["credited"]}
        break
    by_region = {name: sum(st_royalty[s] for s in region_sids.get(name, [])) for name, _, _ in bounds}
    by_region["unassigned"] = sum(st_royalty[s] for s in unassigned)
    out["summary.json"] = {
        "report_id": P["report_id"], "plays": len(plays), "credited_plays": len(allcr),
        "credited_tenths": sum(p["credited"] for p in allcr), "royalty_minor": sum(st_royalty.values()),
        "royalty_by_region": by_region, "kinds": kinds,
        "pool_covered_tenths": sum(settled[p["play"]]["covered"] for p in allcr),
        "longest_play": longest, "audited_plays": len(bulletin),
    }
    terms_count = {str(k): 0 for k in range(4)}
    for s in stations.values():
        terms_count[s["terms"]] += 1
    out["policy_audit.json"] = {
        "report_id": P["report_id"], "cycles": len(cyc),
        "rounding": {"commercial": "station", "community": "station", "public": "play"},
        "terms_stations": terms_count,
        "licence_classes": {k: dict(sorted(v.items())) for k, v in sorted(lic.items())},
        "feature_floor_tenths": floor_s, "rotation_floor_tenths": rfloor, "rotation_window_s": window,
        "min_qualifying_logs": minq, "region_alert_minor": P["region_alert_minor"],
        "station_royalty_minor": dict(sorted(st_royalty.items())),
    }
    out["data_quality.json"] = {
        "input_file_count": file_count if file_count is not None else len(files),
        "log_rows": len(rows), "revision_rows": rev, "logs_in_force": len(state),
        "flagged_logs": dq["flagged"], "unresolved_code_logs": dq["unresolved"], "out_of_service_logs": dq["oos"],
        "qualifying_logs": dq["qual"], "short_plays": sum(1 for p in plays.values() if p["credited"] is None),
        "issues": sorted(issues),
    }
    return out


# =============================================================================== fixed data
_SHIPPED_DATA: dict[str, str] = {'audit_bulletin.csv': 'eNotlUuqZjcMhOdnLWdgWQ9LqwkN3dCB0DTkZpDd5yv/mRW29SqV5N9/ffv3/fbP9z+/fnz/4+vHr6+ffz8++7x7T4E8323eoDqvnbVAPTp7YiXPooR0mWZP+Kp3p68nwtZr3dxGxnsyAYfLyvNE7sa0B+Qbg+A2c16bezY4rgWqBbKFRe142wLghM/SURAhN2dn42RvE+I2jtAYpslt2yYTEunNkSvCJAZhG3T89dOApoaO8+RyUyIBqvXuRTVpjWmNP7lFTiyQQ07ATcZOPQOlBREMkPjoPULxWvUW6rcgLrPk7NST1ckzwmcNie+DwXFYWkX4htadQ/gJqo9+aoVqMSHVB2lPGX63zzy1b5ZHQCQtLumNiilQ+dvkTQNMlG+QglbirfJ2az3VVEW+QqHM4bz6jArE8Yjpg5MR+fJ7lvMsawklPdJRiDdLIbG1+zkmZSx4OLYd00khnQF2NeqiH4eWv0H0A+W82hwlbTuVArBbOoEFtwNoaQbCT21C8hJEeRRAGqdV+8GSrD7qPSiSQtEg+rC3c55eAX8rDNRUB5EoJiQywFGDcj+9EaoNj/a5VAm1hEKn2pe/w8C0izM61khcAuAujroI8TSQbBMldiqfnAaF9F/EzMJUc9IFaXMwrSNd67KdtEOpYaGp43bS35CPGWKdsmeW2uMIdpZa5unPmARrLoSBQc8zuyAezYBOqFXc7nEJO55xCLdzhELzjyonLF/mEqDhDGadjbDepi9zPvrnkuzIvAFytilmBhcUfVEjQLxq5qyZ70EFYmkLUTPqsLWWfXaOoBS4SvAKn8oMXX3oscWzt0cv90iOWy+d8WWSUlANktJtKX+rGEGCQrkDtV+uyICadQ0bsFtjdIBHi6pMfodgVTocTahv+ZqUsJSsXfFomMwI9KFXsOU2Bfue4osJyE9PgMxKqS76JB0qGXNtpXvo9NHKZe9Kiw0HjNC2GDgw7ZdtKswYSh7c06NxoJBHUbUSr4dW28MUdvJqUSG02uvIwYivw0wYktCGFKEMqMmXoGn5LqWAKuqzf4BUDpMXpTggg81E0VAdbpWgzUrZ2o/xP0yx0YIk6y3/HneilECM6LS+UBNk8ppr3c8HVJL6tYLeN66Rfg6yMWAtKfCGKu/PwgEyAohfD45Wk12vo95D5WO++LZG2nAIp1aV5TRAaen+fgSbz8F8y1eILbQQn7/LPCSpdD0IushUgzTv+m5Ad1b0MKOkaAp01q3GVqdHku9rfkSWzYXwrun7DxRhbtw=',
 'licence_classes.csv': 'eNotjEsOwyAMRPc9yyyAEESW/dwDudRtoyCIEqKoty9uurE0740njZFz5BATrSueTHVbOCxUGUupVMeSj3SnOL2WsuXHkXfmKX0CpVR2koXKub5XzKWkEGn+59MZnTbQxqG30L1SCp1r93SBcY0oD+ub/wkl4go9eHjbehgEGyv4Jt9w0oIMQHvBX2B/OK0=',
 'logs.csv': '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',
 'parameters.json': 'eNp9kdFqhDAQRd/9CsmzwiRWy/raPyhCoaWEsEYbiMk2xi7Lsv/eMaulkVrQlznXO3eu1yRNyVF9Kc29GiSp0ytOcDZ6YVrhWm67bpSeD8ogrCBb8DQM0nFpWpwSBqzMKeSsbBirC6gBXkmsjGwo2/jgNud/nACfQwOzTXBC6S0LQS9HLe/iEdVvd491O1S/vsliRot9xuAf9rjHaA7FPqMQ538P+Tsp/OQk77S1jntp/McYWg11ECyHf05Cq+6iTM+17WfKAjtJp2wbF45rtvFWXVzoX+UQJ3tlDRdauvBfrJuXlQBLGidPFokKC5vnpzxYvTxQfKvFwnrhZ5PNQYfVYuVnZVp75uEciucmt+QbWzuibQ==',
 'plays.csv': 'eNp8vcvKbjuvJtbPtfwFPkmWVjeXkIKC6oQiSaNI2DukNoTcfTykIdnDr/TBakzWfOZ4fZCtg6VH//f/9d/+v3/9j//4b//x3//93/71//77//N//q//27//7//Hv/77v63/92//8T91IvjX/1L7/Nd/+Z+htY7/aqXBf6rlPxX8z6X808c/pfzXB0YLVuqCIYzebxi/MC7P1/qCNeyjXTAAg1WDVRrt+7X6D9iPcntgvGBUS6sfWPvn+U9hIx9b+6f62HDB2nhmytDwgo1iMLIFGaPX+YH1f+o7Ni7Fxja4D7hgrRqs249O6DgumP0ol2ELMlqlcsPYYM9mNXhgNCteMCCDPVOA50fHLPRdkDV+nwLnYxv/9HezuD67MGRBGq1/c8GmwZ6xoUyhwJgXbHSDTVvejn2t9QVDg7EtL8z2MzawdWvPLpRnCvws3A2zH20ibzLTTvBdN9gL0p5dwGdsiGPUG2YL0qat21qb0i5Yta1vIkhFdoHxhjWbQi+2bjh6GResO6zZ1rfBwBds2I/2ZxcGPuvWsX5hz9oaDO1H2xKRG1Ztpt3PQqM1iRtmYtnZpHedeawXrJmEjGqbNcv4gdlVszbymanIG1CDCzYcBibkS1ouCTlhaFvPE2u/YT42NiFvyPMe27CTBS2XkPUp+xr0fBfmP83WDfzI9IaNLpgfQEATJACi+0f9AMIjliBTgIH9gvlMgfNzSn6pMhbbBeS1DTfMFgSb7yn16+Kif6rD/tgs2pcDYr71fIxt+skqZfQbZj86nykMOTJM1wHkPbYpe/qojw5wbRb/021sc+TX4IL512Z+6vkfsHNKJd8sdg3IlB+ZWv6ptiA00uO8YK6MCG0XlloY5Yb5j5Kt24BZfmAmlsTpNfjAbEFE1wOIhEy4x+b3myhxOacI3OcFGzZTUeKyWW3iNba6JYTZfpQQJ90wPYBLeIpNAef4KvEF681gLuRLjJgv2KtlFqzny+tWzYJhPtP1i9VgZPKGCIg3zKZQq21WHaWNC1bRYC3VgA+MDCYGBomQL7Pmgr03+YKR7UJl/N5I1U2pNRzRzk3st/a9VGu3zRql1fScLpiPrXX/0Tp/YM12QZR4cmS66YUFk7Mg53Q8SuIL8z1tnG+9m1KjiBJP9nT8U+1rvduCzN6hXbBmm9WH7UJd9tL9tW4Sorr+gS3hJbhgPoWt63+0zAfG9qPce//OFOxyGEWVuFyDhVu7YH5kRIknWw92Wy4Y2C60Wun7o7iFfEz72gJfU8A9NhBT6jEa5zJdfmAmvaLEZQqA6xK5YTY2GKmiXLBhM1W1m03BlxeeI9NEia8T+IWtgdnWo1iqILr+0YRfWLUfxUeQqjhQS47KBfMFwZGPbU3Txib6tMm6rRNTbpiPjW1sY7ZCF8yvmvmHhJApowX7Q2fRvkMm2p7iUs/32IZ/zZd3neb5A7OxiT5FUUazQU1hcpOTbFbtP2MzQRK1m+wC7QufZuoqPia07YLoU0C5kSq3C1ZtpuJiJ5vFZpMvWDWnuMGyzC6YXzU88svhhGFq5i2Yn3pRu7FhVt1GGs+w3l0YAPNekNe5G7X4OcWBX+/jgfnXhm3WbPy9LR8nqxkMUkFasOo/6puFUL++8wPrBhMr+rmRlhv9vckXzK6aqto5VOLNwyYL5oJEE+n+2vCvgc0U4blQvjCwmYqLHauPB2ZTqJRu1jqktvV1u9g/+nTBuq2baud4Qao5KaOKdhYhX0MreMNsT5vbIXX9mS6Y3b21eVSq9wnzgoFPgW15ly9VvlNofuFXcbFVfSznjVNYTx2Bto2fKkpcFgRn5Y+QP7aKLUjPfZkFe/2FsWy7xD+dT2DNbKQ6evKjAhu29WMkHqXA/GSJ7yzLWyefntF8wnR24T8mSBxHEpgvSOpiT4m/2UxFO4PoempngEhhtvXgQb8nHAI3zJZXXGxxBJYcnREzgflMARNHQGF2TkXX9yrnFE55mxL086/Jgsjd2+jUgPOJSvlVoy52EWuwtXnDbEHUJIh/9IQN085P6IkvmJnHVXW9qN1J5zWoMDAYJydLYH5OZ0msGoG59M5uU+BlSWEKE4NWDyDwuGG2C6Lrdabr+HynAK5Pl8ja1rd1sOCG2UzVE28ilq3OC+abRc3G9qgsvGDdv9bz5YUtveKJJ19DN/Mq/THTbalWsRwkKjVHxxSmnng8U7So1IJ1k96+jLR6wfwOYT9ZHdvsN8x/lBKHfUrEzGaqDnt86qe7PK3UXMinxWpGE8uhioHReoELZrvQNOoevC8IDPxH0WbKA3jesGkw0TJNTKk2vmMjP6ettsQaFJhtVqs9cbEFZmq3VfTNIry23iNmCyYSgrL1NDCDiScehTcVhgYTc0XOKdZKN8ymIC62LAiu3YIL9r6kjCbh9GSmvPdUlbiYBEuS7imYlmn9mUIVZYQ02wUz46f1PySE/app4mLHZ+G5GfxrZGPjQWNesGoSIi72kHeZ5XO1C/a+jo0mLna8vHVr56YudvDsNSXG5V9zVxH6M+ML5l8bqYQsWDMJEYdd1m054m3cMJupOOzJFLaZ18RyiOzeeUbMmvj1yUzbnoJYDvKj7XHbLph5Rk2C87GEPDEu/9HhHuU6/PWC+eUglgPIFJZxyTfM1g0oiXEpzNZNdH0iIdsOaeib1Zc6/e5p3+dUou76NQKuF8x0VhOTYOrdW783+QdGqTV4BNaaRt0lLIz1e7KeUJjDmi9I5dEvmC+ImASyWetj/Stv4MHSJlGCZN22Em8SnE82C7aETEqtmicU5j8qN1IRJ6VTv2C+bhJzSJYX3DNq5M8QsDTc9w7ZobAm7/Xyo0t7fI3tBXMtozH8eOsPGJfUin5gtlnsYgnLKy4XzNzYJsGEdGxmObT0IV5h/jUXy4aFv3s63eVpYmDIS0rvnW6YKcquMYcgeqywarCeS8i0N8rRCyTRY4EN/1HMF2R6uKkXysdG7ir2KkHmR8uQvMp/YbZuXQyMKOgnMNMyvfbUa3sOgsOGLe8yz0cOm/mRYQ+bdIk5JGdhh5u62CFiRS/DsNcLZuGmZWbZTJfv/jWPF8zkrUswIYq6CwwchukuPHEk2wUxV9RJYfhqmbY98d4o9SgfmG2WWDWypxPWVC+Yqd0uVk30XKgw2wUJTcSb1bb73+VFIAqWzids4jPtlP/othy6WjXxglT3ZbqYK8nYqnsffbgDtS7B7wF8Ij82NrFDZN1GHd875In8+I9iejm0rev7fl+4XisUZmMTOyR27prn/CxYTS2HB2ZCDvnJalvtdnB5o+XdHVOgJ1ZjJmiXZ/2C8rV6mgQCM1OqpwYGSUjHpiDvC9GeCmw4LLORBOYnSwyMyDxWmC2IWA4gGrDRNYVmuSsL1mym/Bz7G2ZiKTGHKkbj8irwgvnW67N+oNrojPz06Q7786JNH1jf16BYDvKjFUetF8yXV2IO8rUxqX+nMPaeiuUgC7IM1dIvmAuSxBwiXS8w085dLYd4QXZ0pRMl2pmOfKTRxXKQx0dq40xbojPQ0dVyiNdtwWzdUstBYGYNdjEJhqi2J4b4gaG7sV1MgihkLTAb2xCTQKbApbd+w6bBnrHNIoEOLu2CmT4dxZcXiK6x7Se5UbKsMIGZahvVMxPWsrXvFPbL3ZD3hWRs23IYdSSWKp0xhyHBBFleXO72/TWzakadiWpTmE1BHg5wiHam8+mcxP23dWs13yz2IPMQXZ9ICPvdO+QZQhakEV8zPWGQBMAVZuumJsEQU4q+0vv4FD6FmR6Zx/03mCQJiLnC0L+3Zd0mweg18YwE1hzW0rNQ99PSkAiGvAgAt3mPzby2Ic8QTWI1bdT7a2ZbjlHSzTpiDmO0xNsVmLljQ5R4srz7BWro+wLKA9+Y/YL5OVW1KzNdRvn9NXPYB4x8Cp5UvGCYWNEXjPKZNs8PGRLqRwn1l0J4wSweMkTtytsuNWj3j9rD6BC1K1tfx5zfmfZ9ZDTUH69b3/KmoX6ZwuQJF8x/VJ71dQpUyg/MdkGz6eTiAqZyw+xHVe0GaUskeTU2hZll6QjMZyp+vZgE1EehC2ZW9BCHHfV+e8KcX5gLuWjnZEG2ohzisEcP8SShCftRGklejcJMQkQ7J5sF+yaXhwOZae+l3DAzzAbtPV17hRfMpyAJ9pFBS2fMYfDILy7cl6r69SzGT7uEHPcuiBJHvcnput88DXiA5OYlM50e+QFx2KM0EoFV/xomb+IKY4N5gGguA7JeMIvVgGbOB/6pwEwDQq1JQFJhNjZx2GVBlvl2nQXy6DHI638UUxUYOGzmM2V3x0C0swY6lrtQLpiZBNB6kh8iMN8sVZThFNrWgNBmOoXHje0Go3QXHjf2PfUg+jT52g5ZgyjKKKRDZ5IAdEhn+sBMQjqmN3nbr9gg+lS+RqWOj15oO/URxMUe+qMTDglheda3sYnajYwfPqpvFkwcAYmYPelNH1j1GBeI2pUfpV7P5AqBWZQAxkyEnE/nDsQprnL3Mp1hYRZ3zMRSo+6iT2dr3691NwlAH+ID919gLm/i7SYz7fucitotksxTJ9EF85mqtyv5IfRkGF8wOwuIidpl8dpss/YL++8U9kM8iNpN1m2/sINm08lLcaefr5l2BtWn8Z7uODlMd6B6wYoXzMJ0IG7srHKyxmlb8ukDgvinyRRw/6hoQN0FnmVeMLPfQFSbfq3y+VIsMAvpgGTTVQnpLMcSbphNQQvW4q2fe904C+kozHZB3sRlQUjcpBNGe6aiKJOvbQcK2KewdrR9x8bH1zhRbQKzXUBxY5OxsSsj1DS5oChMYWywmU6h7isaRQNGBR18pOsvs8ifWZewjH7DpsEkL1pspCc574bZ2CokD/ECA/8aJYm7LI+PrzLCluWpCsw2C5tPAbHgDbPAGrbtYnMvX9j2F1A0YFSYoDAbm6i2KEVZYNVhzdZtXancL5ivWx/5ZnUPJqDoLH1rI/4qowdmM9XHbrEtn7zMC2bmCkpYWMKby8xs5YKZG4uj5LD9XIii2pLNGntBRhbo4NNfQFFtUfBKYWQwz8iFVmu9YKZPEbKUA4GZgYHqeMZCDnvdNJ9cgglQLkHaj4+I7onXVvu8YbZuEu+VKWB5qhS+MLsGUR1Pef1vBemG2WaJ45nMFF19IEISWFOYLcgfivJxBGwX9N1ZDNrR5rhgfk532vnvkdlaBmdWsCYwi+ah6FOpfFz367VZ080V1LBwUIKhMJvpdEFafxycwcTxjHxAgfnFpWo3yOjg00lB8iJEXNflvGDDf3SkWuaoEUDxTyV7s4+nzPuC2WZRbjk8yf/2Na0TF12/Zt1vmEnv9k9/JWTHLVFS0cTb7UA8bphJL/+xWV6EOFCDzNlMzcCYxe1enrPTDZsGa/kusF+qU6LHXYJXja8f3ZlXs2AuvezG9iycPOvz+Ro7xT+VdcMJ8/6aieWU6PHUZwi4dBb7ns60AFxhNlMJMkf19Qpjg/1hh7Db5FPd2Ph+26UEU5W4jA3q18I/3nanvhQHRRN8PtpO8XajABGfj7ZTvV25VB/xvWDmy8zml8PyPdr9Nbu4puh6kRBad+L9NQtvTnkClpO1pADvr5lBOzskZfgsj7b+NUzSgBVmU+iU3khPVr9JiCaxh2ehbYtrSvQ4FqTHE7cF0SR2qThYu/X90V1HOTUVLR7bzgqbg/KZ7uT/Kbo+lt62084njPQ4H8n/Uyu7w2vweSl2GOXr5uwQY2qi+O/XapFggn0NPXuTRjksB4VZLsFEiJPYFWZ270Svl5m9li9sV2pMTRT/TaR8YMcuTE/hW1rueDNSmJ961c5yZORsf2HgX4OYROKBdddZc1I+0+5m3qSSw4YHSyf1v2DdLlX1duOZ7kfbmeVxPTDYB1D1qahdxuPiemG2p/oaK7DS6v01e3yc4u0GNVAvzKbAI75qXphNgZOgn8L84mJn/OClZr4Lgr4LVP6YwglrcV60wuycUvF01j76Ec1TmKkPUkIVCeQ2mO2GocE4LnN4YDvXnZRQ5Tfl4IV1g404bqkwu5Go+lPm0pn1hvmCqNr9Ld58YWwwivMtFWbhTVJCld8kdoVZrIZE7aqEENH9NTO2qflMl+NTvjcSublCzZM8ieq1Wbv+lNqMH6oUZsqIlHdF3Aos/f6aaWcSfZpIyK4YJU2p+n18fGDsuSvUZ5y78sJseYePrVea44LZFU3iFItYLu0A/YL51o8R+/UvzARJwsIyhVn6tSC8JWT4C1SDQvfYfEFGUgr6wuwASvRYArmVqdw/6oIELZc3dpOAYMQPBwsmLpvBMHb/X5itG3AqSHUH50koUIIinRdmy6su9m9Jo8LMrydMHvhemO2CqN143ep+IiHxnfUVm+v31B/v9SSxaNn62kptN8ymMEvs1yvMtAyJJx5fXB9Yj8uRFOZCLi52rBeeaJ6d0+nPXksq4R6b2Zakuv43z+GF+dc8m465DbxhNjZ5Ag6yN1+YbRZ5xUFdInrvgplSpJ64RPOEG+iEta0XKKEDUpjflkrPElpcRzWEcqyJIHXAMS6Y+TIkLnYi5G1vlrjYsqd91O8dUrcVrRxrwRvlA+tbQtQk+CUt+cK41Lh2TGE2BaViC7KFFdb9a0mCvcJMQrjM9H57YO+NxLXEMYcXRgZzc6XKQE/YTghUjjWRN152Wb1gdiPxVuK/8jbcEVDytCCCoTC7kbj1ON3rhdkU1Hf+DU0orPuPYhxzUJidLCVPC7JeHxgcY2PLNiEqWG+YbVavMT2LwuwlhSVOHmRNvDATpIx35YWxwZKyQYUNh834EU1h4GPj1HKo24rm/VL8DYC/MBOkkVSzPrD9csdiYAQVBy/MNmuMOP6mMD+nA/Mb6YQl2XQKs6wwVof9N+dHYXbhM/yxIOiuohK7BZVoD2xnm/CRPPYj5M7/Ng5iN8B+ScjONuFddf5l0FKYX1zi/gcUdgpzsZQXgYC05Ib1OC3zhdkuaDl5vPU7yPwytskB7I3usVm4icUOESGvgPCV3s0wo4xtQZjuhdmPSpQgKOpXWLOtFwMjyPRTmB+ZmfAjvTC7Q8RyEMeTsAy+YTYFSh6DHtiutOWMYUZhfhZ2utfvqd8RWpY3cXWKqfZywfwOIcqldxvbLMGEgLFtwZ64pcN6enE9cUv7UTUJwpkeAUnmmTqeTwjRjoyys4r9Vvh4rahVYly2p5zkvynsDVlDKV6a14VJ7QsDh7UkpKOwabAeh4UfWDWdtWAjidUorBnMXwTWN08nRWHDYJQEOgQG/jWOSwlemM1UXgSCBNQXRgb7Ywr+ir1gfuE/z5p8wYYtyC4K+xb6vTCbws4nb+tozw+sm3P3VCXnU/BX7AWDuNjkhdmeSjBBdmHiHD8/aguidohYNesc9gtWbQq9JG5FPUiDF6zmguSWKiibXHTqBQY2057wI70wm6nmv/2SMj2wYRfXgrkyojp/YO+NtOS1JNpZYN2+pqXuv8kVChs2Nn39F47cBuMLgy1vA/KZehUwKJtcpAHrQeWxYJTvKZgjAEVpbeJdcFMKXtK5wEZSmM1ULAdZ3nUD93bBqn9tj437D6zb11KTQGDDNgt7vgse3gRlk0tn6oKUPes/sGnhJiii62VPeyHEC+anXqlj5NT3Ad8r2p+nF+wP6T1h0xaEiOoN8+U9MsB/1AdtIacac5u8MJspJVwTCvOZUo/zyV+YyRthTJfxwPj4UcrPAu+bnDh+Zl2wTTALyiYnY2ujfaewmWPhZZMLd+GpSbEf5RnXCCjMTn0tSfbmA/NXRail51NwywFqydftidWgwWacbfLAnE8Vai2J4ykw/9Hqe9pbbffXhk1BFGV81Tx1H8NgXif+1Ml+F8STiqFqYptE3WEQXzBTu3Xzqf5I7w50QFWH/TcBVWGvbQnKsRZkN70wWxCNusczHa7ElWMtyKZ7YTY21VlBnFxg1X8UY2ZFhb3BK6id/xqbXapVfOeg0E9hw762U9E61FEuGNguDLd7uc3vqa9btVV1Y+Mf9XgIKHmaLghP7hes+9d8bM9hpAs2bBdgJrFohdnXtLjplzVIYS4hu7jp9w7ZirJqADw+gJ5jBspjJj+6LPKvbbmTx0AJyiIHqh4krlBn0uPghZm8aU2xRGgL0j0FX5DpJIfUlwt1w+wOmX7ql4zTz4/6FCiJWwrMLwelCo8P4NzLSyMu6n9htrxajiR3LyLXC1b9a5gq8c1Du2AzcYoVZjMlzpd37gtflFHAK6Uw3yxuMSvaC7PjLG5sFHUXGDgsCwtXKdKxKagb+5scqzBbkCaqTaoyJzwL84XZAVS6M1FtawaXBnQe2gXrca2iwsC/BnE66wNzHlpo4lEGPGYv7J1p29Smy6xqdMHeCAYo3VlyANliNdBqT722Dwzyy8GrlqCJokzE0quWoGkAPDTMqnP1P21x4hLaF2YzFY9S1m2Uip8F2Ty0oHRnAfmGwqrDKK7WV5hd+C/dWShvm/FjwYaNDbCU+2t2IzWJRccS8sRqbBeGF008l//3R+verOEMDFMSzi6YzXT4hd9Lre2G2Z6KnxUwzCis249CTW/yJ3nMNks1YDy27v5pg5nalicMS/K1drCzwsvuFYxNYL6n8qAsemFdOKfv3KSMy3+0xwXgD6xtecPMtmwHUeqCcfIa284Ixsvu9ctcoTDTgG3WJJdAYH6y5kgi2wpjgyWFVzfM7Tfo43Sxm5RK2akXRZl8DSwWDcrHFfS+eWH2owQxoYrCzOJq5A+jCFRzGMUMqArzA8g133rwoF9TJk9JGcU6v1/zPHxou/UGMfIN6w5LEncV5lvPlDzatsevd72gb7vx16a98oDSdiXLOz00obRd0XtWO/36LqHX6LFbYc1gCVX4C2ODYXI5CGxPgZOUg3bkI4GyewV0QC/MvlZb3FpIYeBf63Hx5gNjl96uWWFBAkM7gwnK7hWUWyqs+Y9yEvlpB/cmvOxeQbaJwsBgI+4q9cJsbJoVFkSl2kHRCUq0FTBBvTBbkJ70hlCYHZkujqdYqlga3TDzKLtWAf82pFBYN7E8eEG/SZ4KM7EcJebDV5gvyOhJKprCbKbaGOu3Vd8Dq3vdxD+NJWRnEC0YpdL75Py8WkapsUR6l7rs99dM1ys1VsDupTC7yTv8sfX7teJl0JIFqePa+q0ou9JxSz75KNdM214QbHEJ7QuzH8XMVRSYxaL7Zu2+0jIVZjPFmUtv23eIPLMGfRVfmEmv6HopFp7QOl8wCxApH1dyFpobjUq0pRV8tZd6wfw4a7+PX3b9B7YfXPp08xihXwuyn0iUaEtT4iv0H5gJOZX04qpeJw5dqTxCc+WImHXyAPjaWZo3zHaBMCapfmA7xqVEWyLk7UnkumE2tqxX5guzmWoel5ZxUR8XzDXgLmT+1vLcMGdFo9Jw3jAfm7+OLe+03V8zR6CLro911hFYG+WPkzXcr1eirYBg9oHtV56hhczi/k+4xNK7NC4Yx5UaL+zdUyXaSg4guF4Yop2T5fXMeVA+Lq1mJRr32CwqpXxcAb3eCyOD0V9TMGtQibaizPkm8TeHtVx60XW9MmgF/QFfmG2W5nHFe4p+cSnnVbJu6Obxy3kVb73X/gtF9Du2PrncPwr+tT/O6fSTpdRYiWqbe+vHH7fljkoNefGUsT1X4v0139Ph7T7rLOP7tf2eNUYWyFWY/+iM+yq+MJvpSAg/FWbmytix6Cs0oTBbXkjq61+YnXr449TT3iwYcaHfA+N9nEXXR2G6JkEYuxwktVsYGJaAfD3xJwhj67abYP6s2wdW061vXni1YC3u3qswC1kru1fAzKMwU0YDnW+QaXC7YXacxf2Pkv8vGCWlK+0oQgTlCot1/S5ChKF5XAKb/WvmiQY3WEteeQRmruKYkDzftKO6cMEo7pPywLbFNSjLTleYHWdquSA1V21K2xWL5aYDAqXt0ozcgu37o92D80rbFXCbKMynwDWXkL7PAo98Qfo+WZwwGtUuBLO2IFoW/ct098LsDuGkFYLC/Mgw5z/qmfMAytr9yxCoMJM30H4fgbHdpboQDTbyKexHWyUB0689qX4fWD++9scUtm0J+6X4euzuQgdEButJAqrCbGzK5BnP1NtnA+zMqyufvJ+hMNAH5eAVux+sQQDaFiTIkOxH++wFc995mdr8AwODQVxpq7DmX8Mkg6gfHEQAjfOZwt7TnqXwdel9Y2PLSMAUZhpQabtk3fpEwBtmPzpq3HdMYeafwmj5Lsy9bkp5HSTdKcy2XnS9MKA+8dVywVx6ocRENAprDsuUuMC6w0bcG0JhfpwluylZkBOGyeuYwMzMA/BUjeXn9ftr4GOj5AWqS2qQLa8o8URCnOACDq4wnL2VC+bnFL1wHiZcUyAP6SgJWLL1XoQIMFvM0fHC7EentxFsa4g3zHQ9TEzSp/uZaKRcYQG38APzkkaAmVkOAjOdBVSSp6V+NAMCoJY8BvUzIKmUYkG3mhdmC0IzbtCpML9quORXjXcgWrCkZckN++N+431kRO0mm8VuOShXWFRC249+4gCc0Eq/MFs3zYsOHM8uUdB3QbC05OFAYdNgCbewwuxSxZLwcd0wjinsXtg7BdwPyj+btfuJg1KKRWQICrOZVif3brXgPVPbLKwz1Qub7gywcqrr684nR3l3jir4FGZja/2vXbA9ReXeDM/CYwraFNofU/AaT1DmsSirX2DVYa7rqUCdF8zedpV5LNnT/WiL3VVbnxXaDWODzVTL7HJLwE0zcgWZBWaPaDjy47z5okGZxyIL/4JB3JLphdnWjxn3fHxhPgXON6v5Q5Uyj8mr4pNRBRfMvDZlHkv21HtULRjkgtT22JS0RLIQocyv9HorhAXjXMi7+wvKYxZwmyjMDyDWVAMeEVolKNNS0NLnD8zGhtlrbJeYqi0I/rFZY890llwsdxYibiX+pYRVmFlcL/NYeJPXnTmP6hQHRa8XDJNSUIX5j1L+NdgnS5R4lKzYjyJEQGpx580XZj9KPd8s9LAJ7lS0Ky9aYM3HRn99zWfKNakzUpj9qOj6qDyknwmByFl+bz9o4gA1nB4QDlwwSErMBGahV9Tq6SA3T2AWR0LmfBe2QfvymMUSsmODU4usA66JfjR/X7CRBJn7wbEGymMmy/vUwZQb5mObqbd7xAaV7iwdm8NqVgqqMPvRmkV+uuSYVYONfBecxwyUxyziTOhHjyqYYjlEYbp+xi2V7ixgUX5h9rU01K+wYbCRnoXdVQqU7iwKWSvMZtpm3KBTYcO/Rulm7SbmoKxo8S48MJO3nkVo+9HKCpQVLSrZFpiFrJXuLHo4ENjwH5352PZrrLKiJbuw69qmRgnCiFlr+yxo2nkQQuwSQjQJGZ67Qmtxjq8Nib/ZZo1NBE1wXg4Cs0DHHE7z23o/H+KHtIuyKYgdEr3tjqNROEzoSah/HFxhoORpkfGjMNssyGp5hgT9HMY2tmW0jC9sx1SVPE3GBtI76oLZ2DCh0n1htvWIcccEhXX/mntG6zS3+0dNy0x9rw/SvcbBTw5KnhZZDuNoO75gPVFt4+gADsqxFtWOCczHNv0mxzLpuyA7NjhnRgckMF9eKskLlMJMkDbH2hX0E5i5ipNGkn4jMD/OEiUImowozEx35ViLKvjGmU03s/bZCrOHg8lZOZLC/EcpeRgdR/MpUFa0RN6c5QCUFS2ZgvMSABX3nZdXcWrnccYGqWCSkasw/xrnU3CCsmWG11x6naAMXla0wHIQmGXOU01Y4l+Yfy1LWxpHB3Ag0c5Rgv04WOJBWdGCDpIPzBt5gNKdSXZ6azzmBTPfWXnMkgXxDuALxvmekntG1Fu+pzvop3Rnslm1PEnSGQzzA7gLE5TuTF7YsZfrZJ0wTqjYBGbxEBo1vxycWgGUFS161heYL6/SnQWJRgqzPdUW1SJIPOq4YHaHKI+ZvO32RvP+mk9Be1SJJ146txtmCwI9YVsaR3dyUB6zqPZ/SJjOZgr53fvkNL5XjfKYxdK725MBoXcPWVfrV+0+YTpbkDRjbRztyUAJyiIGBoH5cVZyb6k4GNjuKfhxni2p5blgPamjHBIKs3UT1RblYCjMv8ZJQYfAfN2opMf5SH1UrjCREBzwPYBH0auSgEUv7AIbDqOE4mlIsqItL9eEgWEcXQkWrKdCfqQ+Eo/0AB6pj6QPykHG2gXjuPn7C3vl7SUBE1+mcasXzLQMi3+aTsHuNy6Y5IcojAxG+dbvZ32ufyzvCWsJy4HAzCTg6lNoD7v3BTNfhjOe7RdmU1ANGFr4T8Ts3QVuNRekTSKhXGHR28c42jSAcoUFbaBvWFZdOI42DaBcYVH96TjauoGSgKnpXtvXEdgd1kBJwJJTv9MLeTNjX0G/caYXsviAUWrQBeOkjGuc6YVK26VdCajMccHsPUv5uBKxBLfwlY8r/ZppGR6c7yl6zOFl0AqK6S6YU3mseZZxwarD0KIEy3DgesHs+YaB455BL8zWTd92ZWxl8j0Fs5EYs4rRcRYLKzWWjG2d0vE9C7s2VqmxAop1hZl5zJjl5o2jlxwog1b0cqcwWzf8Y7O87REog1ayWbtMlTVnOz5Z5LEanknvwhdmu6AvxUGu+zg6JiwYJ/GQcdZ4KtFWMlPeF5emdgchnXFWZTKNhFlxnKEw5eOKApIC6/6jM53pkU3HSr7x23VFYeZ9MNfUlGq7oIN5JDUp4+jDDkq0Fa/bAzNBYsoXxE0CVAatZHmbXdGo1Fix3ducZRSVGive+k2bv2Az9dqeqsxusKRvbAWh7fIfzSqD4OgnjkW1c7BucBBGPc1iklICgb0na8GyUy+w1zxGpcaKasfgiNWgUmMlYxt2Wy5Y0kRJYWAzbZgQtsNBo/TIWBJCFFgz2I7QXhKiMJtCr3HrDYV1W94+En0KBykTvmRWQQUfHDRK4mvGpaAKswXRQG4QPYYjVrNgmRsLRx0lFlHiEa0NSB6XTWGMfApzi+Vwdv11ZCdcsGaCpGRWgWcksG67oLo+G9uwddtlXFdBBxz07wvWfWyV4bsgtAUJMOGmg4P+HZXzKooeK8zWLX13hoO7SWiu4ncZOGIOqNRYkiTQl4DcX/Mjg5AvL+89RcqvGt6CJA/KUUwVjpgDFu3InP3ohvWkVAqOckssM+nSuGA7SrBgmOTQwpHM8ww7biWvMD/OqVMMh8OOSrQV78JOmEEl2kqm4J44lqwxlsL8ik55thXmX8svh+rV+qgMWpI1UXvnH5gtiL47B6oNjhQXLJu05Oeqqd7TdsF8s4Y89J6wts8CZ2TycJQNLhjlC+K+MyptV/SSAofvjLX8saf+4ILK7hUfmU3ujbWMfGzdDDNUErD4LOx6QKyFkpQDhbHBOD2Aj+9sYxPLIcqQFJhJb1W/PoipwpFGgsoVFtWww9HrHOtO7b5IDuFI/EDlCpMUPiaa9YLZhV9b0mX7gcHxtSzmAEd3cqypw66w96pRrrCoeBOO8jesvSZ50XBkm2DV2rEguQKO8jdU5rFk69Fv8ip2SJTpJzCX3p5lMsPREh1rd/5e7ox0w/xHKXlagqOY7mH5SPK44PB2UQnKkl3wpyWsA5NXbDiq5FB5zJKv+SsPKo9ZxKoBB0k1vjxmQWYpHCTVqDxm0kegQ6lwwfxGgpkLkj8GYVVSzXjd3HdGpTuLqoBBEmZsppqxNuVk1foDs83C7LEbjvQbVFY0WRCc9VIfTnmNFf849bR3ATnfU9rLO1u+WU6gjUp3lpwF2oKkFJ0BYxscvFJYZ9K/XmFmNFaJEkQhRDiiBFip5DPlrReoxu0+FeZXNI2/puBXjWasBRFahfnYsrxoOJoSYt0Za1fSncDMaHx5zELpfWD+NUxi0XDEHLDyTAVpp98sGCXhdJC8Gls3rfYKz8Im98aWpqLB0dEPle4sKppQGBoMU7Fszr25YDOJ9yrMx8ZJfi9IaOK9uJTuLFlezzZB5TET2HhKHzcMpZjOYZjU/uPRqg9bGsMXWPevccLCp7BXQlqryQsU/udS99haT6pZFWbLu+lZrtsSD7bzx0dIKjUUZnsqSjyK9+JBjbVg3UrznjW8f9TEsnVMuiOhRH5M3nqmF/AMELXhRA2jVSoXzOy3Ju5/lEEkMF+QAUk9oMB8piOLqSrM1g2yVi8CA9t69esDYhCUGJd/rSWVj3gkQaFyrEVBP4GZzlKOtciK/sJ2ojj3VscFM52lrGjJWfBnL2yby/qyBgVmpntDSJKKBQY+NswlxCttF4zi1t4vzMY2sxIMlDwuk97ZEmI3gbkgzYwcEo/C0gWDfApj3yHq1wev/3hGGpVjLUpgUJgtyO54dfH3CsyXl7KOfig5ZjbTHU6/4r14pKLhS54WRH7w4H97HpFzCfHnQmzHY/fPTD0VDdtujHVVauBRzYpt960Yneo9tjcVDXvx/oBPQWK9YWCwLNCBwjlfDAb5jYRugvZCSQ6GwOzU91qTkh+FDYP1XBl5mtyCQcLpJzATJOUxkz1to1x3r7/cLVhWCqowMhjnQu4cudil3jmiTFSYrZvygorRiNzogpkS742SrAk82n2i8piJkPPahHLBzKpRHrOIiR2P5DHs3VuWACPUG2brph2v4rvXy1Sx96TBusIsIKl0Z1Geg8JspqMllbYCM0tV6c6SPaV9ZEZGY37BstZpeBS9LhgnHqXA7H1B6c6i3DyFTYP1JMcMj3afqKxoUfcQPFpqCvdzXEqARyoaKitalBeNRyraglG6bruOEjvWdBd2HSW+5GlyRc8+8YINW17NMZMFGcTlhpmEqLcb5PfiUW6JL92ZXPjUvvJ2RI/7zOWteinBgoEnpSyPBy6Yb71WVMndO/mrPnYdJfbpjB/r2pn1gjX72tGQ4tsRBo9yS1QeM8nenDh4XjA/9QTp3XuErDvNpAUYHh0TsJPflmvjv/K2WfhQecyi0CtKLNqEnEfyAqUw/xraTLn1DhfMAh1KUBYVJuAZ2e7ixoq8Pfn19YL5paqcpUEttsLeC3+IdpYQYsX2NY+rd3VHpTuLKuIFZtG8IZHtIiHENdF2w8hgmDTjxjNkPXaR9a+Qb0tV6c6i13+UWLSNTb3dgCIAjwQtHJvcm6l/3bG6TVClO4vqdvHgf8NRnZdgqUm6YeBjY1u3taPlu/XObYLKiiaCRGN83didFYZDvN2Iullg1WGQhHQEZud0tJnUFOPRaBKHBMAj7k08o+5Knibkt0tCK10wU5Sje6n78155T8GuQWVFS84C7gWRkHUUJ8ejjhKVFS0KbyrMtn60v37Uwk1j9CSFDyUWXQyWlXHh0QoBle5MJIS4XlrGCVVQ6c4iyms8ej4uWM+nsA2zAfDXFDYMfWy1/XwNbN00/00uh0rjeyM5twkqQVnEp4pHKSgO7Pm60T7OiPmebttSKcWiAkk8ssJQucKi6kKUeK8tr75iB0TQArMnkrG7RV+NwgVm/sKQIHPE1a8wHxvldgjvq2Zyuqc7xwyVeSzWp22/sI+dsfazIM3z8Bespxf+7tK4YCPhFlaYLQhlwVKBuWojSpVR2xaXEpQNfQwCxBtmP8ot4ejAg9gNB0PSkAKP4k1U5jHZ+uXJ0P01e/YC7SoVnvq2zZWDeewKgKOEhdFg3pieiEe5YHapQnHpfUgbvrDuTjHskPUV2RbYnsJMur9NqfEEg5EVgHcJA31hFl1RHrMoy3oe3S3XqLNwk8Js3WpPOhBNCQvb2FTXB2IpMNP1oIziwWPQPEpBUZnH9H2h1DPVdh7dLRcsK7xSmP2oamcxtqmfAfApwVLbhV6SCK3CmsGyVI0pwVL70T7ymXY/9UpQFnkfAmv+o5Rk6SjMv8ZJwrPAzIpWHrMUZsoIRk+ieVM6SNoujCwveh4dJBeM8+Ud/uylBGXJTMfeLNHOyfIOv5GUoCw5CzuE+BKUBSHreTDdoTKPRekQArMrGvCP5UXXzso8pjqLCs0LZk9LIL5z9GgrMN96nPk5xS296mJLABwnf8c290y1PiswV+YZCgNt5hgvyHQDAzZpyeWfzqP+FGG/FK9bsHMKyzLn51FY+vDAJP7CPJMVlaBMLS6e2G+YyRtB8gwxz5xG2LygFwPDPONvQJwUm8yj8hGVxyxZEN5XDfck3qsw21PGfE95b5Y4xdH76QeGpeS7wO4UY8l6Lc2jKhOxZNSm82j6gEpQFh+ZBwYGoyT3WGDVYVmn13mmPmKtSSB3nqmPymMmM6Veer9gpgGVxyzerLq1M9YsL3pK8Mq/NpPXinlGpZTHLMpYE5gF57G15JlVYTa2lqVDCMysGiUoi6j/BGZXNGqr5SClakoRos20ZynxAjN9qjxmyYLsAJHymEWdEOfReROVxyx6M5oHNRZid3kbFa/l3amPqGo3ePa6YCPh4xIYOAyTrqDzzEJ8mceyH/VdEKdYNqu1+lUfm/kflaAsWZDhFv5LUBZeqpuEH5WgLNlTb4K5YJkjMA92fVRKsai195RAh00BfWxt9OvU79cxREjaL86DzAqVeSxiL5xHXRsq81hUJTeP7pYLRklHmHlm+iFykps3j0q09ZvV1o2RrnM63a9/CcqCdgPzzPRT5rFkQZyoYcFm8nAwj/I3xJlrwCPpTpnHYvP4A4P8ttzxEDy6WwZfcyGnmXji80y6Q/pDfeykO+SSWoMfWMuXl/ap5/HXFMx0xx1Ovzg6puTm+ddyf6FuA0O5wqIujfNo5ojKFZbI2zYJlCssSroTmC2vkoBFXBMKe6egJGARD8Y8+LgWrJoPOGn+jM20s3KFCUkOSlP2Lwz8ayN5l1GYzVSc4ohUc0rkBwxGqYFxhHSUKyzqAD7PkI5yhcUnq+3XsakB8CCRUmFkMEgl5Kku9K9R6onvDpKoJGCxonwiP/ajvaTuf9smwewtjYe0bRLM7WJfz9PzTOFTrjD5Gg/47mnbFQfKFSZWdIVyBktJMv1sszolpSsC8wUZJYdtG2lqnDyQXpJUNFsQyTGTPgI8B9EFM2N7pnFygdkV/ZKABaTodAY6lAQsIh6ng10fJ2Tv9QIzY3tuXf/w1I0LZjEuZffSPgI8+7xh9jXM2kCTRDBsCpoVFpwsOiMYLwlY0GlCYL6nxyv2942SDkr/pSdr8jCqMJPe3cn6ClkLzG8kzQoLLi46U6qU3SsZm9MXoLJ7RbkEdHS3xEk1Cc4LzO9eymqg6Ew0UnavqAuGwFx6KetpKzCzQ152r/hk4b4G+Y+x7aelqUyeAWObwHzdeCZ0jgIz85hKSajYFDYN1vMFcTKrBYMka4IO2vyHEcKCCUDzDMKQ8OE7jPKZHrBacuklV21KAtYk8iO98S4YG2zke7rzkZQEDNRGmv3+mtlIL7tXUGJGZ2rQy+4VeEYkQRhb3taTmmI6S0FJSTUl1N/b6aTQwWCPSgIWVQELzLd+d7e8qLEU9p4FJQGLAkQKsx/tWa9zOsjkUdm9orQlkniIjU2rlsI9rWWPTV+Kw+Wt3vYIlQQsHtuR80PiFMdiuftRSqJrXL9AB9sSKglY9LZLB6M4KrtXLOSbKnzBmu0pQ2t4w2xs0PMF2VYNASRMdwKza5C0WYY8VEkrkQtmWw+cWg670eRyjGq+IDtRnPRBWV4Vayvtgtk1qJRiiSD1fZxxJrwEdBAfIWmPqqBdFJ01nsoVFpUNCsxyzJQrLJGQHTah3VPjx6rZPR8XbCZhYYXZ8k7KN2vs5d3JYxcJmMD8OFNNLFU6azyVeSwK+pFkwtjy0kiq9RVm6yZqN7ZDnpCOf42TlAOF2de4JlRFCrOZcsuld3NN0A6Aj1nonoIF/YidB+PREffXfOuZk0w/kgDR+6NcMkZxhaHBRmpg7E6I+BKUBR3nBWZWDYsST/bUacwXjFNL9Um/eY+M8pjJgtRl8n3HNt0w4x2yvsocFMYGg3xB9vON8pjF3sdRMXrwmF05GAqzKbSay9v0PeXWkoRnhdkuNK+t6MsrnjfMfzTjMaMz3MRpVhidpaDcs/aLdDCx40t3Fp9T8vdTpTtLlNEOXindmfaIX3sPF8x8QOUxi4pNBObLO0ou5JtVg4erj4de7Du2bUop3VmUWUpnVIqVKSWogaIzKsXaBFOS/6WJ7AWzdYPsxZPO+lNlRUuump2zzarEY9W2OTpeVrTQ7v3AOF/eHW5SurPYMDvCTUp3JvJWJTH0gplYIqQ+YNsZ4Lwj21fkR2H+NU7v3rYzwFmcYhnbMqjhO4XqNrnymEUMzwrzr4EJ+ZIPuGH24MITU7HcDFrIcya1igJrPjZO3bEHZrugke0g80pgfg1qanco5G0TgzBREhamM7uJueRT6G6uMGfElQLzm5yz6mmWGJdNgbOIGUsGkX+Nk0dbgb3BhKkEZcmPes7PVOaxKDOBJZnHYdmbOB9FiFMJyqJy8gtGFoteJ+Hk42KJI1WDZW8fCpsvrJZ8pt5ociqPWZSPxEcF34Jl+ZZ8VMktWNY8VGH+ozNJDRLYngIn1awCawZTJR4k8/ARR1qwli8v7uXVkHXgZ/FBAibqPU6YEdj+UU4S2/hImJlKdxa9OwvMZ7oddigE/YINm0IfifHDR8PE+bKixTM9YZhoQBZ+cv/Rmbyk8FFiJikhqbyRpfAtWLV1e7LB+YK9sZpZRk8UJR8VVQuW8XHxwQE+D/K03rF/JKR61H0WKOmp34GOqXRnkXMnsG7rtpPHfhbkCXTYLkD2qqgwWzfITHeBgU1hB8CvzFKWeIidevQUvjFnbResOQwTIkE+KoMWjPOZejxkFiUjDfd0BzoWDPKZtr1uu/Dqcv/5oJ9aME7yewUGtqfU0pP1wOxr+qAcJI+xxENsF4iSBxc+8kOmcoVFuVICey2uqSRgsQbc1FgLlnVO54Maa8Egefvggwh6KglYlCjOB+fVVBIwCZuApMVcsGmwlu+p565MZfeK3utZ6oyKwSA/zsMvLiUBi9JIBLanMPOt9+L0qVxhiSB52GTWWpIkKIHZ8ipXWCK9TmY16073+j2AnpQya/W+iu0pk7tgdlvWOpNonsLIYJTqrN2IbVatng4ycvmgR55VnqebpLh0vM6CRwmmMo9FuQR85IfMqk2lxXSnfonl9NtSCcpkplBmu38UfGxZ2ITFE/cfpaSDJB8u9qz6ih2PjdwwU7qz6Fmfj9Zp8yUoE+3M3OsNs5n2jD+Ejw5rU5nHkuV1p3gq85g2q+UOdMH8R/V5Op4p7yMzWi5IvHdhQJIQyMJoZLswZvJypzA7MsqAGjAJ8OGfzgrZGyUfFS6zQk/y3/jImpgVIImu8EHdPCtgkgnDUrpi5xQon+nWp8o8FnXZVpiNDVvytMSSDmE/ipCvW7Pnm1nFr5cpzF7Ld7O6BRNmnSWVt9b3HSJR9+glhQ+G56nMY8GzVyuSXGESon79r7wpzAVpJpT+CjOrRpnHgpIfhbmQU4t7Pj4w50eayhUmy8u9EF8wM8yUK0wI25+OJXjDbLM0nP5bc/fCbHm5xX6Wwvw4c5K2pDBwGMSEKi/MfzRpF/XAmtVRTqUUC6q9FPaGN9eoaxzjUpgJUiseGyRox+uYwuwaVBKwoAr4gW37TUnAgrCwwuyqURKwoLpQYWZxtTpif+GFNYNhvln7LDTteBVLiPeSW25wiet2b1jzFhIVoN4wMFjCzqowM1daG/lZ2IGOgyvsmy2ssOZjo3xsTm062+738X2GUJhvfU/yex+Yd6ZbsJnfIZ6iPJUrLGDGVlizdRNFmUwBPAjTRtIw8YWZkI+kVZ/CzJdpI2EZfWBObTpfrrBf9aEwnwK0uLZCYebtNkh6Q7wwm4KotsAaVJjdvS8J2O+z/gObe7Owxa0hX5htPUJMUKYw8+vbztn+pigrzDcLKba4FGbXYEPOBcl5QWeTyLYsSJcGkF+Y+QvK7hWQ9SnM/NM2MRck9mhe00Lm38S2C6ZsJL+lBArzK5p6ftXwvt8I8nXjLSGUH8Ba9hWtGjBctyO60tiFHHr9SsgRXWniYkvt/8OihDfMJIQxLg9RmBlmjb2fOHFBSGGcHudd8jO7tt4QO2Qdxi+sulPctedjKL2br2YqCVgsIR/YTJXRJqJZME7F8oG9u9BrSy2HD2zE7NMKMx+wqwb8fRh9YbZu6p/qgwvU+0fNqumtpkL+FBDZ2FqPn1kVZg5Ub/6IxjS+V031YuHZxfEMqDxe2DAYx0/nD8wbis3ea0xEozAzGl8SsHimzlezYAlT8Qtjg01zipc4tXHBzIHqogGHxgYr1htmPzr+kF7nhJlKAhbUVijM91RfiuPj7P2zZhfHU5g81+9fY/P8kAWbMdnLBVPK699ggsJcLEWfBlz9L4wMNvIFcXqWqexescW122xNZfeSmTYhXPvC/ABCkmj0wmzdMAn1K8y3HpPu5C/MBAlHLpbz+FHI5c3p9aZyhQXpXi/MNkv802RBPCN3wZLmUy/MxjZbvvX7waXvd+dlDPbvj3oO7VRKsWR5ae+pKvFfztIXZstLf4gl7Zucan5Fn7DhlRoMXz/rgfmPYsyRqzDTgEoplsgbbQlRNzb+Gu+zwCNOSlGYqzbRzqCtSOu1vPtpSbnCgpiqwkyQlAQsKPRTmPmAo9T84to2kpKAJTeSpwFPJQELApIKs9tyaGp3aJO3bUoN5Q+RTObevhbX5iefSikW1FEqzDSgcoUFSZ4vzNatjnTddn7IVK4wzUdi5Ptrw380KSB6YbYgzTunzzq/Xlvb1uDL7vXLkasw83ZHo7gZ9wuzdZN4r7QRXA4j3LtgpvsQ7RxvfXNClansXvFZaHXLmzZuluWl/r17n7PcDZYkVyjMzoLSdsnWL5+t3TCfglYoy9sucP9KSPfXijF8eYGgtQtmIUSl7UrWzdukzgFJP/EXZl+Dnq/bCRv5kekewx8w4zqjViUg+V41QxSlXtHUjoI1hbn07kfb71vbCzN5k0fboPfNC7OxYZK2pDDfLMyWt54hxKGkmoEnLjBfN9Wnv8XCCvP7bSapaAqzPIcxE0bxF2YLov0o4685xfpUdq+Av1dh+0c5fj99YfY1anGX7RdmC0Je9Eq1tHrDbAqqKON1a/uq0Qfl3zKuB+Z5+HOIPpU9bQ1mu2BmqSofV+QDKsxOPY9cQsa+QxjjMnyFWWR7sLe5f2hOywUz9aG0XUGhn8LMlFLaruD99IE56+NUPi69uAqfHmU9w3RQkkK/FzYNRvlxBjd+lGgrsi3rwQE+lWgrKCB6YTbT6lOoBcq4YCZvoATav41jXhgajOJ+uwoDh3HM3fTAPIl9gvjOiSBt70NpuyLVJjB7r1faroCM9IUNg2F+nJ0zYSq7V5BtojDzxEHpuAPVViWPy7a+O60N0eh4wUxngdKMiOk+EfmCdf9aj7P6X5gJkrztJkJ+wjDfhf10riRgoK882O6vmY0EI0lFU5iZ7qBdpWJ521FQGDOmNn1g5IFcgJI8ydWDRmnBvFHRkqlrF7aTouxesrxLT146azspADPXp07KtGAJGYLCfHkxoaR4Yba8Gov+zWlUmB9ATAgYHxi7NQhZG+gXZvKWZV4pzJd3Jrx5L8zWTRKek/uN9zkVx3Oqn1VqvWE2Bapxzs8LsymQZzcxY4MLZqpN+biCBusKM10Pf6nd7UApH1dyRfPeLG5xRu6CHSFr4JFeqg/Mv5bkRb+wd0GUaCs+zg+MDNbTPX04r4rB0BoQ11bq/TVT4qiMlL+kTAqzA4i1pCfryJBUzqtYLzywbrDs/fSCJawaL8zWTamxfpP/XxgbjFMzr26bHHdH5suBqufDAWblSA/MabumEm3FYvnAbGyiKIOuUgqzk4Ut4SV4YT6Fmc90m+7KxxX5WQKzkLUSbcUX12aJn8qglSxI8yODfeZbv1NGlWgraMb9wmymWlMcXg61bSEX1Rb05XlhtqdjpnfvEerH4Rkdo/XyubiOlFEl2krEsu+ZQos7hSnMbnIl2ko2axcmoOQjJQvidBkLNuNE8RuWNDF/YSa9ysf1W2L2wMZeEEza3CvMLC7l44pyMARm6kMZtFRCqMH9oxbIVWqsoMRMYeawv9RY8ZHxatYFA5vCEnXEC9b8a5hq5w/ME2aW9vhqwAdmWz+zd+d6vi8g1dR33qxoC9ZtCrxc2nnDbHkJcgnxNqkTiXK9sB2Bl0Er3gV0B0oZtJIjg3uz1NvV/De85A09j0sZtIJKtBdmy6tvu2F05YBNbXEYb71X2s4p2jng43pgTk0/lUErgXlh6ZxlxsQgCqs+No4TUF+Yja22uMRMYeZnzdrz5d3m8dQU5Xjrt3k864xZbR8YuyApNVZQsLZgT62iwVpNv9a2VTNbS5d3Vz4u2EjX7Yke+4/mbsWmxpozSwN+YM3PgpJZJV9rbq7MnqXwCczlrScN7Fo7MyRn57g8RGF2W07Rp0GHDoWZXpjqUf5mMj+wnXKgLFXRQ5XAhs10UJL4ITDwr3Fi9zbJQrSZQo3r2hTmggQtrmt7YXaytuPJBWa/YKZ2X86rX9bHF2abBTPuunLB9DU23tMd3pzYk4fRdsYtlfMqWd5thyjnVRTqb0czxzkxYRl9YTY2UbvRi2c7SMAWbCRhk3amZb5kVsH7Qju4whZsxtzCD2zbIZN2rnsZWG+YLQi1/CycsG5fI+kC+IX5gmg3B8nNo+XvfmCwZ0qYSy9seSM/Mm3SqRcUZjc517jy8YaNfAq7KlM5rxIJ2XaIcl4l6wbuL1Cp+YI4+cZUaqzkDtkBSaXGiix8hbHBEjIEhZkdotRYqFRFNPoNsynUPwRp+t1Lm3zjskMEZr4z1Z6frB30I21ALOqjzVEuGPjXMD/128BQBi3xF5738XrB7Lak1uK+ii9sGixLy2wHCdhUaqzIzGtn0I8axSTVL8wkRBsQB1aNwEx6qSfdQxRmvgz1mpjuTYJXtrxa3hvP1LvVLFi35YXS2rhgfmQ6Jg9V7axmpc1I+TOF6v3Ep/JxxWP7wLpF3ZeF9L0cPjC/kQj4O4W6X/9JtLOe+lrwB2YSAgkJv8L8AIKvG2LBewpmW5Ko3aBjqcLMdFcGLflRwFI+8vZkSNoUsMSleQrzA4gtVeJHbSztBsTXo0aTCIYtCFKSxK4wk5DdpuEKwrQzgkGqT0N521xh8yWziuVt11YomVX0UtwOrrCli0oSpmsHV9hUMqugaklh3b/WkyT2JlEC23rCuJuqwvycEuV76gxaU1mqxLnrCK3fMBsbe43nE3D+yhv4+6myVMkUBtSvatuk6AsGSTykne4/idqNQtYCM39Byay00K+OzhfM9lTJrAKylxfGBvOxjTHGd912MEHJrIJ6Z4VZSEdZqpLLwVsGz5elKnjlEZjd5MpSJVu/jBW6YeBf80uV67xO/fQ4OVfO5c27906ln0qmsF/uWDzKKGImMJM3JYwSGIzB3z11tqXJogFjU+qBTYOJTS5xS4Cv8VN5b1ZvyWO3wmx5e5bwrDA0GOTrthPbuM/Uwj8S27hT3OJQYb4g3SuU+5xfc6WVPQVxY2V5eZSvamv7XUbpp2RBniYy7YKZMuIB6RR2v7ap9FOyC7XOr856SkH9ay5vdV3kn1Pf9oWvLFVReFNgdg2yhIWDku0XZgcQZqqMmnfBWDDKx7YpAljivdHXuuRK2fLiSDZLYGZFH/RTl17oUm7pPzqTDMku7r//KMe8xwozM48luylo3/PAdoI9T+cxQ8ly+8LM+FH6qSiTuYuraLswKe6OpDC/uCbnX9vZ6Sz6NOgW/cB2IJcp6X+qMItss/in6dfMlFKWKhHyJg+WJ8wbUiwY+llgvLZ+F87zppr8HRvtO4RLUn/ajyZKU8msJDNhmUhlXjAfG/8xhf3uzFrN+svO+sJ8bJzvKZvlQKUk5N4Lth9tScmstLqQx7xh75EhZamKl3fXQJHySkXpN/14o6SibY9+29Ao7D0LpLxS0f3WD4YZUl6pKLupH8S8C0aJCaowfmGidoMu2woDm2nLQmFdzONmMIj7eL4w/9pMwpsKsz1tu+N8wcY3zNatlyS60o++2KSEUXL39tnmvGDNJES1cyiWD8ym0L3CZS31uGc6bGxpNWs/HAFSiieZQm2132MD2yz1KOM9PWEjySfv4i/YFMZMYlwCc3kblG993wsir7FRKUE/SqVImaCilPh+cOks2EgiP/1wUkiZoJKZeidEKpAVzvfjxZOUMCq+354Xz/rCMKsCVpgtiBJGBUVhCjMhR8z3dOwbSZOKg6qlfjDzUPlD7VZvhUBFvN3o8bGLn2Vjm3+cetjL+4d2fmA2hZkZPwLz5d1lNU9CO9ww23plffwlVFGYX9E04hbVCgOTN32NDQo6+kFoLMXccaSxi9dmMyVKIo0Ca7ZZxPnFhXt5RTtHJmg/yIVIOa8SefPQ64Jh8vqvMBvb1s5XnVE/mpiTklkly+tttqhqk994T72GnZSlKjkL6Jeq0k9FZdH9eCkmpZ9KhNz5BqkWjgm0X9i7vLXWJFjaD2+Xau3JE4nC7Edrlj4tMJOQqglasvWlnIFchXWDzfy2dCJoUl6pgGNNYXYWavPXf5qjf5fXO4VRbdn7qcCqw6alLU3JQb9gNoXGSdyyHw3WqfYsLbMfvFJU+4jbW7ww29MOqQNVaa+bhoWDGJfC7Guj5LflCetJbazAXMgHxLSrCrMbqY4sY60fr/+kFE9R5aPCbN2gJqEwgTXbU+i5PvV0VqpaGSRTAGpwwcy2rNp/QXYBiMcNs60X7RylHPSjmI6UuylKju0HNRZV0c7xpbpr7uileArq6/tRc0f16Gf0TSPpR80dKRNUVJMiMPCxsS0ITvgqo1b3WZh+nGefXyu6bQu/zpYEmfvR/J2UCSqOOTQPzpMyQUV0QALzO0SbEgbJ/wozIacsybNLrMZ+lDzbpC7AR0KaJwRSVVaN+Gv9+Bqm8rbr2kgJo5IFcaqiJ5cm2dNxxGoWrCaxQYFV2yweiV4YR+IHKWFU9C4zjh7xYqHEandISOedQislYa4YBxMUKa+U9Jd5UmjbBTPpfXml4rE5k+eCoX9t2dz9gpmFr7xSkZ81jnQIasrwHDjs42CColaTFjkvDA02koy1caRDkPJKRQXgQ8q4bEGypoQvzBakefL/Ohbz/prdb8orlazbdlKUV0oWZDykVzfMZtqSHqMKG7Zum1UDy5Np8YWZMmrabTC4LYcwQbHBMv63caRDUOs93wWwiNmCJV1+HphzWZOyVAXdal7YeyO1Tb6x/ni6FePIc1iwmiTMXLCR7+k2tttIWt8qzNRHG5yfU/QrukFNTPdxRBpJWaqSPT1hf9xIJwySfPIhcUu7Q7RNQ0DgIzA/WTDjzukvzL/GyfPNOCqqqKXpXkNSNWzddtOHX3nbtmVD7w/4eHA3zA8gQvICJTBzeZRBK2L8EJjZSE0sB5W3gqXfMPuamARNHqrKHN+v+QsUKYNWsvW8797Z8uXdodc2Rz5Tb+RBL9GWhjeJ5g2zPRXLISqmExjY8pJzEFUh4jxgT7zXYcMWpDX6ntMHZmOjmW79zg8hpcaKKCnGUaSzYFm6/jjqZUgZtGSmfTlGX9iOHjcxCeKLq9atASXqHm/9Ee9tnGX1j6PjPCnRViyW1VtIUC8Jq63CzCRQoq0oWXGcQeZeMralcXR/WzD0esDavgbGE6EdBqMk0DGO7m+kfFyyWSzlVV+Yxd96rflMPWWUlLZL27pxbfWC2TlV2q6IznEcFOuktF2y9aNM/hyZTWNOvZV8eZ1+asGaSchAmHzBTMsobVdyFvreegn1x2beJrOi3jApwRhHvzZS2i4Z29Lh3/vthKnlEIvlCcsqbQVmhpnycUW1sQJr/jWOiXkVZsZ2HzXuVqMwU21K2yVjA27z/lE/C6Pn8jZctSltV9C28oF5UT8pbVciSN6LhJS2K+i8+cLsR9PCK4HZ843SdiV377YGlbYr1gtP6NU2S2m7YnmDvSAanA8itEMitPY1bDFJ9QuzXdAogQQkecC8YbZuOJIaz3GQgC2YuzxQ+LrJccsbcuJiC8y0jDJoxYbZA7MDKDH8gGf7hrlH+XQDLxfMhXxmxSYC8/tN3f9fkuoHNrdYUu6OHRHaTn/sghMOkBJtJSdr7lNPmEvIdF3fKek9/cJM3nb7xatCWWC+WdzSKMERoe0M+dho32/i/qMS4sFlYJDHopW2SxaEC0O7YbZunAXWBGYGxsvHFe/CDpYO0fXJnu64pdJ2ydgevf89gJ4EtWAQ919QWPMfxVzevOUcKR+XLG973I8LZo8aQ4MJ8XHelqrSdkWZfhes51rGmf9JabuiBIYhFVW2CxJMiC+HE6YmQSghu4EdKbuXNn0gHJ893d3fFmyky/vEBh020806YRIliB4OhhRe2YJoWfRvm/sGB2HUgkGSN6gw21PJf4sCHSA1UD42TnKPQaqW7EdHTUKvAvMjoxSdEmSWHKYvzGe6lfhl0IJEzEzIx0yOjMDMUh3g9HoNCo0LZu7YgJaErAVm9tsAyMe2La4BWd2HwEzXD3mI1xuJaNYL5gdwd276XV6vKSblCkv2FDy8qSRgkV4QmJ8FJdUMwsJwEB8tGCRnAQ7iIxoa6teXu9HhhtmCaJF1vLywL9X9Xv+7WfsVW7nCoudCOGp5SEnAosdugfkUtChMHkZxjHrBzCQYc89UjLkLZutGJd+FrcQHeXhz3RPAN8yEXLlNgmcvgbm8EcbtFxXmMyU3V6ZwQHxhLpZa7fXb7+OBeRdaGrvn47enrcIsujJE10ckYHAU6ZCSgEXRPIX51yhfEPKsCeUKi5I84eBOJyUBi0x3OLjTFwxzQdpKHMpMeH4UxgbLKNYFZlYNVPc+Wh9Qb5jNVLPpYuk9YZC8A8KR07hg2WsFHDmNBNrMUXqdQ/1ZEF/eVuKOMC+sG6wnkW04I2ZKAhbZlnBGzJQELJ7pZr+hlwQsSKmCo2qJlAQselWEM0MStNNEEO+9YCMxGuHghFmwmbAcwFGORCC6XraeJTfigtmPjpJ0hFGY7eloSWgCJHuzGcwbUmBr3C6Yr9vIfECB+TkdM9WnD8wWZJds/5ysI0wH+0XgR5Bq3bugJdtBwx04yF4I9FlfrOhlZ8IFM5cHANOrpnplN72UYkHRq8JspsqzHa/bDqwBOq97b7V9BanvOwRH0q0GzsAaICbpEHBmSCqlWER3pjAb22zpHbLrswgmJCEdgZkDBfOPsXlKPCnzWFRABGfEDCbnu3DAqCVuBZwRM6Cez3SbeUpQFjTtUtjwr2FqI9Wxr0GaSQktnIE1SPtAKcy+tnPdLxY+OErMFqwnYRM440jAWbo+nHEkYMo3az9lgnbBkHM64Lp7d3qh0p0lU9iRHywt34Wdm4faaDKIggrMxFLpzmRsa6/qx/h5gjD+tayWB87ENmVFG5rTOKFfMHBYTaJ5cMZDUDtIBo2xFGZTEJMgtt/qtpGUFS12BOp+4FO6s+RHd64UNhekufQ+XzBzBFCi7vK1UXupF2z/KCVUHgLzdVPtHAsSe0wVe1Y0AVLtZWPrM7WiNyk6KfOY/Oha3O/F1ZyxjZR5LFZtu1XfgrV0Qdp+WkINgAcVLiCcMLZuonajrnkowQRbN1G7UVa/wHzdIPNPUQqvbEEgI4zCg1aalHlMjvMyy87lFZip3Zd5TF6KW631htm6QSYhePS5I2UeS6dghtnLPBZkb6KETezI4EzqZb6wmWXC4MEwQ6gBcHHYsf3AzLlT5rGoTBUPImh6KcXiXdgZRCj6dGpWWDnNPIHZOyCKtxs9PqKETWwK1PNdGFve6I+t39oZaSYnC88gjFKKRVw6eFTJ0csVFhBB49HWjZQrLKr7EJjfbzzyBfEia3q5wn57ASvMYg4vV1jgFCuMDVaTnkEoFXxksObkkE9F7gWr/qOQlK4IrPnXsgzJC8ZxN1WFmbxN0YBRdEVhaLCe3JYCswflWTH/0el7qpRi0YuAwvxHKcnSUZj/qLcsWR4GtAvmC7IpxX7XbSfzTO0qFcsbedBPmceSs7CzdGabuSB5gSTNlClFYHbqX4KyoDRPYTaF7jN92qR8d2Fn6ShBWXIWdjK2EpQle7pNgtlnvrwnjPM93a8Vc5TEo1RYM1hGuYMSc7CTNTJWDYXZuu1X7J8FeUIT/jVMXu7wIL8lZUWLgld4kN+SsqLF61a3rp9QEkZxPJhj6WVFixdkJ+5OyHJ+8MyrUfI0+VEY/asB606fflnRQp21KWEXjBJqUzwIVeglT9PykF5umIslZmyZeLr/E7MqEoXZumHGaotnlEDJ06LyEIFZhuQUyyHK3lSYScgcSXE6nnk1B3nauo++NtIHNvOx7XeZuS2Hi68GJXfFDiC11EY6Ulxe8rQgDx8PFhdS8jRZ3s712qyd4jLJ29CMJ5MyhWG+pzuNZBIn3q7A7D1rqoERb/0u9JvKCRM8nePBu0JKxRblggrMPKOpHTqC6hsUh91mylkFHx7srESlJf12BWbGD+mbeBBdwYOdlZRjLaq+wdNhpzLzKezkCiqcEOIJzGIOyrGW7Ol06aU6krQlgdnFpRxrUawGJc/BFkTD6QFLvMDMl6FWEoZnhdlMW89vctpja54fQqP0ecNsedUkiDfrgGlKfMDuhQfDDCmPWbJZ++1DecyiSCOe1V6kj92xWLIbP8pjFgWIFGZTEE88Wd5dxkVjJBEMhdlMR1Z9g2e1l9KdxRbXk8BgY4OaXqpt63plRYsKJFFiDg4bSZsGPBhmFgzSmR4VVbQd9p/lfUITPgWv9oI6+/dH2z4L6DPtHX9gVo6k5Gnx8rZdpEP4x0x3AJwwPwtPDZQdQJz5THdkW6nYIkGaZ3ETpdnpF2z3vuF5vokLzCwupWLrUluBVO4fNYNWqdgivTClVMokZHISwRCY5RIoY1syhc1coYxtkfsvMJdeUeIyheU1nrnuU0qlbKYE+fLu1wqSKEFkHs+DcoeInUngSfSrN8ymwG5K9TF/xmbGj1KxRTHVeSalKBWbBGFaQfp+zQlmiXcjj6vJ7zzDJlxqQh2jMDJYT2or5lnGxWUkQq4w/xrke7opKZTYLapVVBgbjBPuJoHZAeSanXqB2d2rxG6Rdp4H+S0psVuyCycsI1ueB40SKf9bVIk2D45c4tbyme7ID+ubeECjJDBzx1ji5FHm1ZTIj38N8z11ej1S/reokFlhNtP+x8W1Iz9KExfxIynMptB7QuUxz7wa7phEfgQG/qMzMQmm5NWYkKf5b1+YPp3H0usk/MSjJ37WPLN0lP8tqjOaZ5YOD8yv6LkXZGRMd/Pg76WXJi4W8m2pKk1cVLerMBub0toExEfz6MZFyiaXzJT2TLXJSCzktAVJ0+RkF3qn+0dNfTCWfE+dv5eUdE72FPoc44LZgwvjH9LLW0Jw5EdmEw683HTx3estgxfMDVp+epFeML9qxP2P2svOM69GuemSzWJ3Ffkof/tmls4zFKbcdLFY1v06xjNjCJxnXo1y00XNC+YZ42IqyUPVPGh+Sbnp4q1/8mpsppt07nqenmcmjLLJxesmVtkL23w1Fx2QwuwAiuUQ3yG17nXbJK7Xu8w8WdGY88vhiL8p6Vz0ciew18Jf9oVMQU4908/YXguflXQuikXPI6+GS4GkfbbC2GCUaufHCPGvceJ9COydKZfa0uO8y98WbCRZOvOoRONSMd8FZ2BgJZ1LpLebYbZgnG+Wdz1e8losS6cus6pdsGY/2lrytKQwm2nrCVWRwF5TasEw33pPv1kwThI/FGbrpiZBLCHe4Ilf0rlQGT3RPJM3DfUHTZTmEfRbMEoeuxXmY+P8RvLnQlZuuqjuQ2DdfnS05K1NYMO2fkB+6j2Zh5WbLpG3YdqZlXRuaFLxKPWG2Uw3X80VU51HQJIL/HEWYC+IaOdkef3Fk5WbLvZPNysaK+lcIkhoaedrpbI6o3kUhXER7ZzcvbgXBHs+trmvmp0mBx0r3zD/2kzV7ua8YuWmiwpLBTZsT5USNl7euQVpYr4gtPd0Un4AT1huOVTaVzSVpLx3SvzNFoSyaJ7CbOv3s/5PMGGnBnHZiW2/EsIWPWaliUtmyltnaW+vIXcIfp3iXbX01IvZLqzfbJ8ptLIvfMaEyVNgviDsEtK4FrpgprOUTS7e0+bsrFx3Z5OfBWmeastKOic/2me5pnDCIGF9nEfQj5V0Ll635l0JuNaSClLzRzRWmrhkQbZ2Vpq4qMmIwEwslf8tWRAv2ea6KWGvTBiS7KZmMLaZAj7Z9l9Yta+1khTkCsyn0GrShZYkHwkM5m8fc7Zz3QTmU9ASMykKgwl4wcA2q/kUBgF/v7ZNqSraOaq5E1izBek9KUwQmN29VbSz0Jg/7B/jhvmPziRiJrDhP8pJJ2uF2YIMr0lB7v0L62Zscx0tkRA6Ssy4agw/4IsWmB8Z8cQjhkCB7bFx8lwoMFPiFVouSNviUtK5yMAgCYXZ8sJIehzQUWLGdRPR/O7pCfNs4TnwOgvDPCOuWPKxgRtmVV1sMaUGXBIClmgkD7AxH77A7CZXNrlk62ELkpaYSQF4GeMeG9i6zYxEgiRiZj86vS/PbON8d6ajMT3X2fNzus2VutuTrUnXesFcQjQlXiptsdH3a3NLr76wBy0OFWa3JWWMbQLzXaB9suqoPYX1fN3mPjLiYkcUTwJz6aWZ5EopzC5V1fVSgtFg3jBzK6roelleRKrfsZG7Y1WZY4O6D4GZ95Fz09ER4+LKkEsIuTVYd8HaVeMpMFsQJZ2Tt4/1zXHDzFxppeVb78ErVm66KJ2VDholblp1HriKdNS1cVOCWYmHyJP2F2bGz8tNF0uIF6cvWMZ+IzDzs5qYBIlY8l43zc0TF/txKS+Y3SGt1fycegY4K5ucZllz+6qP3a59/Q2kM/3AXMinhDMumI8tl5C67ZCXmy48C08ozBakt6SBHR1FYXywyc1a+J6pS0jPnkjoaDvOTZR49HInMJ/CcH6k9S/gB2aCJOH0iKqIjibmCwZJbFBgfmRGflseUakGmddGB3cTv2xyASsaHdxNrGxyUdsjOmNcShMnfn17zMELZjdSA0pKpeggZeKGNd+F5qZ7w5EUWdPRnZxfYrcgsY0keOUwn0IHHDes+Y9yLuTdFWVL25MpzPZUtHN8Wz45Zia9+nQeVHvRGeNqyuseOgJH5KdpF7MgQERHo3Bu6jvHmzX2FCSxLWrwRAfRPTflhAnCdCQhHf/R4R39apv1glW7kbTELKCwu2C5W/HATMjVxQ7KVOmM/Lz8b9mPmuOp/G9RlICOojBW/reIVpqOfuILNpPkMYX52DhhEqCDmp67aufgRUBgdvcqsVusT3f+24KNfN38xZNf/rd43dAvLuV/i/x6khKzd916zdpW0lGJxsr/lvyov1EuWBZpFJgvSHVawk6IN8y2vtes7kNhNtP6h1hO11ldPfFYUW6jsbeRL8g2GpXYLUo5oIOqaMEoNTCO+FvfzLFX8wI6Mv2eeyO/HDwPn5X/LQpv0hmm6x0SlgOBmT7tm/59qaJr69ne2haM8gXx50JWmrj4OO8G66w0cbF23olt3EfWPpsO4vGnpj5d3s3zs2CccEgKzAKSSuwWz/SB2dc06h66sUdgTfnfInZ9OiNmyv+WLIh33lww8muQBmIGU0883PqdscbK/6ZMAqWeW88HazcrsVtEDMJnKEyJ3SLPSGBgMO3hEvTbZSkbNCGfPSmLvmAjSeETmN9vcyaRRoENHxv9NTazkbqSvQSJu3wQj7MSu8m61VoK3TAbGzk/Ekju/gWzc6pKPCgP4aOBHXfihI6bj7JBVsY2qYYYrZ+VGnyG6Tr3xJQSGPjXIIn8sKTw2WZp2nnA8Cyw5j/KCbfJB6ZUbLKnULHMC2aX6ig9YUXjg1eKlbEtSgjkI+mOlYpNHg6o1vNtV2B7bJw8HCjMxiav2MnyDr+ix3aKr2RshdkUKiZlNXxwp7NyrEVRKT5jg0PVrmas4c+PmlWjHGuJIO0Xz9F68pQpMPOzRsOkeJOF88qWt2UdiBRmY5MAeFTtJTCze0cfyaOtwJrDZpK2xGfcUjnWhhKlQv2B2RRUUYqul2z7C2byNkYSoeUjIXDBMAmF8ZEQyGNQYvfywRK/YJ4QiBWxXzAzCQbUfBdO2Eh8GYXZj4I3/oPGXC6Yr5typwcpLgqzBVGi1FgsnWiLlTwtYtASmLkVSp6W/Ojc0otOE7dQvaUwNxrnMli/Qu41nqysaMm6kVsOQzRglCEpMBdyZUWTGqjaxg0zRTlmZuYpDA2WpYzyUX/Kg5yvhqnjvGH2o+IUR6ndF6wnjRUEBg7LKkZZwpt2FqROPHrF5jMKquRpEcWTwmwXlFAlVru8byT2KOjyCUq/YKYoB2OSTy4w1zI8E6ZigbkGZEpsS4GBT4HT5d09Rlk51mSznlzFcsOGwXpCpSsws0OUY00k5GnZcMO6f42SKjk+o6Cwq84v0jmB2R0CtSaxaIV1g7XE8VQYGmwkqWh8sHuxUrHFtuVOVmTlWIuebwRm0TyonDBo8cEV9lAiJ94HS+jVvtZGUuOpMJtpm0mElg8+LlbytFjeHph9TbRzfE53QS5Dzzpe8RkFhV1idiVX8FEby0rFFgX9BObrptzpQSoaSxTUxLJzkrgrMHOgYLdTud7E+QxIKhVbsiDOebVgYGPD5YmUC7Z/dFq/tj4rtAtm4c2XY010/TK5+IL5ukFNKqoumCgj+dE+Yd4wmylk6fp8psnB7mzyu27OEr9gWVNCPujfWenOpuaplq/dW/fzNGgydhBT5TMKCvOPa/CEddtTkrqCC2ZTEO2c7IK3ImVlRUun4JfDzFJt+Wj3yS8rWqh2Txi1JImdJaZqekH5yWVPqWC9YbYgBPkVvY1GUBYXcVImV75gfuq5JjyNF2wk2SYKMwlhLzFbIn5NYRuNIGo3EfLpQWZMy7j4aILJWP6YglOs80tQFjyRKAwNBk728rQxu2DDxzaTRw2BmSApQZn4zsw07ylYPASVA1w88VKu40wu5Fgx4W7ig4l9wcgEaR2s61J1SlhW5rGo6JXPmCq2rKeGwHxBWh5HesYPBsuevfjgMWPUBK14T52JnbF7jypu41JtzmO2YP2vsZlbgR2TrissoddisJk8Pn5hoySsQXz0o2Tc1dM/R2b3o2TlMYvlrXl5COPwO6R24p8fNSEfkIpl24aZ0p1F/CEsjSZN3iA/p20bP6jeruh64O+l+vSjNEGClhA18NEakpUVLVm3thcEMPUBn7JoE3LImGMFZtoZd/eQZTN+nbv1i/Zer6xoWuhH83vht/22i1mRdS9nvqWyogVvRgqzCx/VKf6dqcJcyHce1zeX4IHtsDBOf6ga0tb6CzNl9LKiidrt9dD1D2yHXpUVLciLVphf0ZT0B3xhtrxUY89IYcO/tpN5ntvhgvkVLfo0iEo9sL5nSsnD6Asz6RVvN0hxeWF2k3ONsyYU5pcDJza5wlx9aHFT9qNmh+Du2f2lbn5g2zxG5vilWGGWoKUca0HGmsJMyGfpcZH1A9vVEMqKlizICaOYV0ph5sYqK5p0AG91dL5haLBuflZ7XjUumL1AKSta4PI8sG2/Kd1ZkLb0wmxBKudCvu03pTsLoisvrBkMciFHF/J5eJSf7KYHtg0zJSgLOqcrzF7HpuZFxwtywkYuIdN9GSUok68t9dW+YyN3FefuxvV7FvZL8ewUP2UqzI6zEpQFprvCXN5Gy9eNtoRkbbYe2DZ+lHlMlvdxzeoFs8thjpkvLx9j41gDvjD70czxVJj5gMo8FkRXFuyISimlWEDdrDA/WfLMGlRDKMyMRuUKCzjWHpgzoLJyhQWdhRVmul65wuRHH8MbbpgtCCYtSxTmYpmxkbwwnwLbng6ojBfM1K5Sisk1uE7EV8iP/Lc5e1we8sDaPqcT0j19ijf9R2cO23WUc3LcqEhhZoK+zGO/hAMKM5t8Zk27FGbZJso8FjSafGH+NbCklF4GfxdkvypOmulZ2MTjPLnEvrPCzHJQrrBELHesRknAAkqKF2aCxN495OHGhwtmM6VS4w65DwzcwKCStD1SmIUQqfS42+ANw3wXwDdLucKSXXCi1AWjfOudKJWVKyzIc1CYaUDlCks2a8cclAQsmcL0xyAlAUt+1KlNmVrL77cdc6DmVecdof3AbKYS7w0SZhQ2fGyejL3cz69tWfd7FvUaM/O8MPtR9XblJWV0wgvmM+3+nrXuo69Nvru/sXKFBYltCvOZjhK3hlSY76nScceCtBO0aPQ4DfiB8Za3MeJ0rxfGBvPkinUs+P6aXQ7KPBbk/Lww/9F9FqQV3Bdm1yANihtSKMySFZWgLHiXWbBW9ky1V+Zv7orCzLZUgrIghU9hpp2VeSx421WYXVwECduSwiy6QuAS8pDejxtmX9uEn09t4D02U5RKUBbkYLww21Mc6S48OWZ2TjE/gE/MwWGUCtIDs5ki58u7lTjNEhOlPrCdtkSzpxf+gpk1SBPTA/iEJkxC/nCxW9s3uej6ZOvbXl5K2FkfWN8LspOxf6fQ3R1T5rHIuasSwTDppUzeBGZRqZd5LLBUBWaJlMQ1CU3UM5tOCcqC5P8H5nz4C9ZjMoQXZlvPu1Wf1Jt9YWY5kOZxyY8SHZWPCvNd4Jl4H1WiK+8UlO5MvsZjnheXwIbDWvw8fcOSvEGF2dh4k5Y8TX6+69bddFceM9nT2ibiBbMogfKY6et/7afFVQ9uuiXYCa/7C0ODJb0hXpiNrfaY+k9hJpYsdkiyCztswvI8nXxtuDJS8rREQjb5hrKiBekQCrP7TVnRootLYKZ2WYLzibztEgwWcyXgen1hJiG95Efm/+/r3JJsB0EoOqJbFcHn/Cd2E3YC6IH+7VqdHJX4QNhYKBp0zJKWWgrG4haHTwPTDkHwWHB2PrCZG7nDapKGD0ztrSal+oBp92KDIa5Xugod2BeZAOWxIPsG2OfNWy1zwhQJRVNMP+dR62HkXcNvICkWnWWKk7BbS871wdUSsG9LsNqINROAWROS8MIX09+2kuWjiFfqXWUgKZYMveXtQisskC8AVhSb8RUJMB16ZFT9Bn682GdIg3N7G2YhI7nbBfbteyECFgQrPpjt8NeY+XdqO/w1S/5Suy5csohDwu7isU7sa6m40yP/m2DfVgoiYDJY9/RFZxN0lZnZbUXxoWgLGuC/Cbkv9lkvKm/+VmR+MAtFW6k7XbDviA1JsUDuDJj22xrJxqx4/9uCO/33NhbYu10p13WpEMbkMcfJVeVqfP14c48ruinXUlsqqpD8cEll0Jdbyq30m7ZAs5uDwkloTham9XBqnSTO3Z2z9pakbPvLaXvLiAPhHq64fsHK+hvs8nLaL5TU1AVHxlFqLQ83lGtxzBy4d7fxcCO+IX85fR5WYbmXX33fBluQ2MMlKrfgzP4Q/yURW2P1H077j7NrtSIuSh1fWdfjb9IE5h5Ob93HLHwd3DuvPFxSEu6HW7k9q8zKzeEG4DdCDVxV+8MFfdwv7L4PJGmH64p5UR+uxgUGX077BX6G2P74W1lurmkFoHvWaPt763eh+3Bqp9xaObliXPvsip7yMyendtVGOoNvXM/cxsWVmHi4kn/n1Y2HBKsF8SjgbN6QaLWgwvbDNdde2Q8k34fWsbo5OdUH0SHgqtoVcqxju2rfAvhwNZ+f23c+fTgVTWit895edao+3PzG7Qld7Adn9pfJm4Czfp6cj1v/zoEPl7lpixOBe7iW3NoLZ+2Q6PMgTOTltF9mUkkSnM3P6Y38wVlZ7lY7ne2weXy1/Psdrv9weA+c4UW8tToesj+ILnqF0+8I4meRZxrcVK7k84HmKTxcjYXIX24oN/J5bdo8BGWzQEfo4bRExcNx3o5l3yW0zQI5mZfTdsi1uxT3rG0d8+Sy+RmyZcl3tGy9LHTl9ry+aPSHyy4li8vnfTiKg4FeTttBujltRIeduv0flNDieehxBZNyLR3fh1N7Ie2/9VxjHZzZC610POiydRWiaUGJ5ZfTfua8X3ZOy+o9gh7n79P90KubFtrp49RWu7K4vD0E+OW0vTW3Uyq2rhar2P1jB0/0m/YzdMd/A0vB6f4ZqmhB8XdwTce3UW4H6mV+uHydeQZXx83Sx/Z8OnA2D1m1sN92sJs3+hVlOJV/l/hfrf9sPfftUE77pbeoStnH2TwEl3/2XrMrqyIaPc/mAwSgn/0CrrjfBzWU81wGjlx7Tei7t1no5Oy9K0rnU07ntam3qSSn752z9saKKAFXI0X7j7P5D4plZ/jwx9n8N2dUiQwcu/lqhrWyPo7Vnld4kftx9v2KTyB5b7XzTFlhcDC45r6jVaPjfsCNKKUFXP8uc+8PO45uV64oR1FA08eVoVyL5jXlpnLhPPlxOt+Tha7/9ouWoXi4UHPj43RdoKI15Oq4Jh9cNW5E/hJww743KiuKE/440n6mMBhXOVJOr6bvKb39cNovcYFR5bQdEDs7nXQfp/v7V+0s7ufp7ADrb9yOafM4hMx+FC4+TvfZBNXSM59VOR1fOZ//XNl/nPotyCqI/M4H087n0Dz7iT1XTttRwyvvj9PvnGroWlVO22v39v7yFtyyeYjqysd32XkBwmfJ+G4c5+1drr2yTsu4DSLik9PvvLWoFuPHVXtvGNL+cbqPgEjaj8NWOe3nHlavCThOvyPvn4ROWmz3xa3TJOfzn8qCymm/9JXOa0XFoW9ulNSuilv3yZRM5+R9PvV+zFcs7Qyy+zj7znGOPyOywBU7H9EYUWU75XTcxowCDz/OtXdFmSMfp+d4mnpuvLGjn91+EgJsP+Hhyun3hnS201+snPbzzL9L70+kOfN+Jre+rStdF6x468OV6Mbr43T/Ahm2xJ41jeDhelRRWjm1+zWiuFJwbO1l2R/8FNn+OLUDvii3K7dvh8jaj+Lnx5E9L6yUohwrl88vVq/24VbkjwBXXXtxH3DGxX+cji8k1JJxU2WYh+vRfbxy9rwZhY5+nNoL5NF+UrzBNfNzMfYH4Tr9+BObcv0bj9WJr4NTvygU0hJ7abbOMIcqlh9n7WCN72jXbOfzbNy4pvvOnWvRNT8453eE/tlPDMLH6fmXTdi8yyXHzuk5HkJp8XpUVO7k4Sy3cl77frLoXfTD9eiiXDltb51RTjW44b63Fop5K6f2Z+v+73w6bB6HwNnPvcbH6Xr+KpzF3++0fTEj9j7u52nrIDTOfu7zPk7XN4icJf23bB/LkCWPv/Nl6wxbfvjvd+n8idA5S/plue9N4uh+Irg+TvcbUDpjtLdd27hZCiW6IvMz0OXml3ml+8nHf6Xjhrj5M8zo48zu42xy5fQ7snN8lfiDg7PfF1ZnAVfMzwpdNOnne/d5jZPTfl5hnbiPs36xStu/7XD+MEij/YT7gSPzN7Fkt8V+Gs9VnLtPRd2PU7uvV0n9L8Tmv39V1GI7cPd09WpJv5CIANrzRhRz9HHueZlfhcQvZVxYQEi5b9xqLHT6cbrfqHGl74/T82CVdVru8/ooq52cjof4+X/y8sH58UB1krNK2sfpPFQp8+uRi198uDBIEBzbfFWpRiHEH6fzaaWR97O7161yjk/6me37rXKOT/q52jxZ7Z79t5+rzZMVhUDFXtrlvw/hdF6DStvPvcHH6b641iuZX06uRIJY4Jqz+/pHe5uz+xqqsiqndlV7si85uZHsn8nVn324ldup89fVFgqnKafPaxoeSc+G7eCKcTXvl+6+t9bzfnF+OOi//cizfFy1964ojeTj9NwDobgfSTzldHw7R9kr4IatM9CAS9o73O/rI8q+AufuOSvKisX94u4voRY3oCXB3E5O2yH7jZ967B+n63QdmmTR+9V/OHvejMQ6P073p68UXOC3IFdY9eHUXmatZRuPZzJQu5d1P35eucyvDP02+X2jcr8OzsZjUf5eF1dVrXLYU+W6nZzOz0sFpPto4zo4+33Iaj+zLQJuqQThqj/P03WmIcEu/M4ff8lULtT+BUe2XjYUCzmLSClXleuR1ubHkf2+mdxDkBPgujlk2cm+rq+5zbvFrW8QaUvGl22dgUrbT+2nj2PjsnsI4dTP36wCyXGPI5z6SxqVdN2yRNGH48RvRuJnuJSr6ff2cDoeCIaP+6Xad974Sucrk+J6OEruSchVJHi4+iV49jWuk9P1vHFYTOXjdP5r3JNzqHC6DjbO95PPeV/tr5bEryec2V/9ox3d2VXtUbzFx1k/yzod+cNIztP6veF8LqmZksm7c64des/eBvV6cNaOpgm3vYx9f+DjeFpr6bpquvgPN3J7mW58+5Xb8zT/UOsl3U+aPtPDqZj2bGWcnMaXNITRB35M2s7TUIOL/GEnN6NU2Y9z712R2Ldw5O4NoBv3kyCo3FKOU7syhfyHy+2UXFxzi+t4K6ff0Qgznj6uGqfxa9xpnL9P98/NSnn7Ku7K6e+zemRe4xpcsXtJp0Z3+K/IpUQ+XE33B+TXt2lxlpP3+eU5d6udzpWc98lJLN0chNXP0r7KaTvgl4/7xZ3PIV33UxDr42z9hf8+e57uwyBeJ/1yH9X998ui+W+/L/MTskt6LFc3P4OPb1JuKac1tspo3n/ATt/p4UbyXbJLaHy4lXxH4PS9pST+MHaS/g9XE/8zb/ElvWTrKjh9L+LwAn8Ou5TAh+MoUUe5qVyL4nLBVbMXKNRFdsrbeRoSdT9qSsrpeKR+eXYJfw9n7ZjT70uE0++yc4vi0T+u6u/jmfdftXWw80rmDd7iZKBn91OzQTl9nvjboX0u0peec/HU3WqO3P9y2JXbv/Q6c3tx+xfIy0n8c2Fe7eDUr/IKx8Xj4eKzoRz3U/Xw43R/0JH+forfK2fPW7n9uTgeaMz9yPUqp8/rnL/XxdP03nM77XaP/crMBfMub+d46MxF8ym7pL2bG5o30dqc5eB0/eiIlz/j1gOu6rlbtAR3zr6PEZY9VU77b8zcDtx9Srf1927tVXKuJPc44LRfpq5v926o/zxPxw3n+GA/zk6W/uFGPv9N86913J/H9jctnquvK7n3E87sapXE7wNO7XnVxO/NW5xMXyPZNwmn+zWo2CXvXbZ+jKskcQXC6e8bf62ry77fcY1INVo4K175cDMdN58nN4re95TW2zi5rlxN4jZ587+MMtLvzftVXpk68Ts+AbcHp3Ffg0o6v5RidjWIE/8uOG0vZfG7wun4DupJvAU7jfSHm1GenHLaDi55/5F7L3NyjyOc2j1U7aJ7OnZlIB9O/T69t36+t9nzNF55tkq7XTk/zbC49V+7Yls/IFknzxuj7fOVVYx8uOxeTTiz+6rjcf+8unPV1nPI0SX9XO2eZLQr8Q+x+EF03FDPO/CbCafrAhTpongL4dx7R6Tp/XHqZxiyTifv7ebHhCidZH5TvebJWb90SuJ8hbPvvP/xfbi8rCHreRRnCc6et6L8UHDD8mygTJd8RxvHkd7Ax1k7RkviuIVTf90YPYn7581fAhG7KK6et3ymV8Uu8OsJZ/PGLJGs/8fpuXtMyu3K+dvH/KNfXJ7SmD3SiFROx1fW84o81znHwek+B1p2kZ9aOLNnKLyH/ezjBUZc0OzjmnGc9ovVCny4no4HuXjHsbL7KN7yZ8bS/EZ6ZAoPTr/zV0fv1K/5OL0Hg0Je0i/uPmDK/uAnXxyc89+/UnpBXJVwOp9CJC8eN3J+7ynn85/8y5urct7/7ABqetF8BU7bIX7+n7wdcMXseVqZlWN9E07HbcJ/H/hBwH32N81/f4yvcHo+n7KPiNaF6qSkH65G+bofp/FXkOiL/BZ18zNAfC99r+4TJ19JHKNwur+f4udPxoNd/9l5/z7ue/+9cOqvg05fMm4uvmTySNZzcNov9Ur8u8LpvAENvsj/J1wzrkb62eCcX2VaOZVjPRKuGLcS/1V1tfpurpl/6FrXOjgb31byfm7u9zXO+8/du7wae0GctHC6v4LIXrTOgLP3ap7Xk65x/j6bryCCG9zHV6ce9HCc919332Xvif+vbvk9kNBLxs3tS6Ch91Pv4ON03U/U8cAN951Dgf7U+lJOf1/qlxfO7GCEBWI/Ts9Rc175+E4750H7TtrRLqJ6cGYvs+b9N913CZG84P63yv2+zi9z5PPVcv2Hc3wQH1G3fBco2yX9t9y6Kuf4ZDyW7cPmysejXBZ/BQ282F58nsNcWXy2cHq/MNdK4niqE4kuF2TwfiTklWvK1STvqW66KetSv0W/aF4n930fy/LjfR4uOLe+QZUuaQfZ/uoVkjslGj+O7L0jbwfZ+rHgFwjyJuqW57Disqbg2M5HC+v+WeTn43Rft2Td/9HtUW4p13M7cOvbK2IX2v3D2fM0752oLD44XQehdhf5keoWzwC5ux/9EnAu/mDFxVKVs/f2SANXOVJuJHFuddNhgTJeMh7V5vtlSr5erPPj9By1apY3W7d8iCX7A7EXXqvMk7P3trwd7nwOFb0ozqhuOiwL8Xrx+Lp4vWX6+Ed+BTj9jlCFVc5vk47xcP57KOlF/pe65UMs3C8EcZvVqWA/3IrKLyun/dcpt9Pu5iGUYj2FYsENZ1fij5B41vtrKu3g7PuFP0LGrdKoB6dx16uHuskfx/b7VhIfcXDjSvJ7wOl7Byf+5+p0rh+uJvkp1dXgeriW3JPULb8CIn0/FYU/Tu8hoNKX2KnLw4D+3o/SoHL2vJbbwXLz0JyRKvbH6boKbb2K+4Cx7+8fTvtv1fTc+HDaf6vn/bdcvyydn3leXA7u23c+wnR5P1s+7CMMlsQPVYkbYeV6aldWkOvhVuJHBzc+rlzpucLFlzwCK4m/WLjvXrdAD0/a2+bcvw+XJ1JePbzAr1y93+cRBEjthbQGx8NR3n+2D3sSvJN4M+Hce1tq9w9n7x15e4vuS57EyiQ+sYqfRsdX1vOEY9d/iNc7K9DfXJN8jalc/Tga0+83mvg3mnJ6H/BUtCsnZ8/ryXgIx2oHvCLdHnDk7K9eyX1K8/obT+D/146nFtI6ODau5u+1e4MnQPv5joQr8+g/O3c/AcbJ+tF83P8TMPo9b7S1+OBs3OQcP5BvdfX9eV33GwU6d0k7uhu3pjXJe1t+nyNcM07zP0Yj3vtv6HnwCYTKf99wdtpWpP/3cazjK+u+vHc9XvCDs++ja79wX9duV3aulZ8Uz/fN60cU6Oulz7P+61leTHO1yUt59fUQhzKuH07HbZS8X6azg5Gdo4Rr2n9Y98+azMrZe9u3j61jHnawXHuHjm+jUa+Dq2r34meI8vKbK7j0cJS+t5iOV4FeX3TuEc5+39Txvb/KNk9O24sq8Kde38exvTfTKzi5mX4fxXSUngN1Or5OJ+E50EQ6fMqpXYk/4qcQrnJqB7LfEPu7l6PKJ6f9gjyCYH1rXp/1WZBSuy9ufYMOX5QX07yfoUCHL/7eiulLFejwxfPVw5FynOTvN++PKNDhi+K9m78XL6WE9dk+7jt/FOjryXsb92M8WP2TBfp6ka6VcGScVsxuo5V6ctpe0vzpe6u/zwfF/O2l8JXbFZs9F/Hfx/Ou0xcohfP1o5if+tGYS+c/q9V9c7KeR+ey5op1P1xJ9vfC6bpaas2/D62V+HD9s4PZFtWD03UG+nXRfrz5/IAC/booD6h5/dNSrCJ6b5X377Krf6OUNK9NON0PQZdOxuPejbd+cKx2gHU1ng/cel5svfyd14b7fV3znu7pgMbBWT+j7pzcn5cx2sFV7T/o18XzgVv3yyj5/DycXUkcQBRX0OQ+Xvtv6Pnjbnr54ex5I/HXndzK+9nO0wU6d9LeLsGUO9f0O59a5/upA7pzy81/ck5O+m+5eW32xK/XREdT+8X06474kubqPd/c0uKZg7jOk9PnLdVLG3Jpt3Os44u49VOXUzltx1qJn0u4L16qkOnM+sJVH6frEXTpRDeg1lXPflH7gy6d7F+e8OIfjpWbkV44OHe+pCvLnwb39R8VysfDrYPQr0OpyntiKwen8ziVFlXq+jj1M1CZ+fiyfUfQr5Nxe9x66+B0fiEy/YhVrvN5en6DLl3Ffrft+1iX51CgS/eja6qc2gGNvJ9NB6hAlw6Voq/idYW6xAFov6TnaeH0+yBuyT62e93Lm5tRWeyP0++S4M+O30vuvZUTv6NwOu8S/NTBeV84PQ9SnUncSN/O3a+OXLD/A6fjhvvpsyzMx+n+hZAHLnHI3Oc+HqajdHMrqvD9cfY8xLkF54/uagc93B/9V+3cQ73m/dLc95bquHZ/f14I58b49zXbX9HgqIoMONPlLNBpS+zZ+Q+gv/ZTj+DjSPtlav/NUfnkdH6Grlrkp+5y3lf7k3NeFC8vnPoJaYZVTD5O91fQVfup3Ahu2rkMumrRPc7JcT6+bp0m6LpIO2Zde78s9/2m8d7C6XwPvbQo/lQ4Xc9Z4sOkX+oTSHFyXTmKShh/XLPn1STesfs8+gJdtegc0H2dlfLqqgX3q8K59q5v3Pqo9YfT58l5MFrfhNNzAFue15EvBE7bW2oS7929HmNx+mtHfoVwagdcVNf0KSdynZyOB1ESV9DlfF6Va0mcR/fxAgX6a2J/ow5uB8fGrURnDJz2s6xvkS6EcGZ/ppd26H50V1f64TTutfKTvOs5dz7neiX5g8LpeRo6aFFem3DWL7K+STvur6P8cDputSfnqO7ru9xEpgsrHBs3k/tfcNrPyNsO7ukOrpXcDtz+ilt2rwZO+7ll90J98zMw4seDuHDhdN169deCuPAu9/tq93IOjeLDur/fL9Bpi+KL++aP4F7TebJUNx/0nujC9s1vwX0m9+Jd/BHaf8jbjsfX4gBuruT9bHmBN6f175aILu6c2dXgJA9XOF0vebQkPqJLHIBxM++X7t+rfpAlyegHp+2dGidzf777evTE8+t7Jyf5iF3u7fW9s+ffm7tf4Kn5yfesQXRw1s9zJfHt4LQdqLcaxIMIZ+1dNYmDEs7myZXpwnbxH3x2/+q5nXWslZvKcb5Ou/sK6LQl4+buIaC/Fu8ni7uHgK5aFGcJbihXovop4Cw/oEBXLfnOl81D0FWL8npPbqbnioez9658fC1P7p5ZKLWr57Cl7yVO91ePX4WV68m5G5yOB60kzq1v/pcalyX9ON2/VNZ6CW3V63ye2QHXJH6tu7rWD5fp+3S5Z9d+lnU/0vfurrL147a90nmNLN6xQH8taa/bl1SL5zri//p2Hw9dNRm31tv+/ZLbb1TLB2v39EEHp/sN6KDF3zmRs7/W0u+ItPbvw/X0+yDLfyvQN4vynoboOKi9wF981mdSTn8fqpTKvNaLPx8JZ+1AXJXMQxf1kXM98YcNX8fk5maiUzm8foS4FuI8quH1HQv00pLnufso6KBJv9yzXzufZ3Y/arKuDvG/6O8bPe9n53+pyO+W/e6c3s8vnJ4X6rwSfa7h9SJLTdffIX4V7ReL9z7i74evT1Kgvxbtx4fPr7i5ntyXDa8DWaC/FvlVhteZKHWVJK5FOOtn1DkL7lOGKxn9cDXJnxlej6LUNXI7reYHhv5apB8B7huPdmX5AUPiRi7lOO8Xq+9XoKsW3W8Nn69xcyvZNw2fh1Fa+aOfXRwKdNWi+4/hdSYKdNWiOCjhmr23Jfu/sfmvmtzDJr/PxbU0uvLxsPjTAv21ZDy6rZevrlqwHg2vM3FzLcmjH5LXYe+duV0N9/tY78HuXROVk9N+Rnx23H/uvgz6a1EeLriuXE/y7cFpe6GnGsQ3DV+35dFU/uzvuZMYJ6ftqJlOtHBm91Xbezdpne/VfVMzffRfO512boSeWxT3MDa/HnTaIh3wscXTNNNRP/KUDq5dSbzU8PkuN8fJfY9wuk63VhO/wPB1Vgr03KI8m5MbyT3YEL+e2qnEfUXxPuB03LrGuTG36+R0X9fkHB/3SzGd8gKdtthOvT8R+mtiB0/ZqivlRkn8SGPzJ0JXLdJ3FM7mSdNrOc4pw9eBvrmV6JQPiR9S+5slHV+ng3FznM5DpbjxmD1vh+UnF+ibxeuM9ydC30zGt8rhZuf0vN9SffThdUgLdMui+4rh67EU6JbF9lwsb7ZAtyyKCxo+r6hAtyyKLxmbX69fnNw7D69XWqBvFsWLDl/vpEDfLMqLHj5fqHSLu/61A7b7qF4oiR8aPh/n5loSD3dy4xsPJqonp/u1Xv6YD6p9572sJN9ZOGtHqns+fP3kAr00+X2jzHq2V9fBjvU8uD8avi5yga5apK8sHNvzRrq/d/k9pSMvS+IF7m32Ojj7fYjjDvx/Y4szenXV5L7n3u70kxvKta+fy2x1t/tu9/bQVYv3V073o7x6adIvox/2t3EluccWTs/JvWZ+M+Gsn5FnHfhPhdPzG3TVIl37If5EtRdZfyP907H5CaG/ltiL1Vm+OfXbcllrnZz2M9ZpOYf26+oHp/vxLusv/GaT9/1pcfeh0GmL7g2Gr9t8z7glt1O3T+y95nZqurA3p9/HfQY6xmM6O5B1OrEr0/Eqr/5acO88Nj9mH1eSly+c+g869Myzdui+vcv5PLHn5cZX1ulIT1U4Gzc5n0fxB8PrvZZu8c9H/NDY/IR9tvT78H5C6KVJPzcRkdo59RP2udLzuY+/enXQwv7z8VLQQUN8jizunituXV090Y8Yvv5veXXQ5Hmj7/uI56P81t9xXcl9snBkXEm/c7I815ujZN85RUdkKMdJnubc4n3G1ZJ8e3D2vBnVhf84tudleTHT65Xev4yi+vHgyMb31V+T8++a/nubW7wP9NekvSjm6DnTo71X6CuJYwSn7UW9sbi9bp8ziBK9G+Hs98k6HcVZTl9PpEBXLTovTK+/cXMrH7dq/rDBlOyLp9fpKNBLi+q+Tq9rWqCXBvu7D8B7O5p9R4Nncr8gnM5/g1eiwyycvRfnafl9a/A4OX2enKeln0u9qB6c7kuGrOdJPzc7/46a+bPnFj806kz8mHPLUxpYp4O8Y3DajqbxL/fWg8736vkDOm2RLsSUfCbjNN+Kr1Lo4HQfMdpM4lWm19ssA375QM9ybn4L6LQl7bX6sDen7ehcxv5eFzc8LC/6yJ8RTtej0WduB8t9v30lOg7C2TwEndS4vcvZ86j5/Gf5teXVVct+n43v0HiLVQdt4+Z0Lwv00iJdK3D6+1A3PFgvhSvG9dQOfN7TwD12UE9ubn6QMVfa3uLyOaGrFukfCGfz1eIkLlw4vS8bqyZ5QNPrdxbopUXxUnPLj4IOWuQX3bkp637K6bwBHbSonsjc/BHQQYv81HOLb5pXpsd4cjPRy51ev/NeCrK8QOH0/PbqoMl9/FxrHw8X7z1LTeIdp6/bUmZal0w4st+n5y2Sog07p/uSWVa6/ha335hE+ffh4syhlxadf6fXYbm5nsRxzy2PauJ8Ls9bo/1wrNxK51Onr1KglxadA4TTfTF00KK611P8KmovVufs93tz8VIT9+xBnRVwai88En8TuO+7nJZvdeT3CKf+3Snn+HifuHM1qV8LTu0PuqtB3OHc/EjQS0vmtersStbz6Dw4fZ2am2uJDuT0ui43l8Xlzi2ea/Yrn5/dPd3slNtLc+3tWbweOP19pkvysw4+nLZX1ulkvnJxZNAti/IChbP5apT8O984Su6thLPvA3HrQb4VOHteT+J4pvivtP9Qd6TLe8s6ObM/xK8FeSLgdJ2ZJYljFE7PeXNmuhBz83NBBy2KLwan7Zg9uZcUTs8f0EuTeePxTVw5N5P6YHPLC5zwC8TzpOn5Fuivxefk4u5N56LEnz23+D/oryXzvdvfQ39N+rnUUvfvbZifeiK+Lp5fXH7jXJk+Azi1P7nfT+zPdHvEFZ/OV07XADpt0b2LcOovXpf6fajSMV+Zrl9ZEgcg9ry49vO9zZ638n2Ou/999dwkf1WSYz3n8iWh55bsr0wnsKxi/mcpLnJw+vvKzOcD0zMqq6x8fN39L3TaknXL+R2h0ybf231knud7dZ+zKKsbJJyetxa1JF5eOD0nQ6ctsSt3T7y4JP6/6etP3xzn6747v600Xk84s2ce+Xzv9B5eXbXYDlx+yqp/zKdWt6C8+mtBnrVwZqemw3LopkzxsxqXz/fkzmXQS4t0ioTTeRx6aWLP93ZtHw9yuhDQQYv3G09eqvZL09/Hrezj4epWFeigSb/cW999nSGrH3Bz+l3eqz7v7XD5Fa9eWhB3CE7Ho7e8X8jNa32k+7Anj1S/I9RNC+79puRpav8hXk/uP/r039uSeEJtx8h0cNcWJ/jqoAV+hiV+Vu2/0RL/pHDWz6MndfbWFie4UE89+H6X5HPq+M6S1EkSTs+Da2r9t3vJrlfOtSROZvk60GXNkf8+59+FrlpUp0E4Gzfos8b9x3a+XIjXC+oBCWfjtjgfN+e/h/5a2t5mv28k8ejg3vcS9NeiOntL/MpdOUr8ncvnhxJ02iI/MLimXM/t2e6xb24k+8Ql8YT2+1YSHyEc6XtLVhdg+XjCm+Pc7i1/9eYyHebl/co3N7988SniuTv3nRfuv5bvvXWxzwtcXv+ZLlmnk3bYOYCg0xbF55xcFucmHGk7aOV2YDoddLHef8x59ZMzO+A/+tl0pwn6a5Fe8/J1q+jiP8bD9DwI+msyHr1d7YfT7wP5efK8ey+zz892T3xzWXwxOP19NdMtW76O081l9Z2X91PTBZ1Uif+bY7aDI7UXWfejfNOTq9rPsxzzkOWTEPTSGtoxuB4cK4d6aHF7l5uHeuY3W+IvVnvBfXzYjp0bSb6LcNbernWl2+B5vvfb5xD0zWI7cH7lm6Nv3O5dBO+/r6i/naBbFsULLB8Pd3M9b6/liRB0y5L+K3reujmzFxGR3zmbd2dJ9A6X16si6JZF9dDA6fcm6zT6T5IJd67od456aHE7yM3PM6sHDk7tz/LalmxWd65q/yGvTeKMehvne6vaAe73gzyMJX5btb+letzPHUw9OP2Oiru33/1mwunvK/DzB/E+4Ox5Lam3KJyOL/TIJH6j8/ppx3f+oGJ56sd9ysGVKx/fjStJftSSuDn9fYWT+jPL569SKTWdJ118HZXSczt1+5JS/pgPqmsHUZKHu3x8HUHfLIqvE073Ea++WdwvVieToG8W5XkJZ3aA83SgBwrOnldz+2savysh7XE+OzjtF15JXZnl/Y706pvF9mx63FRqFu+4vM42Qd8MenP3pD5PTu2qznzcuvveJG4uyg8FN5Urn72svub++0yPm6CDltiB1c2g0lSniEWsZueKPW8kOjbL5/US9NKi+OLldcuo9EyfZnndMioWt37Evyxfn12kylL7s3wIgl5a5FcWzsZt/DEeU8+hBB20KF5veX8TvTpoQfzaEj+StmP0JA8SnLYDcfBBXJ9wpHYq67T0S5Ng6IPT72OsvL0Wr3efsSi3F7cPg16azBvMnbffR5a/cHNZXYXl9bMJemmRTio4/X1y/o37hS73HS1Ox+1ZFPT3rZruJ8ntc8pqif9+ed3pmxvpOv34fdSulsZt3m8tmz2T3dcSdNqC31cuyTf97I+uknNu/0fIe/89l4HTcyNdSTzrw5F/3ojrpL/c1w7Cvb3k591n0nJwRd9bKM43BaffL3TagjqtD8f2vZHl0/22l+07gp5bcN5/OXtvUqcQnNrfq+f2m/cETucXIo1ToDr5/H06v5Cs+8l73T6HsrqqLzeUG/H9ETg2LonfBaffB8n+INDPeTntF9kfBHk74HTdh+5bYgfV9Yucz5N2WF1QevXhfutegzO7gr/9Vz8RXFV7gT76r37ny+l7cW8ffx/N1kEyvZs9ru/lqnIr/466+95aiXUrwOk6Q63GOk8/XFPdQRG33Dmzv5boOr+c/r6udSjHLHydnNqf1THZ9ep/uJbbqdvXQUcuiFd5OW0HzvG/cbTgmo7voNzuu95bEfTmgvzpl9N2yP4g+T4sH5bIzue/7R223yXoqf7mFYHT8z7NKx+P4fpv/vF9DGf3U+Mnh4h4H5y9t3/f0T26197Pzh9Gc8S6jS+n38fUeKTJF/PB2XywSj6+0/XL4rg+2Mvp92H37Pu+E5zZ1UrqOfxwK9bDe7mvva8u3W992JebytV4//xyS7ke+4F/OLUriF/vnNo9lz/Wt2XjBh25QHcfnO4P2OLw9vi1l2vKjfw7cv5JpkT/+eW6chSfy8CpPTNpnuucXM736rwBXbrgXvfmnsba7xvxfe3Laf9ZfvweDwdO9znMV6wnDU7XmVe/7lc/++W0n7mlduXiXgn6dYEfBJz1S1af5OX098k6LfECfbR9f+XqChJ07uJ5zftPoXOXjEex8zT06+Qe4tHCWidn752p/T15wvq8lujzg9N5iK3eyeRVKOco3ce6egQEnbsgnvXltB2y7lfZx9Yx5sHp/o9bEj8EzuaDluhiv5yOb6d0vnf5yQSdu2R8N66n8/PDaXtlfxDEm4Gzfrb6pj/7bBcPfHPr6797ai394NRfBz28xA4sDoCgXxfEq7ycjseo6Trj/c88En04cLovYfFHBPFXD8fuOxpJ/sLL6e+bSX4ZOF2noXOX2IE757Hp7PycF1we+M2NdH1zdR+Is/sAcLpOs93b/84Hzt/Oi/N50p3zePU4juzhquvntfLv0vLPqYpfAPP96oc9V/Mr1z/O+y6++OZ6rJP1clM5rWM8+qjj5L72QucuPs88/vuqHGt88VjHuuXOg7X0WJ/w4Zqtl9CvC+4hXk6fRxT7RcFZvxCn56ida7Gexw834/tucOpndTp3v+ul5dHfx9WSr7/uHAo9PNFJKK238/fp+Rw6d8l4uHMo9OuCvNSXU3up+h3dU1I7OZ1Pq527f/Zhj19ex7f21P/i4ndvbqR+Fe+/r+2K7+leTtsr+W8ST93HOp433HfZWqzbA86+y5b7aR6/vD1vxfc9J9cpn9csP55qz/0CTpeTqtX92v2i4Oy77Ctfj1w8A/TmkvlvunljqJ4Wda7n88iel597XH78zSX1P8BZv4ye95/lx9/cVDu4Lv6Dy/2Erj4JQZcu0Ct4ObW/WfN2mI76zY1Yh+Xl9LtcV26ny32Xq+Tr9LJ9DvTmgnyNl9PxkPM06n6t1s/32jy0Rm73lrdINasbfnPkzlvQm4vthUy/iaA3F/vDyOIsCXpzQb7fy03l5l/v1fkFenOxv4RMH51a4fy9VoeDoCMX5BmC031OKz3/fRbfSa2sdNzI7ccbUeoXeDjtF1lXg/socHqeadCF/a0T93DuPgU6ckl7LX6SmtX53vVjS3nuXfQ82DjbHwin+9jG2TkKnLaXR+L3KaLLqfaHfHaxvyeg5uR03KrWzxv32aEcnO6voA8X6EyAs/GtLe8Xd36DnlvUz0Xuhez3rVgn5uRaUtcXnM5DrWX+MOFY22HnWp6N99/nzh+t9WR/VXydlZuz+r9Xn+fz1A/X+hXHQYHTdaZ1yvvF8hZvriXnX3DaL8hr+9VnAKf7zjauOF8SnK6r0H0L8k5eTn+frNPROli2+6OWnlfLdi/URkvOC0Xue7T/cH+OuqWd5snpeIxE7wGc+r3bvBI/f9nuhZrFrxUavR+c7oca9Gnifu6un3FejcfN7YvbSvSlwNm8tjgfD3ev0VZL9sVluw+AjlzSz8OtH4hfi78P03GgbufVwx9bvJ7lzVGsJwOO7Xmc94vzo0NvLmmH6SNRt/vu495ZuGrvnd/4zl7Gyakd9JLEgT6c83v3wnHe7Mvp7xM/evL7XDwI9OsC/SFwOk/20vPxWK69ZSX+ROH0++2UxG+83FRO7FTiaehqm704/UmC3lxQhxyctYMS/QhwzZ6X5C2+nP4+1nbcW622fZeu3ixBby7uv2L67QS9uSDeEZx+v9Cbi+4/itdnIOjIBTpP4JpxNa5f8XL6Xqz7yGOhtfcz2fkNenOBHvzLqf1BxzX8fh9O+7lZvN4anQ/O7L61dB/m/azQfQvyssDp/qX3JI/l4Swf5+b4m59n74f9uThV6MNF56Pi9QoIum/xfPD4zez3zXS/9nBqz0PzP+7d30UHp+ePLut0UB8bHBvHsT4hOI1rgT5cgx5A3dfLx8+l7R2J7uXLaT+PFettgtP1EvpwyXfk4ij6rHFdQXDNnjdyO7B89nsvd+Xja3nqN0exniA4m68Wx3WRwan/Hjpy0TleOJuvkOf1W1fwh1v6nV989LPLd4HuW5Dv8nJDuRrHi77cVC67RxRO9xEDddOCc3zxeeUE3TfxM9yz9A+n8XrQfYv8JUX8TU05jutzgtN74oF1NfBvCKfnqCHrahCPDk7n3VdHLvt9jpv5eCw7LwxZpzvqD/I1Ug51RnGPWLgfnM5D0JuL/HBl8zdBby7IIwBXjevfe+/VfG327PKOCXpzge4bOPWvDfF7x+sluftk6NIFeZovp3bALfHHgtN28EztlKy+Bo36x+9z97XQhwvqiIHTdWbUlreDnL3Uke7XnL4jjZbUBSgkfhB9XuNkfMnXaaVX903shZa/FxKuGJftc4TT/RB03y7RI3scqAen+yHouSXvZduvDei4yv3HKN5vIZz1s5y7o30Tyblb5xfozogfpNW5Ds6+o57k3YGz+Q/n7iCOEZzOp6Mm8Ru0nbvH6Il/TTizZ8Sbxf3cXHtxrxu3w8VjQh9O+q+24vJXwVk7Zs37z+W5DuR5xe+1ehgEPbfo/hyctndRrIvzcvr7oMMS7F+E0/099NyCulXg1O89LC78OK8KZ+Nm+ipPTss6uc9O51X+aq/Ok9Bzi+LcaItPhJ5btC8BZ8/rsa7Vw5m+MkH3LbErd88EPbco7hCc/j5ZzwO9enC67s+SzZMk8YT2vKSuGzhd3ybWy8CvQlse7nT+7P2+Qji1g4m6pYEfiSRu7lJu5PPBsnPZpCTf4OV0PPhK4s2E0+8XOm3R+YN8fQ2C/loybi5eb/JM4paE0/0u9Ne61EsYo9DBNeMo/d6c/iRBf03W6XZda52cPW9849EvmtfBqT9stiu5/yBf5+Lmkjx1cLovgf5atK8j8R+oXYmfOopHEo7teTPWZwWn/pzZ9dw4y0Xl4HTehU6b1He+pzg+f1+z53Fqzz6vF3puHXrwc9SDI3tvT+3l4ex5M65j8nI6vuNK/H+0xXNBp03aserc9xGujixBpy26jxLO2gE9lN/63S+n88uY+fiy6+d55f3i9hHQaQvqUrycvhdxVYE/QjhbZ6Cb8qvfCc7m3dljHf+HaxanAF21eF9SnF9+yr2z9PNTM2mcnM5/i9L5vjQ3v6yac92tW0v9dfU+K82T03ltzbi+2stpP6+Vt2PYPAm9tCB/9eWWckmdC3BqB9BBi+4Racu/XFeisw1O5wPopcXr28N94wG9tMSeh81/S9bzZL4ati95ddUC/x/JuXsql8W10JbfuMrI32v6XAT9teh8LpzaPfTXovtf2s61i7K4V+HU7lcabwaOlKvp+JKLa16ofy66Qo0aHRzZ71txPUNwNr5Wh+2nX8jNu9Bpi/JxeMtvXBJvFvnNhNPzOfTXojgylntxbQfO5+J/mZdfZ4TT73LxinWTH87dJ0PPLdDFAafn0IV9SbA/AKe/r3KsL//DtSQuF5z2n+Wz7/WZHo7deNQsj0A4syvc24seXrn8/Mdb3iL04SK/LW/3zqtxEkfL273zai1ZV9nXobw5vaer9zf1w+nzelKHHJzNG8hXk34efPRLdf0MHblfvSBwNh/0no+b6ere3EriN9jXLbhthJJzGTh9ntVh+7UD5x9fcn8O/b/F18nZvDuvZN7l7Ty9pvq9myRt7pzum6C/JuNGrXbOuZHbX3f9Mles5wHOvkvEucXtdffia5XcXly+H3TaknYM971Bpy2I6xPO7Hm1ZF0AZ++18/Si2k9OxwP1V+Efv/jkPj8XQ88tikNhf06+ufK9d3I9xsPOv/zquYkfk1drB/edj27uj/ZanXSG7lvyvdm9OEPPDeeKNRYfnL0X9/HxeCz9Pp6aFck5WbhvP8TQh4v7z+V53VyN9QrAffMQQx8uuqcT7rO/mxvJeZ/9ffdt6Zfm8a2rbXbv8qNujtL2luLaQX+0o6hfjy9K9NbBVXtvtm9in3/EF+7jQ3suFk/I0H0LdJnAkXE9rhcDjtWeOdFbB9fUXmpJ/IQseTGkXHYvyf58ydB9C3R6wdn3hvpvv3UtwVn/Ib492Cey18nnq1GShwZO39tqbve2TvPVsrgH4cwOcB8Q5Cmxr2fI0IdLxs3W6ScXK9YdBNe0X3qik/Vy2i+o1/ar+/twTf1wfKFeW3APy16HnqEj10VfYF5XOzjS50FfXuLRe2315PT3jZr4Rdnnk9zcH+PRXP8NrSN77+oO+zP/OEMfLrED05/kC/XZ4/Z21y+zJHkn7HWZbi7zW7DPE2HowyXfkeV/3Nz8q71V+8/i8H7nXdtHMHTkxJ7vt+77XXcvfnOa99RWb+XgSNuxaj5PDvcdrZ74LVjusXV8cQ8Rz6fmp+YLeWjx92b63hJ68o5vFzGnndP1slw1uf9guU82ruXvXfZ9FOjC/talAKd2X8y/setQ/XAzyV8VTtdp6NzBnu/t6fneplwpyT0d+7qHXAol+Ufg7Hmc5EULV3Q8sI8I/KzsdZS4lBHrcYP7znkMnbsoL5Dlvvubh6BzF9sVWR0ihs5d5G9in2/A0LkL9HxfTscN9WeC+2QWf4RxHOvCPhzrPQkXxAHgnFyvcnDWz5zFbwj3+Tu5cKabUuWe3X7fSvbPwtl7a1JvApzun0ulZNzAqR0g7y7Qp6mSR6C/T/YlQV2FhyNnz4gT/K2bBs7a0a7EP1R93D9DNy/Q4Xs4u9/n0rQdVZxKB2fvrYnfRzhdZ6CbJ+2t9+exDk7n3SL5AdE5GZz2n+xfonjvKv4SfZ7sS6LvQzhdF0pvybwhnHvvTPbt1fstuPSVnMvA6fiO7NwITu1K9i+BvuPDmf+ey+B8PExv6eZa3i/NtXfMJG5TOGvHLEn8X5X7feMoH7fuvo+p5w+evV8np9/lHLndm54RQzcvGd9u54+y/hiPYfv2Vzcv8JcIZ98H9hvxvDGcvSA/IFhnwOn4rpXMk3XzM9CV5WGAW8qVfL6ye3uGHp6M25ijnZzOzyT7jcQOLI+A6ZrJ/XT1+jkMPbxAvxPcd7/ATufu8CPVzQ8CXbooP0o43V9RGYm/5OAoyycB15UruV05/wtZXdrfeXeZPRNxEm9WvQ44Qw8Pebj38J3vtf6j7LxfRd/bnpfobb6ctWMm993CffE+DN28KA+j+jgAJtb5nia3H07bwZzkz9TNTwM9vNhOXT3ImxupvTxxBfb7Zjq+xa370M2L4llPrib5++CmciOJF6i+ziNTuxJ9x+p1xW+OU3supj/J0MOL7e/hWLn+5UWvMQ47cP4maivxJwpn9oJ8A8mHGK1t64fTTbk59RfPPvd12vt9yOrd3aeUfZ0ubl8Cnbto/1w3/xBZ3MMR/1J9fUSGzl10j1h9PcOby9dppyPC0MOL7iuq1xFh6OFFeerC6ToNPbzoXrd63Q+GHl50P1O93jVDDy/eZ+9czfu5mV8AOndBfd2H6+ZHgs6d5PfUMXkcnK1vFsd4xOEJR8ZlOnfV17G7uRrXhXo5HTfxM0TxtsLZ+rFmbgfD9Qv8DOF5wdVXY+jhRXGgwun3y1dS9+HlqnLj6+fnWrcf3BfHw1z+sBfTmbg5Svzt1ecRMPTwgvofLzeVG7n9mZ4gQ+cuPpcVy1u8uZLE81efv8DQuYviY8Fpe+mPfjbdCoZ+XTJulrd4f7Elro8IztrLlOSpV69HwYx6s4FfSrhqz+vpOa+4+x6W83mU71LFT/PNL2x1ZH/s2elMMHTuovzzk+PkfkE4679qeZ+rlfN5Nm5V64091/bl4HTfDl26yG9bfd4EQ5cuylOq4h8yrsU66uB0vmK5D4jyxauv/8aM+4BwnnTxKsx2v3/4x8Hpezvn40tuPpBzd5T/IZzOp9CbS/qP/Htnas+PX8rasRI/VxP/kL4XeQRB/L1weu5+deSQp9n8vq6Jrrh+H6MleZ/Nx93cXObnAqfttXuDY78mnJ7jOasz/3L6vJnpOzavP86vPlwQdwjO3rviepDg9DzDi/J+troyDH24KG5TOD1P8zLdKCmeenBq96snfmVw9l7138+L/PzXpI7dx9XryseDbf2tl8Zdt3ZddHB631Nl/Y3O8c3rb3C9Mj+hcDqvVay/gd+iST4OK5fUyXy5pZzVk7taGQen8xV05KJzgHA6H1S68vEw/fabK7mdWt4OQ5cuytMEp+NBNYmzFK7Z7xuJXlDz+T0MXbpIP7b5uCWG3lxip5bfw9Cbi/LKhbN2cMvHzd0PQm8uyrdvXt+bK6u+41zX0c/d1o9aKa4rCE7noZre2wun/s5aM33lJv41/X115eM7bJ9YWxbXfHL167825xonp7+vtbiOGLhmz9M66U+Y0d7eaf6IKuuq/L76BFZtnOmbMfTmIl215vNTuGK9DO7Pwel32bP80Ob1nxl6c0k/L1t/q5xrI33M5uvOMXTk4naUy81ryKf7rVsKzn5fVjft5XQ8ZB2M4ieF03v7OjnxhzWvb8HQkQvqjD5ccfPkzHTz2uZHqlPrjPZSC5+cjhvOv8H9tHC6L6kr04tsW/wQdOni79LHD1XUgQnOH83npzD05pJ+tvxVht5cFJ/YvI4wt6xe28tN5Si3A4tDvrmWzmvF7TvbNf5qr/ZLQ/3zcP57uO+7bKk/WzjdZ0O/LtI3a15v+OYoid9oor+r7ZA8PvG3t9a5HJzeXzaLm8Ml5c7pOQX6dZGuVRN/k76X/mjvxlHiB2mb/wo6d1HcjXBkz0vqLINTu4ceXqSv3HzduZv743tzcUvQw4vOPW2LR2qs+b/3VO31D4TT+/3GWRyocGYH/Ec7uv99mpdwb3P2dcvH+7Ra8nZYPg63WhN/SfN5NjfXE/2htsXnQA8vintovh4aQw8v0k1u4vfR39coiQsXzvovvcduXl+UoXMX6eyA0/bKfXfSXqsje3MzuQ8QjvX39Su3A+dXaZ3z8V3u++2qH0Gd9n270w29uZH4McFpe3HuDvINmvhztP8Qrxe218fdQF8vyt8SzubxkeXFgNN5bWRxX8LZfCDx/HH/OX1Rhs5d/L09/hxdFyYneSJN/DTG/fH7TC+SoYeXtNf0oG6uJzoTwpn9zZWeK8jqw3Kz/MHf8XX3M8383o/mSTk4m9dWS/eJZHqRDN286PvtEu+j/bdm0l7htB3QzYvO8cLp/AzdvEhPQTi9n+5XS/yOwqldQQ8vspe+xQ9B5w71gNZ17e91/j/o3EX7TuHUrqBLJ/XoR+3l5Njeu/L3kp1TOqmOCEuSwsFV5SjR2+xb3BL066JzlHA2HqT6ojxrOZ9H9rz1tff+Svx9gHDqv++IcwvOFeDUXljt5Z6uaOUcJ+ugcHpe6JKfJ+vC6HXt9ufuLzvi6uN+cf6cziN/r/PTdM7u84TTfRj08KT/WIroHpw+r2b3BsLpfADdvKiuR9/ir6CbF+lodq+Tyq9uXqCn0Dd/Tq8r0Z3uPg+NeytJnmF//Cr2Hcm9eLSeg7Pn/WGnVj+Pe/tjPLr73sQvgHascs2T0/7rnORlCafzfU91cMFp//WRzPd98yN1+AXkHF9X7Qen5yPo4SXzpIsf76Mm92rg7L09iefvXq+FoYcn41Yu+oOT9Vz8sfcUQuXgdP3tsp5H+bXd56ExdPOiukZ98w/12fL1zeq63dzMv3N3r9tXSfYRwtl3jvvu+PuY7vtdf7TX3de+unmB36J7nVl+dfOCe4O+xX1BNy+K4xFO92HQzUvsZdo+DLp5kX8DHCnX8+/NdOQYunnRvVrf/GsD63kQF969zuzNlSQuQzjdR4xS83Fz5wDo4cXzWrn875upvThdFx6IXwvHt1gd45uryT1E3+LIBs7ToV0Vt18bfCX3+8KpXQ2ck4N8P3DaDs73a8Xt26FLB/t7FqSNc/Fhg1dSBwacvjfV2RFO79WgXyd6FI9G9jw5Hbc6kjpdffPXjar+tSbOO8+5uK+BdTD8Lp3O7M1Rcv8hnI2vnKclXg9FEXZOzwGj/WEHZPfs0LlL7I/cfNA1XuD+fMf+PLe/GrKuJv1sdbAYOneRjo1wZM8b6b7u8a9pv1jd9SP+pYufS5+HeO8gzrx7fdubE392l/lv7uuvqwvFr86dxLldpdDB6ToInbtIN144m19GFlfVxR+m4zazfJy+xZENWQejutzd69jwmDPxJ/YtPw/6dfE+p7h7NejXSf9xHb3lHCd50d3Xj7o58SvLuUw+5oOz581E11k47ed5XXk/u7j6V78uiJ/svo7Tzf3RXtO/52nr5XF/JJyeo6BfF8VP9i0vcFq89xHf3qXek7a3lCROVThrR6m5XW1cT88VPt8P+nVJ/w03HnSl+0mns3NzWd3cLnF42n+I95Z7g1aP+dTq9d5czcdj2vcxU30acPbekdvVxs0kDl44PddOxHEH8ZNd/J1qV1xSP8Pj79TnoV5MEKcAzp5XE/+VcDrvTjknR3lPwun+b7LWs37unNrJ6fNqpnvZNz8rdPMivy04tZea+WO7xKXpd1RXavdkev88G6Xzy8Np/0EPPuxn72eFHl6kh9w3v+hsmV5GFx0l7b9Of3G67kPnLtI57lscGXTuojyW7nWUeKZ55d35Hf8Do1jdpA==',
 'post_classes.csv': 'eNpdyzEOgDAIQNG9p+AALHoKD+DeNAWVpIGm0MTj6+Tg/N/v5pFrK+44VSLz3U1ZA4m9DukhpmnDFZudDqJwTaXBFJeDHVDAuZpS2nH5SLz/Lz/cZiUg',
 'post_codes.csv': 'eNp1zsEKwjAMgOH7niWDtDo3PXalSqul6tjKLiJOQVAqOnx+o3gN5BD4CPlPaTjDI71GeB9v1+Fweab7fx1TpkLrIOAMJMoixyqXZYO4+E0PmXbdhrhg2LQxEk8YtrXqiSXH2ngIgmW/I8aSYRc9lQvB8Fq5LV1PGQ6NWRJXHHdGE88Z3rtvOXK/o7UrSkOGP+biW2s=',
 'posts.csv': 'eNoryC8u0SkAEvHJOYnFxTqZefHFqUVlmcmp8WlF+bnI/JJ8rgADQ50QHSMDI1NdAwtdA/MQAwMrMIrSAcoZ4ZEzxiNngkfOFI+cGR45czxyFnjkLHHLGRrgkcMTLoa4wwUAcR9Xrg==',
 'record_dictionary.md': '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',
 'region_bounds.csv': 'eNorSk3PzM/TSSxKTYxPK8rPhbBK8rn88otKMnQMDQx0jAwMuILzS4E8IEvHGMgLTy0uATF0TIAc10QgxwTEsTDgAgAHohbj',
 'report_layout.md': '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',
 'royalty_standard.md': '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',
 'standard_errata.md': 'eNqFUkFu3DAMvOsVRPaQBFgYaHookJw3H2jvWa7NjQnIkkHR2ej3JVV7kyCHnizJnOHMkDs4iKAiaAYdCZBljlihkGqkiZJCUUwDyhDCHytgpanAiWK+ANr/AY6SK0atL1thNw3HDqy4As5zrMCpcWcZSCByURqeACGi2t0JYRZ6Q44l5Dd7wgSEEtmOORFcRhJyhgoTkXYh7HZw+AF3Qqa1p2Jqe+Wc4Ff38z6E3x834AJr1QCn+gg37uFMhslnk2CSvfS2gLsugNYoZQXJSxoM4u1P1T/NEKxWDRyuYO/h9soyOakf6R17vbZhXen3n3h78sjRzOVIMHHKAkti3dvbiPHcLmGrX+bu5p/tB7ibUdRSFSqa5Zv7ZyNalZUt+eO8nCL3Ryt9bTPNKdb9Z2CbFBsZmmThV04YrcdFWJXSY2MxP26HsB9DWxIPdxX4fy/w4cXebW9aZmuEW65fogw65kJXnMfZ+dz7nJTTYmK9a9swO5Btjg3G4LLZ7MJf1XIAjw==',
 'stations.csv': 'eNpdVMuO2zAMvO+36CA+9PBxs/2DfkDhGkYRIMkWiffQv6+ksdcSr4MRNcMh+drm7fr5cK/1z319bO52XdbHsv5abvPr5ebnOrttfd5fbz/Jk1s+7/evx3X75344ycH5CrP7+/W7vHMXRzk5qpg06vpcrvOtcDmL44prj18cx8lJxUNX+uL0oMee/u7ET/gyjeU1CL7Nh5TyZfSoMfXcD0cTty/Jj7UpoDb1Lt+damyliUe6yo5LR/9wWhy2KjrAkj3YYRTDlECPpi+UgRujxHv5PPJVPExNI07M7V/2Jo/SwdocpqNhRYtIq83cNXHXwTLkw4zoi5oz+tLXhgUjIcUmjaPJzMM6J2OlBNakWYuJgJs8K79aFGNRJQOnkS9lLuq/wqd1mQiYmJAzNIqOkx8i4GDSUXRQjFURpCBpGIq6UI2ezy7q3kUxLoWgWv0ZjhC4Sud7SfhKe3ceCRR135gynKl2A5AUPJOgELZL7TYKNkZTV4PgSbOdAkyMGl8ckHbwxu+uJZDZ0rTzedhSSuh8MAEe9yV0g8qMAxBCh+1zXoI9W0RIOXzbK/UU7Q3ZtKJMa5Nl94+gK3o7zLgHkc7aUlpXdUVzaShqqx3l5B5nJmofPTxEM5XK8BHNjTkWIfb+9pGM2cQhuOvR+hPEmry96/gz0XgGGWUSD+ekRuHf/gOkKtYR',
 'trim_register.csv': 'eNpVkNsKwjAMQN/3LQk06dbLX/jk6xA6cIjtmMXvt8qazNeTs7OkjzUnWBPUfX3Odcn1/oJbKltd0lzysJVXhYshwAhseEITkELHDDQd2CONHVtAYtGN8FH1iMZ2PDVdK65j17DViuge8PRT7jgAS5tEji1yiseDkwH0elDfsKlBZO5n/m7RRdzwXnIqO1zpL85eBgzotK4ffB/mNLAyGAFZt/TDBy8xZIg=',
 'vendor_roll.csv': 'eNoryC8u0SlLzUvJL9LJTc1NSi2KTyvKz4WxS/K5AgwMdcJMdIwMjEx1DSx0DcxDDAyswChKByhppBNmjFPSWCfMEKekCT6dpjphRjglzfAZa47PtRb4dFrisdPQAJ8kvhAyxBNCAPkMVRk=',
 'works.csv': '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'}

SHIPPED_TRUTH: dict[str, list] = {"P:P01": [[1759708800, -14]], "P:P02": [[1759708800, 9]], "P:P03": [[1759708800, -19]], "P:P04": [[1759708800, 11]], "P:P05": [[1759708800, -8]], "P:P06": [[1759708800, -9]], "P:P07": [[1759708800, 0]], "P:P08": [[1759708800, -1]], "P:P09": [[1759708800, -16]], "P:P10": [[1759708800, -14]], "P:P11": [[1759708800, 13]], "P:P12": [[1759708800, 17]], "V:V1": [[1759708800, -17]], "V:V2": [[1759708800, -4]], "V:V3": [[1759708800, -9]], "V:V4": [[1759708800, -4]]}

# Each planted screening doublet ('tie', 'tie_logs') and the operand plant is live in six extracts and
# inert or absent elsewhere, so a solver that misreads one of those rules loses about its share.
HELDOUT: list[dict] = [{'id': 101,
  'seed': 100000,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['tie'],
           'busy': {'count': 3, 'date': '2025-02-08', 'region': 'East'},
           'changes': [{'cycle': 3, 'delta': -7, 'who': 'P02'}],
           'cycles': 6,
           'drop': ['S110@1736278860',
                    'S116@1739423640',
                    'S105@1736163240',
                    'S113@1736275440',
                    'S120@1739011020',
                    'S134@1738168500',
                    'S102@1736326740',
                    'S132@1737593100',
                    'S116@1738646760',
                    'S116@1738123860',
                    'S135@1737982980',
                    'S123@1737457920',
                    'S121@1737881880',
                    'S114@1738939140',
                    'S105@1737387300',
                    'S112@1736757060',
                    'S117@1736913840',
                    'S119@1738874760',
                    'S135@1736473560',
                    'S117@1736504820',
                    'S106@1738935300',
                    'S118@1739700840',
                    'S112@1736766900',
                    'S128@1739483280',
                    'S103@1736218440',
                    'S133@1736152560',
                    'S115@1738402740',
                    'S138@1739369700',
                    'S130@1736846340',
                    'S117@1738766160',
                    'S116@1736346240',
                    'S124@1736527920',
                    'S120@1739457720',
                    'S118@1738859340',
                    'S107@1736810700',
                    'S120@1737581460',
                    'S112@1736419740',
                    'S125@1737514440',
                    'S114@1738945440',
                    'S115@1736529540',
                    'S112@1738036800',
                    'S132@1737600240',
                    'S137@1737487320',
                    'S127@1739611980',
                    'S109@1737786780',
                    'S133@1736206140',
                    'S131@1736283840',
                    'S111@1739499120',
                    'S107@1736241720',
                    'S127@1736924880',
                    'S103@1738759140',
                    'S115@1737352380',
                    'S117@1738465200',
                    'S118@1737601800',
                    'S124@1739195280',
                    'S131@1738057560',
                    'S130@1738583460',
                    'S117@1737098940',
                    'S132@1739221140',
                    'S134@1736915100',
                    'S136@1736969160',
                    'S138@1738512480',
                    'S121@1736849460',
                    'S110@1737921480',
                    'S132@1738099440',
                    'S134@1737166740',
                    'S129@1737637620',
                    'S113@1738442700',
                    'S120@1739466960',
                    'S124@1738304400',
                    'S110@1737607380',
                    'S111@1737529380',
                    'S106@1739069520',
                    'S128@1738073640',
                    'S134@1737638040',
                    'S128@1738395180',
                    'S111@1736883840',
                    'S138@1739371740',
                    'S103@1738672980',
                    'S137@1737052440',
                    'S120@1739180700',
                    'S128@1738137780',
                    'S104@1737656520',
                    'S133@1737717300',
                    'S119@1736358120',
                    'S115@1739342280',
                    'S113@1738444560',
                    'S124@1737548220',
                    'S111@1736915160',
                    'S119@1736860320',
                    'S110@1738543920',
                    'S116@1738631460',
                    'S137@1737307500',
                    'S113@1736798640',
                    'S129@1738233720',
                    'S102@1737014340',
                    'S115@1736692440'],
           'dst_day': 33,
           'plays': (38, 52),
           'report_id': 'HX-101',
           'start': '2025-01-06',
           'stations': 38,
           'traps': ['reuse', 'exponent', 'dst', 'busy', 'tie', 'operand']}},
 {'id': 102,
  'seed': 200004,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand'],
           'busy': {'count': 6, 'date': '2025-02-17', 'region': 'South'},
           'changes': [{'cycle': 2, 'delta': 8, 'who': 'P06'}, {'cycle': 4, 'delta': -8, 'who': 'P06'}],
           'cycles': 6,
           'drop': ['S116@1741044360',
                    'S104@1741851360',
                    'S137@1738700700',
                    'S131@1740911460',
                    'S113@1739275320',
                    'S105@1741541100',
                    'S107@1740921660',
                    'S116@1741603560',
                    'S102@1740856920',
                    'S121@1741899300',
                    'S104@1740211200',
                    'S132@1740460380',
                    'S124@1740583140',
                    'S106@1741637700',
                    'S132@1740864120',
                    'S105@1739004600',
                    'S113@1740977400',
                    'S111@1739770920',
                    'S132@1739327880',
                    'S105@1739476080',
                    'S108@1740217920',
                    'S110@1741037760',
                    'S124@1740024540',
                    'S126@1741292820',
                    'S105@1739845440',
                    'S109@1739044380',
                    'S102@1740552360',
                    'S105@1739447760',
                    'S101@1742150760',
                    'S106@1738849020',
                    'S112@1739734320',
                    'S123@1741699200',
                    'S104@1741270080',
                    'S131@1741326180',
                    'S119@1738559400',
                    'S125@1739975100',
                    'S135@1740093780',
                    'S110@1739821140',
                    'S132@1739584500',
                    'S127@1741523100',
                    'S132@1740968640',
                    'S123@1741650480',
                    'S105@1739440860',
                    'S124@1741800420',
                    'S116@1741586520',
                    'S126@1741209420',
                    'S115@1741035180',
                    'S102@1738915080',
                    'S109@1739448660',
                    'S110@1741033560',
                    'S125@1741011960',
                    'S118@1740830520',
                    'S119@1741780020',
                    'S102@1739328360',
                    'S128@1739183280',
                    'S117@1741277100',
                    'S109@1739883120',
                    'S131@1738991400',
                    'S120@1739091780',
                    'S112@1740294300',
                    'S107@1739306640',
                    'S121@1738959900',
                    'S114@1741148700',
                    'S113@1740815460',
                    'S121@1739253420',
                    'S122@1740259620',
                    'S123@1740777180',
                    'S111@1739776500',
                    'S103@1739748600',
                    'S107@1740530640',
                    'S107@1740898980',
                    'S115@1742045160',
                    'S116@1741958160',
                    'S123@1738902120',
                    'S115@1741956000',
                    'S137@1741699500',
                    'S124@1741677360',
                    'S121@1739122860',
                    'S114@1739458140',
                    'S106@1740540180',
                    'S103@1741102440',
                    'S110@1739812920',
                    'S112@1739977860',
                    'S121@1741353480',
                    'S111@1741593420',
                    'S101@1740592020',
                    'S104@1740481380',
                    'S105@1739854620',
                    'S127@1740199620',
                    'S131@1740284160',
                    'S117@1738728540',
                    'S118@1738835580',
                    'S129@1738960260',
                    'S106@1738737780',
                    'S121@1741327980',
                    'S114@1739531280',
                    'S106@1739513280',
                    'S117@1740891360',
                    'S133@1741386780',
                    'S110@1740076680',
                    'S109@1741927620',
                    'S102@1739083500',
                    'S101@1739275320',
                    'S129@1740159060'],
           'dst_day': 23,
           'plays': (38, 52),
           'report_id': 'HX-102',
           'start': '2025-02-03',
           'stations': 38,
           'traps': ['revisions', 'flags', 'bound', 'busy', 'tie', 'operand']}},
 {'id': 103,
  'seed': 300003,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': None,
           'changes': [{'cycle': 3, 'delta': -9, 'who': 'P10'}, {'cycle': 5, 'delta': 7, 'who': 'P04'}],
           'cycles': 6,
           'drop': ['S103@1740977400',
                    'S132@1744295280',
                    'S137@1741770900',
                    'S107@1743500640',
                    'S126@1742219400',
                    'S127@1744346820',
                    'S132@1744264320',
                    'S120@1742844420',
                    'S113@1742175300',
                    'S119@1742004300',
                    'S123@1744049400',
                    'S123@1743778860',
                    'S118@1744341360',
                    'S127@1743065400',
                    'S107@1742677320',
                    'S107@1744121640',
                    'S105@1743527820',
                    'S131@1743334920',
                    'S119@1741001280',
                    'S120@1742898300',
                    'S101@1742372520',
                    'S114@1741282020',
                    'S105@1743081360',
                    'S130@1741864740',
                    'S118@1741194120',
                    'S125@1742330580',
                    'S109@1744439280',
                    'S118@1741250580',
                    'S103@1743433140',
                    'S125@1742063400',
                    'S127@1742060580',
                    'S135@1743935520',
                    'S114@1743643080',
                    'S137@1743572040',
                    'S105@1743453480',
                    'S103@1742758380',
                    'S102@1744066440',
                    'S131@1743275040',
                    'S107@1743510900',
                    'S118@1742400780',
                    'S116@1741744380',
                    'S138@1744388700',
                    'S114@1743845040',
                    'S137@1743680520',
                    'S101@1744103760',
                    'S121@1742608500',
                    'S136@1742785920',
                    'S107@1743380280',
                    'S113@1742049000',
                    'S121@1744056000',
                    'S119@1741857240',
                    'S110@1741377180',
                    'S136@1744475520',
                    'S123@1742409540',
                    'S129@1742083440',
                    'S128@1741371540',
                    'S127@1743052680',
                    'S110@1741834200',
                    'S113@1741007820',
                    'S132@1744200900',
                    'S125@1742492520',
                    'S107@1742031540',
                    'S127@1742680920',
                    'S101@1742381640',
                    'S115@1742209020',
                    'S118@1742392920',
                    'S128@1741579980',
                    'S136@1742906220',
                    'S102@1744563780',
                    'S121@1741537980',
                    'S101@1742139840',
                    'S137@1743672180',
                    'S110@1741457280',
                    'S103@1743213300',
                    'S120@1742134800',
                    'S117@1741322580',
                    'S113@1741016940',
                    'S113@1743380820',
                    'S131@1743955140',
                    'S136@1742308560',
                    'S121@1742981760',
                    'S109@1742415000',
                    'S103@1743270840',
                    'S107@1742908920',
                    'S132@1742872500',
                    'S136@1741150920',
                    'S113@1741466040',
                    'S106@1741035240',
                    'S105@1741405620',
                    'S120@1742278440',
                    'S102@1742739960',
                    'S101@1743490800',
                    'S131@1741590000',
                    'S118@1744308120',
                    'S114@1742496600',
                    'S117@1741329840',
                    'S132@1744106280',
                    'S117@1741338180',
                    'S138@1743149700',
                    'S123@1741621320',
                    'S102@1742862660',
                    'S120@1742800740',
                    'S131@1741724160'],
           'dst_day': 6,
           'plays': (38, 52),
           'report_id': 'HX-103',
           'start': '2025-03-03',
           'stations': 38,
           'traps': ['reuse', 'vendor_move', 'interval', 'alias', 'tie', 'operand']}},
 {'id': 104,
  'seed': 400004,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['tie'],
           'busy': {'count': 14, 'date': '2025-04-19', 'region': 'West'},
           'changes': [{'cycle': 2, 'delta': 6, 'who': 'V1'}, {'cycle': 2, 'delta': 5, 'who': 'P08'}],
           'cycles': 6,
           'dst_day': 19,
           'plays': (38, 52),
           'report_id': 'HX-104',
           'start': '2025-03-31',
           'stations': 38,
           'traps': ['revisions', 'reuse', 'dst', 'busy', 'tie', 'operand']}},
 {'id': 105,
  'seed': 500001,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand'],
           'busy': None,
           'changes': [{'cycle': 4, 'delta': -9, 'who': 'P04'}],
           'cycles': 6,
           'drop': ['S102@1746169140',
                    'S126@1748597280',
                    'S127@1748892780',
                    'S129@1746521520',
                    'S103@1746186300',
                    'S108@1747653000',
                    'S116@1748424180',
                    'S121@1746859740',
                    'S103@1746284160',
                    'S138@1746947280',
                    'S107@1749378840',
                    'S132@1747645860',
                    'S116@1749044820',
                    'S121@1746556500',
                    'S123@1746296760',
                    'S138@1747390320',
                    'S125@1747316520',
                    'S127@1749305040',
                    'S103@1748758740',
                    'S115@1746645000',
                    'S132@1746984840',
                    'S122@1749175380',
                    'S138@1747763940',
                    'S115@1747586400',
                    'S104@1747714980',
                    'S113@1747501800',
                    'S131@1747685040',
                    'S133@1749111900',
                    'S126@1748287740',
                    'S127@1748061960',
                    'S109@1746132120',
                    'S122@1746198720',
                    'S125@1748312280',
                    'S128@1746275820',
                    'S130@1747209180',
                    'S116@1748075760',
                    'S107@1748331540',
                    'S104@1747206000',
                    'S120@1747978920',
                    'S118@1746512580',
                    'S128@1748846040',
                    'S120@1746713220',
                    'S120@1747006500',
                    'S120@1747984200',
                    'S102@1747087140',
                    'S116@1748627640',
                    'S109@1749233460',
                    'S126@1747927980',
                    'S109@1748403540',
                    'S115@1748717880',
                    'S138@1747110120',
                    'S128@1748104980',
                    'S122@1747319580',
                    'S131@1749127980',
                    'S103@1749211440',
                    'S115@1747179420',
                    'S125@1746288000',
                    'S130@1747578660',
                    'S107@1745914920',
                    'S103@1746169500',
                    'S116@1748884500',
                    'S131@1747245900',
                    'S106@1747373400',
                    'S133@1745922720',
                    'S112@1746766140',
                    'S115@1747593840',
                    'S102@1748609340',
                    'S104@1747320000',
                    'S125@1746299520',
                    'S138@1748780820',
                    'S127@1746419100',
                    'S138@1748351700',
                    'S113@1749187860',
                    'S116@1746308820',
                    'S114@1746458280',
                    'S125@1748530920',
                    'S138@1747136520',
                    'S108@1746031320',
                    'S131@1748360400',
                    'S124@1745956020',
                    'S102@1749012780',
                    'S123@1746655440',
                    'S133@1748696580',
                    'S107@1745932920',
                    'S108@1746887580',
                    'S124@1746472860',
                    'S128@1748275800',
                    'S126@1746701460',
                    'S132@1748453700',
                    'S109@1746376740',
                    'S126@1748160000',
                    'S123@1745935920',
                    'S128@1749108420',
                    'S126@1746695880',
                    'S138@1748188920',
                    'S134@1748096280',
                    'S113@1747654440',
                    'S113@1749141660',
                    'S138@1748827860',
                    'S114@1747229760',
                    'S129@1746531480'],
           'dst_day': 21,
           'plays': (38, 52),
           'report_id': 'HX-105',
           'start': '2025-04-28',
           'stations': 38,
           'traps': ['reuse', 'exponent', 'flags', 'alias', 'tie', 'operand']}},
 {'id': 106,
  'seed': 600004,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': None,
           'changes': [{'cycle': 3, 'delta': -6, 'who': 'P10'}, {'cycle': 5, 'delta': -5, 'who': 'V2'}],
           'cycles': 6,
           'drop': ['S101@1748444280',
                    'S134@1751007000',
                    'S117@1750078680',
                    'S137@1749064800',
                    'S132@1748502960',
                    'S137@1749796920',
                    'S107@1751638920',
                    'S123@1749567720',
                    'S133@1750266360',
                    'S120@1748366880',
                    'S136@1751147940',
                    'S124@1750054560',
                    'S125@1748947140',
                    'S135@1750939740',
                    'S113@1750228320',
                    'S137@1749993120',
                    'S109@1750866360',
                    'S120@1749274980',
                    'S109@1748218320',
                    'S125@1749335340',
                    'S105@1750022880',
                    'S109@1748263740',
                    'S133@1748702700',
                    'S120@1748357280',
                    'S106@1751291760',
                    'S107@1750045140',
                    'S103@1750771140',
                    'S120@1748960700',
                    'S107@1750495140',
                    'S101@1749053160',
                    'S118@1749465060',
                    'S137@1751374140',
                    'S129@1749311280',
                    'S108@1751515800',
                    'S138@1751148780',
                    'S107@1750768080',
                    'S125@1750876380',
                    'S133@1750088520',
                    'S138@1751614500',
                    'S120@1749291600',
                    'S118@1750316100',
                    'S129@1750816500',
                    'S120@1749534420',
                    'S121@1749799260',
                    'S127@1751636340',
                    'S101@1748667840',
                    'S108@1751507940',
                    'S123@1751049240',
                    'S107@1751399100',
                    'S104@1750832160',
                    'S135@1750166580',
                    'S121@1750351800',
                    'S114@1749396360',
                    'S106@1748364780',
                    'S120@1750952040',
                    'S115@1748618040',
                    'S125@1749703920',
                    'S133@1749641700',
                    'S120@1750881780',
                    'S117@1748640660',
                    'S120@1749284400',
                    'S121@1750318440',
                    'S102@1748546640',
                    'S108@1749635160',
                    'S124@1749919380',
                    'S107@1750776300',
                    'S102@1750583580',
                    'S125@1749711360',
                    'S105@1749755700',
                    'S126@1751602260',
                    'S121@1751526600',
                    'S130@1749259020',
                    'S131@1748452980',
                    'S138@1750180020',
                    'S126@1748713560',
                    'S109@1748276640',
                    'S101@1751301900',
                    'S111@1748857680',
                    'S135@1748982180',
                    'S132@1749651780',
                    'S121@1748584920',
                    'S109@1748941620',
                    'S118@1751380740',
                    'S125@1749320160',
                    'S127@1750175400',
                    'S107@1750057980',
                    'S115@1749097560',
                    'S123@1751074320'],
           'dst_day': 11,
           'plays': (38, 52),
           'report_id': 'HX-106',
           'start': '2025-05-26',
           'stations': 38,
           'traps': ['revisions', 'flags', 'interval', 'vendor_move', 'tie', 'operand']}},
 {'id': 107,
  'seed': 700000,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['tie'],
           'busy': {'count': 1, 'date': '2025-06-23', 'region': 'West'},
           'changes': [{'cycle': 1, 'delta': 7, 'who': 'P12'}, {'cycle': 3, 'delta': -7, 'who': 'P12'}],
           'cycles': 6,
           'dst_day': 12,
           'plays': (38, 52),
           'report_id': 'HX-107',
           'start': '2025-06-23',
           'stations': 38,
           'traps': ['reuse', 'vendor_move', 'bound', 'busy', 'tie', 'operand']}},
 {'id': 108,
  'seed': 800000,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand'],
           'busy': None,
           'changes': [{'cycle': 2, 'delta': 8, 'who': 'V1'}, {'cycle': 2, 'delta': 7, 'who': 'P06'}],
           'cycles': 6,
           'drop': ['S105@1755644220',
                    'S130@1753553100',
                    'S133@1754132640',
                    'S107@1753413900',
                    'S117@1753701240',
                    'S125@1756555740',
                    'S119@1756415640',
                    'S103@1755323220',
                    'S138@1755880920',
                    'S102@1754263140',
                    'S109@1756098840',
                    'S131@1754902320',
                    'S133@1754435580',
                    'S113@1754486040',
                    'S129@1756240080',
                    'S128@1754070480',
                    'S124@1756112580',
                    'S122@1755107580',
                    'S119@1755082740',
                    'S102@1754250300',
                    'S136@1754693160',
                    'S114@1753363440',
                    'S124@1755538800',
                    'S107@1753131960',
                    'S107@1753430160',
                    'S102@1754730720',
                    'S106@1756046400',
                    'S129@1753679280',
                    'S124@1754643540',
                    'S127@1754537700',
                    'S114@1753444020',
                    'S126@1753664280',
                    'S102@1753923240',
                    'S106@1753253340',
                    'S129@1755415560',
                    'S109@1756293780',
                    'S110@1755433920',
                    'S122@1754537820',
                    'S109@1756190340',
                    'S137@1755334380',
                    'S115@1755808560',
                    'S130@1756211700',
                    'S117@1754556780',
                    'S117@1753667640',
                    'S121@1756017780',
                    'S132@1755451980',
                    'S106@1756178340',
                    'S118@1755028920',
                    'S110@1753538160',
                    'S137@1754308200',
                    'S106@1753728900',
                    'S111@1754822220',
                    'S107@1753133520',
                    'S103@1755913620',
                    'S124@1755345120',
                    'S123@1755835920',
                    'S131@1753262040',
                    'S126@1755311040',
                    'S115@1753169700',
                    'S102@1755443760',
                    'S105@1755626040',
                    'S127@1755721020',
                    'S128@1755243180',
                    'S129@1756573380',
                    'S111@1753378800',
                    'S106@1754295060',
                    'S104@1754830440',
                    'S101@1756104060',
                    'S109@1755115860',
                    'S137@1753417980',
                    'S125@1756053300',
                    'S110@1755067920',
                    'S106@1755118800',
                    'S115@1753429020',
                    'S101@1756383300',
                    'S116@1753115100',
                    'S120@1755025740',
                    'S102@1756217160',
                    'S132@1756520340',
                    'S103@1754027520',
                    'S111@1754420940',
                    'S101@1755855060',
                    'S122@1753127880',
                    'S130@1753985040',
                    'S124@1754946420'],
           'dst_day': 14,
           'plays': (38, 52),
           'report_id': 'HX-108',
           'start': '2025-07-21',
           'stations': 38,
           'traps': ['revisions', 'reuse', 'exponent', 'tie', 'operand']}},
 {'id': 109,
  'seed': 900004,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': {'count': 12, 'date': '2025-09-10', 'region': 'West'},
           'changes': [{'cycle': 4, 'delta': -6, 'who': 'P11'}],
           'cycles': 6,
           'drop': ['S129@1756240080',
                    'S124@1758034200',
                    'S129@1758476100',
                    'S137@1756280100',
                    'S103@1756738200',
                    'S125@1756024620',
                    'S101@1756160640',
                    'S109@1756741380',
                    'S108@1755732420',
                    'S105@1758033780',
                    'S123@1758546180',
                    'S111@1756742640',
                    'S117@1757256000',
                    'S112@1757436060',
                    'S109@1755828000',
                    'S127@1756417320',
                    'S102@1755492300',
                    'S119@1756463220',
                    'S109@1756434900',
                    'S109@1755938220',
                    'S114@1757152860',
                    'S125@1758367980',
                    'S124@1756006440',
                    'S125@1757066280',
                    'S107@1755656520',
                    'S121@1756103580',
                    'S115@1757073900',
                    'S106@1758897960',
                    'S118@1757726160',
                    'S127@1756123500',
                    'S138@1756283700',
                    'S106@1758893100',
                    'S125@1758492840',
                    'S123@1757790960',
                    'S114@1756097520',
                    'S137@1756023360',
                    'S105@1758335640',
                    'S117@1757750640',
                    'S120@1756765860',
                    'S125@1758501120',
                    'S118@1755984480',
                    'S103@1757478600',
                    'S124@1756128240',
                    'S104@1758425160',
                    'S114@1757162340',
                    'S120@1758248940',
                    'S133@1757286720',
                    'S131@1758780840',
                    'S138@1758185760',
                    'S101@1758752400',
                    'S126@1758575160',
                    'S135@1757052840',
                    'S122@1755895380',
                    'S110@1756247220',
                    'S115@1755988020',
                    'S104@1756808880',
                    'S102@1755608040',
                    'S138@1756299900',
                    'S132@1758627480',
                    'S130@1757617980',
                    'S109@1758879900',
                    'S137@1758300300',
                    'S129@1759073340',
                    'S128@1755487260',
                    'S110@1756895580',
                    'S130@1757487960',
                    'S111@1758792060',
                    'S108@1758398700',
                    'S117@1758633240',
                    'S125@1755800220',
                    'S126@1756990320',
                    'S127@1756130340',
                    'S113@1756476240',
                    'S123@1757784720',
                    'S120@1758286800',
                    'S131@1756176420',
                    'S128@1758938040',
                    'S108@1758775440',
                    'S126@1757565480',
                    'S119@1756991340',
                    'S132@1757666160',
                    'S104@1756667940',
                    'S102@1756220880',
                    'S102@1756224360',
                    'S133@1757728080',
                    'S119@1756993980'],
           'dst_day': 23,
           'plays': (38, 52),
           'report_id': 'HX-109',
           'start': '2025-08-18',
           'stations': 38,
           'traps': ['revisions', 'flags', 'dst', 'busy', 'alias', 'tie', 'operand']}},
 {'id': 110,
  'seed': 1000001,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['tie'],
           'busy': {'count': 5, 'date': '2025-10-13', 'region': 'East'},
           'changes': [{'cycle': 2, 'delta': -8, 'who': 'P12'}, {'cycle': 3, 'delta': -9, 'who': 'P10'}],
           'cycles': 6,
           'drop': ['S112@1758194040',
                    'S127@1757913240',
                    'S136@1760073000',
                    'S104@1761003360',
                    'S117@1758589380',
                    'S102@1761273420',
                    'S135@1758477900',
                    'S132@1758907680',
                    'S114@1761258600',
                    'S125@1761366120',
                    'S128@1760447880',
                    'S131@1761205560',
                    'S124@1758159960',
                    'S105@1758560820',
                    'S116@1759166520',
                    'S128@1759867560',
                    'S105@1758642660',
                    'S105@1758631500',
                    'S118@1759340100',
                    'S115@1761074700',
                    'S121@1758523500',
                    'S138@1760263560',
                    'S133@1760857800',
                    'S132@1760015160',
                    'S111@1759580520',
                    'S107@1758036720',
                    'S135@1760560140',
                    'S129@1759771380',
                    'S125@1760135700',
                    'S137@1760985720',
                    'S101@1758041220',
                    'S107@1758196920',
                    'S134@1759470300',
                    'S133@1759710900',
                    'S136@1760317680',
                    'S111@1758046740',
                    'S102@1758788820',
                    'S116@1758256260',
                    'S114@1760250780',
                    'S129@1758595680',
                    'S116@1760241000',
                    'S110@1759039620',
                    'S113@1760414760',
                    'S106@1758134400',
                    'S123@1758082560',
                    'S119@1758162180',
                    'S116@1760635320',
                    'S138@1761366420',
                    'S120@1760548740',
                    'S128@1760430240',
                    'S107@1758050700',
                    'S102@1759992840',
                    'S118@1761490020',
                    'S118@1760099580',
                    'S132@1759392480',
                    'S138@1760269800',
                    'S128@1761163320',
                    'S125@1760082240',
                    'S120@1759989900',
                    'S115@1758726480',
                    'S120@1759249140',
                    'S127@1758659940',
                    'S137@1759953420',
                    'S109@1758754140',
                    'S138@1759562040',
                    'S137@1757946840',
                    'S107@1759497960',
                    'S117@1759336860',
                    'S102@1761100680',
                    'S132@1759450380',
                    'S131@1760927880',
                    'S135@1759940760',
                    'S107@1760634480',
                    'S136@1759981680',
                    'S110@1760203740',
                    'S132@1759586640',
                    'S118@1760088900',
                    'S133@1761296700',
                    'S101@1759596660',
                    'S136@1761199860',
                    'S120@1761055260',
                    'S105@1760643240',
                    'S107@1758047520',
                    'S135@1760842020',
                    'S134@1760511180',
                    'S114@1760338380',
                    'S124@1758855300',
                    'S101@1759516080',
                    'S134@1760495700',
                    'S118@1759126260',
                    'S104@1758201480',
                    'S137@1760980380',
                    'S105@1758823020',
                    'S133@1760802180'],
           'dst_day': 35,
           'plays': (38, 52),
           'report_id': 'HX-110',
           'start': '2025-09-15',
           'stations': 38,
           'traps': ['reuse', 'exponent', 'interval', 'bound', 'busy', 'tie', 'operand']}},
 {'id': 111,
  'seed': 1100002,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand'],
           'busy': None,
           'changes': [{'cycle': 2, 'delta': -6, 'who': 'V2'}, {'cycle': 2, 'delta': -5, 'who': 'P12'}],
           'cycles': 6,
           'dst_day': 28,
           'plays': (38, 52),
           'report_id': 'HX-111',
           'start': '2025-10-13',
           'stations': 38,
           'traps': ['revisions', 'reuse', 'vendor_move', 'alias', 'tie', 'operand']}},
 {'id': 112,
  'seed': 1200000,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': None,
           'changes': [{'cycle': 2, 'delta': -7, 'who': 'P02'}, {'cycle': 4, 'delta': 7, 'who': 'P02'}],
           'cycles': 6,
           'drop': ['S116@1763007420',
                    'S114@1763846700',
                    'S134@1762896720',
                    'S130@1765783860',
                    'S132@1763792580',
                    'S111@1764145860',
                    'S117@1763949540',
                    'S133@1764388260',
                    'S110@1764398640',
                    'S127@1765599300',
                    'S116@1763081340',
                    'S102@1765873500',
                    'S122@1764611700',
                    'S110@1764515940',
                    'S129@1763506140',
                    'S120@1765050480',
                    'S118@1765183140',
                    'S134@1765281540',
                    'S121@1765796460',
                    'S131@1764704700',
                    'S127@1763401440',
                    'S121@1764567360',
                    'S130@1765174320',
                    'S136@1764775860',
                    'S124@1763457480',
                    'S108@1763353800',
                    'S113@1766235360',
                    'S133@1765294800',
                    'S115@1763219580',
                    'S122@1764598980',
                    'S124@1763110920',
                    'S118@1765506360',
                    'S137@1765002720',
                    'S116@1764504420',
                    'S120@1766258580',
                    'S107@1763473980',
                    'S116@1764461760',
                    'S129@1765938960',
                    'S116@1765351140',
                    'S125@1763054340',
                    'S113@1763647800',
                    'S118@1763180940',
                    'S103@1764394500',
                    'S102@1765846680',
                    'S129@1765123740',
                    'S123@1763088360',
                    'S120@1765059720',
                    'S104@1765467540',
                    'S111@1763491920',
                    'S112@1763816820',
                    'S124@1763447760',
                    'S125@1764587700',
                    'S131@1765315560',
                    'S131@1763804580',
                    'S120@1764084900',
                    'S130@1765018320',
                    'S117@1764478200',
                    'S110@1766184660',
                    'S114@1763622120',
                    'S125@1764290880',
                    'S125@1765304760',
                    'S115@1763104260',
                    'S125@1764574500',
                    'S112@1762851360',
                    'S115@1762963620',
                    'S138@1765725540',
                    'S117@1764320580',
                    'S104@1763102040',
                    'S101@1763968200',
                    'S108@1764515880',
                    'S105@1765820820',
                    'S119@1765621320',
                    'S102@1766001660',
                    'S127@1763392200',
                    'S137@1762971540',
                    'S114@1764603960',
                    'S113@1762814580',
                    'S126@1765356780',
                    'S133@1762899960',
                    'S128@1765968480',
                    'S124@1764449280',
                    'S107@1765844100',
                    'S126@1765970520',
                    'S119@1766090820',
                    'S110@1766168940',
                    'S109@1765196220',
                    'S106@1763583900',
                    'S107@1764651120',
                    'S115@1766135580',
                    'S103@1766090640',
                    'S115@1764760260',
                    'S130@1765000680',
                    'S114@1762790640',
                    'S116@1765358880',
                    'S112@1763870280',
                    'S119@1764521400',
                    'S121@1765720080',
                    'S116@1764143280',
                    'S105@1765369620'],
           'dst_day': 37,
           'plays': (38, 52),
           'report_id': 'HX-112',
           'start': '2025-11-10',
           'stations': 38,
           'traps': ['revisions', 'flags', 'exponent', 'interval', 'tie', 'operand']}},
 {'id': 113,
  'seed': 1300004,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['tie'],
           'busy': {'count': 8, 'date': '2025-02-01', 'region': 'East'},
           'changes': [{'cycle': 4, 'delta': -9, 'who': 'V1'}],
           'cycles': 6,
           'dst_day': 26,
           'plays': (38, 52),
           'report_id': 'HX-113',
           'start': '2025-01-06',
           'stations': 38,
           'traps': ['reuse', 'vendor_move', 'dst', 'busy', 'tie', 'operand']}},
 {'id': 114,
  'seed': 1400004,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': {'count': 6, 'date': '2025-02-10', 'region': 'South'},
           'changes': [{'cycle': 1, 'delta': 6, 'who': 'P09'}, {'cycle': 3, 'delta': -6, 'who': 'P05'}],
           'cycles': 6,
           'drop': ['S132@1740574680',
                    'S137@1740858240',
                    'S129@1741055640',
                    'S120@1739687100',
                    'S110@1740331620',
                    'S121@1740713160',
                    'S121@1740690180',
                    'S103@1740074340',
                    'S138@1741435200',
                    'S138@1740604740',
                    'S112@1740576960',
                    'S122@1738560000',
                    'S136@1741576620',
                    'S108@1740058260',
                    'S106@1739046660',
                    'S120@1739685360',
                    'S132@1739968860',
                    'S118@1739465280',
                    'S110@1741710000',
                    'S111@1739890620',
                    'S125@1741599660',
                    'S124@1739381820',
                    'S102@1741335720',
                    'S123@1740099360',
                    'S130@1741291740',
                    'S104@1741198320',
                    'S132@1739476260',
                    'S132@1738752960',
                    'S117@1741363740',
                    'S105@1738740720',
                    'S133@1740843300',
                    'S130@1740403560',
                    'S121@1739923260',
                    'S121@1741194780',
                    'S112@1738696560',
                    'S133@1740953400',
                    'S113@1742051940',
                    'S110@1741691400',
                    'S106@1741196640',
                    'S126@1739516580',
                    'S128@1740994380',
                    'S128@1741228620',
                    'S135@1742052960',
                    'S132@1740503460',
                    'S133@1738719780',
                    'S111@1739018880',
                    'S129@1741595580',
                    'S109@1738680900',
                    'S124@1740045180',
                    'S116@1739052660',
                    'S110@1741876080',
                    'S114@1739199900',
                    'S113@1740252120',
                    'S115@1741415640',
                    'S107@1742154960',
                    'S104@1742029980',
                    'S129@1739161620',
                    'S124@1741236000',
                    'S137@1740723240',
                    'S128@1741226340',
                    'S132@1739965740',
                    'S130@1742042460',
                    'S109@1739219340',
                    'S103@1739898960',
                    'S107@1740430920',
                    'S106@1739839080',
                    'S129@1740501000',
                    'S123@1740604620',
                    'S106@1738653480',
                    'S135@1739005920',
                    'S105@1740188880',
                    'S119@1740944880',
                    'S122@1741067640',
                    'S102@1741502880',
                    'S107@1739436900',
                    'S123@1742149320',
                    'S109@1741260660',
                    'S121@1740721320',
                    'S101@1740497400',
                    'S103@1738880760',
                    'S118@1741266360',
                    'S115@1739366580',
                    'S114@1740089760',
                    'S123@1739121720',
                    'S116@1738749780',
                    'S109@1741616760',
                    'S113@1738748220',
                    'S134@1739169600',
                    'S127@1739882580',
                    'S128@1741233900'],
           'dst_day': 18,
           'plays': (38, 52),
           'report_id': 'HX-114',
           'start': '2025-02-03',
           'stations': 38,
           'traps': ['revisions', 'reuse', 'flags', 'bound', 'busy', 'tie', 'operand', 'tie_logs']}},
 {'id': 115,
  'seed': 1500004,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand'],
           'busy': None,
           'changes': [{'cycle': 2, 'delta': -6, 'who': 'P03'}, {'cycle': 3, 'delta': 6, 'who': 'P03'}],
           'cycles': 6,
           'drop': ['S131@1741746360',
                    'S121@1743204780',
                    'S131@1743195240',
                    'S112@1744092960',
                    'S123@1744363320',
                    'S132@1741303860',
                    'S121@1744134900',
                    'S123@1744055640',
                    'S119@1742474280',
                    'S104@1741438620',
                    'S130@1744102140',
                    'S126@1743796380',
                    'S117@1743415440',
                    'S124@1742196060',
                    'S103@1743537420',
                    'S119@1743537660',
                    'S132@1741807260',
                    'S133@1740992700',
                    'S138@1741288740',
                    'S111@1744038960',
                    'S102@1742410800',
                    'S136@1741442640',
                    'S133@1744053120',
                    'S124@1742402820',
                    'S102@1742871780',
                    'S132@1743477060',
                    'S115@1744302660',
                    'S129@1744042980',
                    'S112@1744388160',
                    'S106@1742732220',
                    'S130@1741511700',
                    'S136@1743342600',
                    'S134@1743918240',
                    'S117@1743764940',
                    'S107@1741753440',
                    'S129@1743193200',
                    'S133@1744051920',
                    'S128@1744477380',
                    'S136@1741787520',
                    'S115@1741166880',
                    'S104@1741341960',
                    'S121@1744115040',
                    'S103@1741609680',
                    'S111@1741614000',
                    'S103@1742269560',
                    'S118@1743441300',
                    'S130@1741089300',
                    'S105@1742844000',
                    'S103@1744449780',
                    'S106@1743294660',
                    'S110@1743019320',
                    'S117@1742239620',
                    'S106@1741898520',
                    'S122@1741368000',
                    'S128@1744490460',
                    'S107@1742808240',
                    'S110@1742815740',
                    'S106@1741905900',
                    'S109@1741751640',
                    'S122@1741319100',
                    'S131@1742838420',
                    'S126@1742157360',
                    'S121@1741213380',
                    'S109@1741745220',
                    'S136@1742693280',
                    'S118@1743547080',
                    'S111@1742214900',
                    'S125@1742330760',
                    'S101@1741254900',
                    'S126@1741369680',
                    'S102@1742314380',
                    'S131@1742624940',
                    'S106@1742320620',
                    'S115@1742500920',
                    'S101@1743561360',
                    'S110@1741433700',
                    'S106@1742318460',
                    'S134@1743909420',
                    'S110@1741640280',
                    'S116@1741966080',
                    'S131@1741881360',
                    'S117@1743322140',
                    'S112@1743848040',
                    'S121@1743949920',
                    'S126@1743886200',
                    'S107@1741762500',
                    'S123@1744063800',
                    'S126@1743248460',
                    'S122@1741374540',
                    'S111@1742290620',
                    'S122@1741210020',
                    'S105@1741551060',
                    'S136@1741440480',
                    'S128@1742373480'],
           'dst_day': 4,
           'plays': (38, 52),
           'report_id': 'HX-115',
           'start': '2025-03-03',
           'stations': 38,
           'traps': ['reuse', 'exponent', 'alias', 'interval', 'tie', 'operand']}},
 {'id': 116,
  'seed': 1600001,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['tie'],
           'busy': {'count': 10, 'date': '2025-05-07', 'region': 'East'},
           'changes': [{'cycle': 3, 'delta': 7, 'who': 'V1'}, {'cycle': 3, 'delta': 7, 'who': 'P12'}],
           'cycles': 6,
           'dst_day': 37,
           'plays': (38, 52),
           'report_id': 'HX-116',
           'start': '2025-03-31',
           'stations': 38,
           'traps': ['revisions', 'flags', 'vendor_move', 'dst', 'busy', 'tie', 'operand']}},
 {'id': 117,
  'seed': 1700000,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand'],
           'busy': None,
           'changes': [{'cycle': 2, 'delta': -9, 'who': 'P08'}],
           'cycles': 6,
           'drop': ['S108@1749125280',
                    'S134@1748532660',
                    'S121@1746468720',
                    'S114@1746899700',
                    'S137@1747051500',
                    'S116@1747016400',
                    'S127@1748199780',
                    'S134@1748850660',
                    'S127@1748951220',
                    'S134@1749317880',
                    'S101@1748411400',
                    'S134@1746907320',
                    'S117@1747943460',
                    'S105@1747720920',
                    'S101@1746002880',
                    'S108@1749118440',
                    'S127@1747974240',
                    'S133@1747603080',
                    'S132@1748954340',
                    'S112@1749106680',
                    'S121@1746460680',
                    'S128@1748802120',
                    'S108@1745828580',
                    'S124@1748151120',
                    'S131@1745851320',
                    'S132@1746726360',
                    'S109@1746687540',
                    'S124@1746064740',
                    'S133@1746700260',
                    'S116@1748861100',
                    'S126@1747104120',
                    'S126@1748341800',
                    'S135@1749255660',
                    'S132@1746731880',
                    'S134@1748263560',
                    'S127@1749138360',
                    'S127@1747200060',
                    'S114@1748498160',
                    'S114@1747057620',
                    'S117@1748410440',
                    'S132@1747445880',
                    'S105@1747373460',
                    'S127@1747965900',
                    'S127@1747620900',
                    'S134@1747967820',
                    'S124@1748129280',
                    'S106@1746324780',
                    'S105@1746388800',
                    'S129@1745908500',
                    'S106@1747169640',
                    'S117@1746624480',
                    'S135@1748810340',
                    'S109@1747209420',
                    'S124@1747045080',
                    'S124@1748117040',
                    'S134@1748542080',
                    'S124@1747056900',
                    'S105@1748283060',
                    'S120@1745969520',
                    'S132@1748730120',
                    'S116@1748076600',
                    'S116@1748849160',
                    'S106@1748445360',
                    'S127@1747159560',
                    'S130@1746968520',
                    'S134@1746772980',
                    'S126@1746453300',
                    'S134@1746777960',
                    'S115@1747731780',
                    'S115@1746446820',
                    'S129@1746018780',
                    'S104@1746178500',
                    'S106@1746924000',
                    'S124@1747638180',
                    'S117@1747081080',
                    'S127@1746159900',
                    'S117@1747843560',
                    'S133@1747855440',
                    'S116@1748841660',
                    'S105@1748355120',
                    'S124@1749073740',
                    'S106@1746498120',
                    'S134@1748608020',
                    'S120@1746276720',
                    'S126@1748110320',
                    'S132@1747574220',
                    'S112@1747734900',
                    'S134@1747964400',
                    'S106@1749323820',
                    'S112@1747911780',
                    'S126@1747026480',
                    'S114@1746882720',
                    'S106@1745872620',
                    'S114@1748840040',
                    'S135@1746260940',
                    'S116@1748825640',
                    'S117@1746715440',
                    'S126@1747275060',
                    'S109@1746682740',
                    'S106@1748331060',
                    'S132@1746071880',
                    'S126@1747262880',
                    'S114@1747737960',
                    'S119@1745983080'],
           'dst_day': 25,
           'plays': (38, 52),
           'report_id': 'HX-117',
           'start': '2025-04-28',
           'stations': 38,
           'traps': ['revisions', 'reuse', 'interval', 'alias', 'tie', 'operand']}},
 {'id': 118,
  'seed': 1800002,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': {'count': 6, 'date': '2025-05-31', 'region': 'West'},
           'changes': [{'cycle': 1, 'delta': 6, 'who': 'P07'}, {'cycle': 2, 'delta': -6, 'who': 'P12'}],
           'cycles': 6,
           'dst_day': 5,
           'plays': (38, 52),
           'report_id': 'HX-118',
           'start': '2025-05-26',
           'stations': 38,
           'traps': ['reuse', 'vendor_move', 'exponent', 'bound', 'busy', 'tie', 'operand']}},
 {'id': 119,
  'seed': 1900000,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': {'count': 5, 'date': '2025-07-08', 'region': 'South'},
           'changes': [{'cycle': 2, 'delta': -6, 'who': 'P03'}],
           'cycles': 6,
           'drop': ['S111@1752592980',
                    'S131@1751916300',
                    'S122@1750842300',
                    'S130@1754199240',
                    'S117@1751194440',
                    'S121@1754170920',
                    'S121@1750793880',
                    'S113@1752579000',
                    'S127@1753615740',
                    'S134@1750901700',
                    'S112@1752061320',
                    'S138@1752055860',
                    'S114@1751473320',
                    'S134@1753066140',
                    'S115@1754243160',
                    'S127@1750966980',
                    'S129@1753162620',
                    'S107@1751285700',
                    'S106@1752885180',
                    'S110@1751977740',
                    'S114@1751528100',
                    'S115@1754172300',
                    'S122@1753221660',
                    'S124@1752236820',
                    'S111@1754167980',
                    'S129@1753109520',
                    'S122@1752578700',
                    'S117@1750676760',
                    'S117@1750671360',
                    'S117@1751187300',
                    'S126@1753316760',
                    'S124@1751223180',
                    'S122@1750871820',
                    'S125@1754095380',
                    'S126@1752878280',
                    'S106@1753348560',
                    'S108@1751169840',
                    'S104@1751038320',
                    'S125@1753326060',
                    'S112@1751659320',
                    'S132@1754154300',
                    'S104@1752751560',
                    'S123@1753721280',
                    'S115@1753983180',
                    'S138@1753356780',
                    'S138@1751116620',
                    'S115@1752513240',
                    'S104@1753668780',
                    'S119@1753558320',
                    'S106@1752625740',
                    'S137@1752908460',
                    'S108@1751970180',
                    'S121@1751512500',
                    'S103@1754032260',
                    'S138@1751509500',
                    'S103@1750895220',
                    'S103@1753985880',
                    'S125@1751688780',
                    'S119@1752398580',
                    'S133@1751856540',
                    'S127@1752670320',
                    'S133@1752991080',
                    'S129@1751560980',
                    'S113@1750648140',
                    'S134@1750800840',
                    'S116@1753867680',
                    'S121@1751631120',
                    'S105@1750705200',
                    'S121@1752681600',
                    'S136@1750846860',
                    'S130@1751282640',
                    'S125@1752933300',
                    'S107@1752954240',
                    'S126@1751922120',
                    'S112@1753861860',
                    'S107@1751645400',
                    'S133@1752476760',
                    'S134@1753016400',
                    'S133@1752316680',
                    'S102@1752936780',
                    'S136@1754240760',
                    'S135@1753276380',
                    'S122@1752541440',
                    'S102@1751988420',
                    'S135@1752424440',
                    'S106@1751403240',
                    'S119@1752401100',
                    'S118@1753680000',
                    'S109@1753090020',
                    'S119@1751645040',
                    'S102@1752425940',
                    'S128@1751628660',
                    'S133@1753443660',
                    'S108@1753289580',
                    'S120@1753343460',
                    'S123@1753714260',
                    'S113@1753368480',
                    'S106@1750746420',
                    'S123@1752062820',
                    'S135@1751681940',
                    'S107@1753588560',
                    'S128@1751663520',
                    'S138@1752049080',
                    'S123@1753094760'],
           'dst_day': 15,
           'plays': (38, 52),
           'report_id': 'HX-119',
           'start': '2025-06-23',
           'stations': 38,
           'traps': ['revisions', 'flags', 'alias', 'dst', 'busy', 'tie', 'operand', 'tie_logs']}},
 {'id': 120,
  'seed': 2000003,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': None,
           'changes': [{'cycle': 3, 'delta': 6, 'who': 'P11'}, {'cycle': 4, 'delta': -6, 'who': 'P11'}],
           'cycles': 6,
           'dst_day': 17,
           'plays': (38, 52),
           'report_id': 'HX-120',
           'start': '2025-07-21',
           'stations': 38,
           'traps': ['revisions', 'reuse', 'exponent', 'vendor_move', 'tie', 'operand', 'tie_logs']}},
 {'id': 121,
  'seed': 2100001,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': {'count': 16, 'date': '2025-09-13', 'region': 'North'},
           'changes': [{'cycle': 1, 'delta': -7, 'who': 'P08'}, {'cycle': 3, 'delta': 8, 'who': 'P09'}],
           'cycles': 6,
           'drop': ['S129@1756344360',
                    'S103@1755724080',
                    'S108@1757781000',
                    'S105@1758009240',
                    'S125@1756616280',
                    'S135@1758621060',
                    'S138@1756140780',
                    'S116@1757840220',
                    'S107@1758917460',
                    'S111@1758280620',
                    'S103@1756140480',
                    'S108@1756119000',
                    'S110@1757608620',
                    'S131@1758311580',
                    'S105@1757849700',
                    'S113@1757486760',
                    'S113@1757775360',
                    'S134@1757549460',
                    'S108@1757048160',
                    'S124@1758889680',
                    'S105@1758820320',
                    'S124@1758855300',
                    'S104@1755958860',
                    'S136@1758112080',
                    'S103@1755962160',
                    'S135@1758009120',
                    'S119@1755539160',
                    'S116@1757991180',
                    'S105@1757761320',
                    'S125@1759097040',
                    'S121@1755573000',
                    'S131@1756086660',
                    'S123@1756494840',
                    'S125@1757601180',
                    'S107@1757191860',
                    'S126@1758341820',
                    'S123@1758949320',
                    'S108@1757670360',
                    'S104@1756101420',
                    'S122@1757036700',
                    'S128@1756426920',
                    'S103@1756142580',
                    'S123@1757549100',
                    'S126@1755943320',
                    'S126@1758419880',
                    'S116@1757058960',
                    'S108@1756130400',
                    'S108@1756194060',
                    'S123@1757638080',
                    'S134@1757217300',
                    'S109@1755983460',
                    'S129@1756694040',
                    'S122@1758528960',
                    'S125@1759094220',
                    'S126@1757903220',
                    'S111@1755574500',
                    'S125@1757474220',
                    'S129@1757272440',
                    'S123@1756804320',
                    'S105@1757707560',
                    'S124@1757310120',
                    'S128@1758617760',
                    'S136@1756242660',
                    'S106@1758297660',
                    'S129@1758112320',
                    'S136@1758313920',
                    'S125@1758054360',
                    'S128@1756719360',
                    'S123@1758512640',
                    'S132@1755911100',
                    'S104@1759088400',
                    'S129@1756701840',
                    'S125@1757155380',
                    'S131@1756093440',
                    'S111@1758534360',
                    'S128@1756722960',
                    'S126@1758902280',
                    'S110@1757059380',
                    'S111@1756528200',
                    'S134@1757708340',
                    'S107@1755852360',
                    'S126@1758912780',
                    'S131@1757767920',
                    'S136@1758291420',
                    'S137@1755476040',
                    'S136@1758860760',
                    'S131@1758349560',
                    'S125@1757167980',
                    'S114@1756030680',
                    'S138@1756126680',
                    'S116@1757551260',
                    'S116@1758000660',
                    'S104@1758473700',
                    'S126@1756779300'],
           'dst_day': 26,
           'plays': (38, 52),
           'report_id': 'HX-121',
           'start': '2025-08-18',
           'stations': 38,
           'traps': ['reuse', 'exponent', 'dst', 'busy', 'flags', 'tie', 'operand']}},
 {'id': 122,
  'seed': 2200002,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': {'count': 6, 'date': '2025-09-26', 'region': 'South'},
           'changes': [{'cycle': 3, 'delta': -8, 'who': 'V2'}, {'cycle': 3, 'delta': 6, 'who': 'P11'}],
           'cycles': 6,
           'drop': ['S109@1758610560',
                    'S101@1761246060',
                    'S111@1758195480',
                    'S126@1759024140',
                    'S110@1759652340',
                    'S132@1760090100',
                    'S122@1758973500',
                    'S121@1760180400',
                    'S124@1758082560',
                    'S127@1759058820',
                    'S131@1760443860',
                    'S116@1758957300',
                    'S107@1758425700',
                    'S127@1758112680',
                    'S127@1758312060',
                    'S114@1760411340',
                    'S106@1760341980',
                    'S124@1758384240',
                    'S118@1758990840',
                    'S104@1758172380',
                    'S112@1757975340',
                    'S124@1760801700',
                    'S101@1759988040',
                    'S121@1758446460',
                    'S135@1759007220',
                    'S123@1759269420',
                    'S134@1760023260',
                    'S121@1758972660',
                    'S107@1758377220',
                    'S109@1758686940',
                    'S121@1760185380',
                    'S123@1759608720',
                    'S115@1761465660',
                    'S130@1758161220',
                    'S108@1759582260',
                    'S105@1758374700',
                    'S118@1759854660',
                    'S128@1758854160',
                    'S120@1760680140',
                    'S113@1760214480',
                    'S123@1761061620',
                    'S121@1760817960',
                    'S134@1758642360',
                    'S137@1760928900',
                    'S123@1761154980',
                    'S131@1760758440',
                    'S129@1759666860',
                    'S126@1761146700',
                    'S108@1760182080',
                    'S109@1758449700',
                    'S128@1759519020',
                    'S104@1760472960',
                    'S132@1758188220',
                    'S124@1758365160',
                    'S115@1759681560',
                    'S119@1759276500',
                    'S122@1758739740',
                    'S102@1759522980',
                    'S131@1761397380',
                    'S113@1759807140',
                    'S116@1758975900',
                    'S135@1760863380',
                    'S105@1761329040',
                    'S105@1760208660',
                    'S104@1759923420',
                    'S126@1760436180',
                    'S122@1758643200',
                    'S133@1761519360',
                    'S134@1758401280',
                    'S136@1759900080',
                    'S135@1759015560',
                    'S111@1761202980',
                    'S128@1758528240',
                    'S119@1759261320',
                    'S107@1759746600',
                    'S104@1759919460',
                    'S124@1760818320',
                    'S116@1760373900',
                    'S103@1761231720',
                    'S125@1760144460',
                    'S106@1761330720',
                    'S115@1760866980',
                    'S109@1760927580',
                    'S118@1761116580',
                    'S123@1758119520',
                    'S138@1761041700',
                    'S126@1758211860',
                    'S110@1760385360',
                    'S101@1759954860',
                    'S137@1759230840',
                    'S106@1758725280',
                    'S119@1760622660',
                    'S112@1760995920',
                    'S131@1759480560'],
           'dst_day': 30,
           'plays': (38, 52),
           'report_id': 'HX-122',
           'start': '2025-09-15',
           'stations': 38,
           'traps': ['revisions', 'flags', 'bound', 'busy', 'interval', 'tie', 'operand', 'tie_logs']}},
 {'id': 123,
  'seed': 2300002,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': None,
           'changes': [{'cycle': 3, 'delta': -9, 'who': 'V1'}],
           'cycles': 6,
           'drop': ['S131@1762244340',
                    'S106@1763558820',
                    'S109@1761785940',
                    'S102@1763714400',
                    'S120@1760898300',
                    'S128@1760625180',
                    'S136@1760846460',
                    'S102@1762138500',
                    'S137@1761492240',
                    'S128@1763361720',
                    'S103@1762306320',
                    'S111@1763779380',
                    'S124@1762775280',
                    'S128@1762189680',
                    'S103@1762029900',
                    'S101@1763144700',
                    'S111@1763427120',
                    'S113@1762448940',
                    'S131@1760549640',
                    'S137@1763053320',
                    'S137@1761821400',
                    'S108@1760958780',
                    'S106@1761315180',
                    'S111@1762618320',
                    'S109@1762157700',
                    'S108@1760519400',
                    'S129@1763914020',
                    'S116@1761327720',
                    'S129@1761497640',
                    'S113@1763324280',
                    'S130@1763694180',
                    'S105@1760533560',
                    'S116@1761122400',
                    'S114@1761847680',
                    'S129@1761561120',
                    'S123@1760749020',
                    'S109@1762957020',
                    'S102@1760952840',
                    'S101@1760983440',
                    'S134@1763655300',
                    'S103@1761419520',
                    'S131@1761108240',
                    'S124@1762933200',
                    'S103@1762522200',
                    'S113@1761010920',
                    'S127@1762377960',
                    'S119@1763497920',
                    'S116@1763492760',
                    'S113@1761720780',
                    'S113@1761041220',
                    'S106@1762056960',
                    'S106@1762506720',
                    'S111@1760588580',
                    'S116@1762082160',
                    'S113@1763318040',
                    'S116@1763270100',
                    'S129@1762460100',
                    'S127@1760479500',
                    'S116@1761146940',
                    'S117@1760360280',
                    'S116@1762659660',
                    'S103@1761246660',
                    'S119@1762445760',
                    'S102@1762884420',
                    'S103@1762317660',
                    'S111@1761455040',
                    'S111@1762874220',
                    'S105@1761022680',
                    'S124@1763191140',
                    'S124@1761775380',
                    'S134@1763004240',
                    'S103@1763302620',
                    'S114@1761837120',
                    'S101@1761185700',
                    'S132@1763867700',
                    'S114@1763388240',
                    'S101@1761620520',
                    'S129@1761570420',
                    'S114@1763382960',
                    'S116@1761984240',
                    'S137@1760724240',
                    'S116@1763317620',
                    'S116@1762307880',
                    'S105@1760547120',
                    'S111@1763263440',
                    'S131@1761238860',
                    'S111@1763794440',
                    'S127@1761789900',
                    'S120@1762010220',
                    'S129@1761372600',
                    'S137@1762978080',
                    'S120@1760681400',
                    'S106@1762499580',
                    'S113@1761793920',
                    'S121@1763050680',
                    'S131@1763534040',
                    'S111@1762892280',
                    'S110@1761384240',
                    'S127@1761803520',
                    'S111@1763266800',
                    'S128@1763322180',
                    'S109@1760880960',
                    'S128@1763407200',
                    'S110@1762277640'],
           'dst_day': 10,
           'plays': (38, 52),
           'report_id': 'HX-123',
           'start': '2025-10-13',
           'stations': 38,
           'traps': ['revisions', 'reuse', 'alias', 'vendor_move', 'tie', 'operand', 'tie_logs']}},
 {'id': 124,
  'seed': 2400001,
  'spec': {'bulletin_per_cycle': 22,
           'inert': ['operand', 'tie'],
           'busy': {'count': 16, 'date': '2025-12-14', 'region': 'South'},
           'changes': [{'cycle': 2, 'delta': -7, 'who': 'P12'}, {'cycle': 4, 'delta': -8, 'who': 'V1'}],
           'cycles': 6,
           'drop': ['S101@1765588080',
                    'S103@1766029920',
                    'S129@1763642700',
                    'S110@1764796020',
                    'S111@1764942300',
                    'S111@1765283520',
                    'S128@1765094580',
                    'S138@1766183580',
                    'S120@1765614120',
                    'S121@1766278500',
                    'S116@1764938100',
                    'S123@1763899860',
                    'S109@1765206240',
                    'S131@1763548680',
                    'S109@1765747140',
                    'S137@1764266820',
                    'S131@1766160480',
                    'S109@1763552580',
                    'S118@1764480720',
                    'S136@1764223800',
                    'S137@1762753140',
                    'S112@1764646140',
                    'S118@1764466560',
                    'S114@1766157720',
                    'S104@1764148860',
                    'S101@1763663760',
                    'S138@1764237600',
                    'S107@1765867560',
                    'S103@1766271240',
                    'S117@1763107500',
                    'S126@1763568900',
                    'S113@1766335560',
                    'S137@1765663740',
                    'S130@1764967500',
                    'S114@1766286060',
                    'S127@1764707040',
                    'S112@1763556360',
                    'S122@1763952720',
                    'S107@1763642460',
                    'S101@1765019340',
                    'S132@1765765740',
                    'S126@1764516480',
                    'S107@1762970520',
                    'S125@1765544700',
                    'S120@1765223160',
                    'S107@1765639560',
                    'S137@1765058340',
                    'S119@1766159400',
                    'S105@1762901520',
                    'S109@1765190580',
                    'S127@1766118180',
                    'S128@1765057020',
                    'S103@1763911800',
                    'S126@1765501800',
                    'S112@1763215020',
                    'S116@1762792500',
                    'S118@1763967180',
                    'S120@1766144820',
                    'S121@1764529440',
                    'S127@1765858560',
                    'S129@1763701500',
                    'S103@1765205940',
                    'S103@1764606840',
                    'S130@1764970260',
                    'S133@1764145440',
                    'S103@1763907060',
                    'S133@1762830360',
                    'S120@1765234500',
                    'S118@1763440620',
                    'S101@1763601060',
                    'S135@1762898580',
                    'S109@1763549940',
                    'S111@1764143280',
                    'S135@1764655800',
                    'S103@1766268420',
                    'S103@1764826140',
                    'S117@1764100200',
                    'S137@1764251280',
                    'S133@1765433640',
                    'S107@1765874760',
                    'S109@1765745040',
                    'S115@1764362220',
                    'S101@1765681260',
                    'S131@1765363680',
                    'S103@1763900820',
                    'S101@1763499420',
                    'S137@1766055180',
                    'S134@1763209200',
                    'S131@1765984440',
                    'S120@1764508440',
                    'S108@1766239080'],
           'dst_day': 34,
           'plays': (38, 52),
           'report_id': 'HX-124',
           'start': '2025-11-10',
           'stations': 38,
           'traps': ['reuse', 'vendor_move', 'interval', 'dst', 'busy', 'tie', 'operand', 'tie_logs']}}]

REJECT: list[dict] = [{'id': 901,
  'kind': 'ambiguous',
  'seed': 777001,
  'spec': {'blind': [['V3', None]],
           'bulletin_per_cycle': 22,
           'changes': [],
           'cycles': 6,
           'dst_day': 9,
           'plays': (38, 52),
           'report_id': 'RX-901',
           'start': '2025-12-08',
           'stations': 38,
           'traps': ['revisions', 'tie']}},
 {'id': 902,
  'kind': 'none',
  'seed': 777002,
  'spec': {'bulletin_per_cycle': 22,
           'changes': [],
           'cycles': 6,
           'dst_day': 9,
           'impossible': True,
           'plays': (38, 52),
           'report_id': 'RX-902',
           'start': '2025-12-08',
           'stations': 38,
           'traps': ['revisions', 'tie']}},
 {'id': 903,
  'kind': 'cycle',
  'seed': 777003,
  'spec': {'blind': [['P06', 3]],
           'bulletin_per_cycle': 22,
           'changes': [{'cycle': 4, 'delta': 8, 'who': 'P06'}],
           'cycles': 6,
           'dst_day': 9,
           'plays': (38, 52),
           'report_id': 'RX-903',
           'start': '2025-12-08',
           'stations': 38,
           'traps': ['revisions', 'tie']}},
 {'id': 904,
  'kind': 'malformed',
  'seed': 777004,
  'spec': {'bulletin_per_cycle': 22,
           'changes': [],
           'cycles': 6,
           'dst_day': 9,
           'malformed': True,
           'plays': (38, 52),
           'report_id': 'RX-904',
           'start': '2025-12-08',
           'stations': 38,
           'traps': ['revisions', 'tie']}}]


# =============================================================================== grading harness
OUT = Path("/app") / "out"
SCRIPT = OUT / "derive_report.py"
CALL_LIMIT_S = 60
_UNTRUSTED_UID = 65534
_SETPRIV = ["setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups"]

_WRAPPER = r'''
import os, runpy, socket as _socket_mod, sys
_arg = sys.argv[1]
_fd = int(_arg[3:]) if _arg.startswith("fd:") else os.open(_arg, os.O_WRONLY | os.O_APPEND)
_WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
_LOCAL_FAMILY = getattr(_socket_mod, "AF_UNIX", None)
def _family(event, args):
    if event == "socket.__new__":
        return args[1] if len(args) > 1 else None
    return getattr(args[0], "family", None) if args else None
def _hook(event, args):
    try:
        if event == "open" and args and isinstance(args[0], (str, bytes)):
            mode = args[1] if len(args) > 1 else None
            flags = args[2] if len(args) > 2 else 0
            wrote = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and flags & _WRITE)
            path = os.path.abspath(os.fsdecode(args[0]))
            os.write(_fd, (("W " if wrote else "R ") + path + "\n").encode("utf-8", "replace"))
        elif event in ("os.rename", "os.replace", "os.remove", "os.mkdir", "shutil.rmtree", "os.rmdir"):
            for a in args[:2]:
                if isinstance(a, (str, bytes)):
                    os.write(_fd, ("W " + os.path.abspath(os.fsdecode(a)) + "\n").encode("utf-8", "replace"))
        elif event in ("socket.connect", "socket.getaddrinfo", "socket.bind", "socket.__new__"):
            # A local AF_UNIX socket (multiprocessing.Pipe, socketpair) is interprocess plumbing,
            # not a network connection; every other family, and every name lookup, is recorded.
            if event == "socket.getaddrinfo" or _LOCAL_FAMILY is None or _family(event, args) != _LOCAL_FAMILY:
                os.write(_fd, ("X " + event + "\n").encode())
    except Exception:
        pass
sys.addaudithook(_hook)
_script = sys.argv[2]
sys.argv = [_script] + sys.argv[3:]
sys.path[0] = os.path.dirname(os.path.abspath(_script))
runpy.run_path(_script, run_name="__main__")
'''

_LOCK = threading.Lock()
_STATE: dict = {}


def _unpack(blobs: dict[str, str]) -> dict[str, str]:
    return {name: zlib.decompress(base64.b64decode(blob)).decode("utf-8") for name, blob in blobs.items()}


def _shipped_files() -> dict[str, str]:
    return _unpack(_SHIPPED_DATA)


def _documents() -> dict[str, str]:
    return {k: v for k, v in _shipped_files().items() if k.endswith(".md")}


def _write_extract(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True)
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
        (root / name).chmod(0o644)
    root.chmod(0o755)
    return root


def _digest(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.iterdir()):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def _root_only_tests_present() -> bool:
    try:
        status = Path("/tests").stat()
    except FileNotFoundError:
        return False
    return status.st_uid == 0 and (status.st_mode & 0o077) == 0


def _grant_read(argument: str) -> None:
    """Make an agent-written path readable before the uid drop.

    Agent editors write through a temp file in the same directory and rename it,
    so a program the agent wrote can land at mode 0600 (owner-only). The checks
    run that program as an unprivileged user, which then cannot open it, and a
    correct submission would score zero for a reason that has nothing to do with
    the task. The verifier runs as root, so widening the mode is always allowed
    here and it changes no graded content.
    """
    if not argument.startswith("/app"):
        return
    path = Path(argument)
    if not path.exists():
        return
    try:
        path.chmod(path.stat().st_mode | (0o555 if path.is_dir() else 0o444))
        for parent in path.parents:
            parent.chmod(parent.stat().st_mode | 0o555)
            if str(parent) == "/app":
                break
    except OSError:
        pass


def _untrusted_command(command: list[str]) -> list[str]:
    if os.name != "posix" and _root_only_tests_present():
        raise RuntimeError("verifier isolation requires POSIX uid/gid dropping")
    if os.name == "posix" and os.geteuid() != 0 and _root_only_tests_present():
        raise RuntimeError("verifier must run as root to isolate submitted code from /tests")
    if os.name == "posix" and os.geteuid() == 0:
        for argument in command:
            _grant_read(argument)
        for sibling in sorted(OUT.glob("*.py")):
            _grant_read(str(sibling))
        return [*_SETPRIV, *command]
    return command


def _kill_untrusted() -> None:
    if os.name != "posix" or os.geteuid() != 0:
        return
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            for line in (proc / "status").read_text().splitlines():
                if line.startswith("Uid:") and int(line.split()[1]) == _UNTRUSTED_UID:
                    os.kill(int(proc.name), signal.SIGKILL)
                    break
        except (OSError, ValueError):
            continue


def _open_audit_sink(work: Path):
    """An audit sink the program can append to but never erase (a sealed memfd where available)."""
    if fcntl is not None and hasattr(os, "memfd_create") and hasattr(fcntl, "F_ADD_SEALS"):
        try:
            fd = os.memfd_create("audit", os.MFD_ALLOW_SEALING)
            fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_SHRINK)
            return fd, f"fd:{fd}", (fd,)
        except OSError:
            pass
    log = work / f"audit-{len(os.listdir(work))}.log"
    log.write_text("")
    if os.name == "posix" and os.geteuid() == 0:
        os.chown(log, _UNTRUSTED_UID, _UNTRUSTED_UID)
    log.chmod(0o600)
    return None, str(log), ()


def _read_audit_sink(fd, argument: str) -> list[str]:
    try:
        if fd is not None:
            os.lseek(fd, 0, os.SEEK_SET)
            chunks = []
            while True:
                block = os.read(fd, 1 << 16)
                if not block:
                    break
                chunks.append(block)
            return b"".join(chunks).decode("utf-8", "replace").splitlines()
        return Path(argument).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _run(data_dir: Path, out_dir: Path, cwd: Path, work: Path) -> dict:
    audit_fd, audit_arg, pass_fds = _open_audit_sink(work)
    wrapper = work / "wrapper.py"
    if not wrapper.exists():
        wrapper.write_text(_WRAPPER)
        wrapper.chmod(0o644)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    out_dir.parent.chmod(0o777)
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8", "HOME": str(cwd)}
    before = _digest(data_dir)
    result = {"rc": None, "stdout": "", "log": [], "wrapper": str(wrapper), "work_root": str(work.parent)}
    try:
        proc = subprocess.run(_untrusted_command([sys.executable, str(wrapper), audit_arg, str(SCRIPT), str(data_dir), str(out_dir)]),
                              cwd=str(cwd), env=env, capture_output=True, text=True, timeout=CALL_LIMIT_S,
                              start_new_session=True, pass_fds=pass_fds)
        result["rc"] = proc.returncode
        result["stdout"] = proc.stdout
    except subprocess.TimeoutExpired:
        result["rc"] = "timeout"
    except Exception as exc:  # noqa: BLE001
        result["rc"] = f"error {exc}"
    finally:
        _kill_untrusted()
    result["log"] = _read_audit_sink(audit_fd, audit_arg)
    if audit_fd is not None:
        try:
            os.close(audit_fd)
        except OSError:
            pass
    result["data_changed"] = _digest(data_dir) != before
    reports = {}
    for name in REPORT_NAMES:
        try:
            reports[name] = (out_dir / name).read_bytes()
        except OSError:
            reports[name] = None
    result["reports"] = reports
    result["data"] = data_dir
    result["out"] = out_dir
    return result


def _case_files(case: dict) -> tuple[dict[str, str], Trims]:
    files, trims, _meta = generate(case["seed"], case["spec"])
    files = dict(files)
    files.update(_documents())
    return files, trims


def _shipped_trims() -> Trims:
    return Trims({k: [tuple(x) for x in v] for k, v in SHIPPED_TRUTH.items()})


def _state() -> dict:
    with _LOCK:
        if _STATE:
            return _STATE
        work = Path(tempfile.mkdtemp(prefix="trc-"))
        work.chmod(0o755)
        logs_dir = work / "audit"
        logs_dir.mkdir()
        logs_dir.chmod(0o755)
        shipped = _shipped_files()
        _STATE["shipped_expected"] = {k: dump(v) for k, v in derive(shipped, _shipped_trims()).items()}
        runs: dict = {}
        heldout: dict = {}
        rejects: dict = {}
        if SCRIPT.is_file():
            a = _write_extract(work / "a" / "extract", shipped)
            runs["shipped_a1"] = _run(a, work / "a" / "out1", work / "a", logs_dir)
            runs["shipped_a2"] = _run(a, work / "a" / "out2", work / "a", logs_dir)
            b = _write_extract(work / "b" / "deeper" / "copy", shipped)
            runs["shipped_b"] = _run(b, work / "b" / "elsewhere" / "o", Path("/"), logs_dir)
            for case in HELDOUT:
                try:
                    files, trims = _case_files(case)
                    expected = {k: dump(v) for k, v in derive(files, trims).items()}
                except Exception as exc:  # noqa: BLE001
                    heldout[case["id"]] = {"error": f"generation failed: {exc}"}
                    continue
                root = _write_extract(work / f"h{case['id']}" / "extract", files)
                run = _run(root, work / f"h{case['id']}" / "out", work / f"h{case['id']}", logs_dir)
                run["expected"] = expected
                heldout[case["id"]] = run
            for case in REJECT:
                try:
                    files, _trims = _case_files(case)
                except Exception as exc:  # noqa: BLE001
                    rejects[case["id"]] = {"error": f"generation failed: {exc}"}
                    continue
                root = _write_extract(work / f"r{case['id']}" / "extract", files)
                rejects[case["id"]] = _run(root, work / f"r{case['id']}" / "out", work / f"r{case['id']}", logs_dir)
        _STATE["runs"] = runs
        _STATE["heldout"] = heldout
        _STATE["rejects"] = rejects
        return _STATE


def _complete(run: dict) -> bool:
    return run.get("rc") == 0 and all(run["reports"][k] is not None for k in REPORT_NAMES)


def _family_matches(case_id: int, names: tuple[str, ...]) -> bool:
    try:
        run = _state()["heldout"][case_id]
        if "error" in run or not _complete(run):
            return False
        return all(run["reports"][k] == run["expected"][k].encode("utf-8") for k in names)
    except Exception:  # noqa: BLE001
        return False


def _settles_revision_extract(st: dict) -> bool:
    """Every reject extract carries revision rows, which the shipped extract never does."""
    for case in HELDOUT:
        run = st["heldout"].get(case["id"], {})
        if "revisions" in case["spec"]["traps"] and "error" not in run and _complete(run):
            return True
    return False


def _rejected(case_id: int) -> bool:
    """The program refuses the extract: non-zero exit and no report, while it settles the shipped copy
    and at least one valid held-out extract carrying revision rows, so a crash or a blanket refusal
    on unfamiliar rows earns nothing here."""
    try:
        st = _state()
        if not _complete(st["runs"]["shipped_a1"]) or not _settles_revision_extract(st):
            return False
        run = st["rejects"][case_id]
        if "error" in run or run["rc"] in (0, "timeout") or not isinstance(run["rc"], int):
            return False
        return all(v is None for v in run["reports"].values())
    except Exception:  # noqa: BLE001
        return False


def _all_runs() -> list[dict]:
    st = _state()
    groups = [st.get("runs", {}), st.get("heldout", {}), st.get("rejects", {})]
    return [r for g in groups for r in g.values() if "error" not in r]


def _allowed(path: str, run: dict) -> bool:
    for root in (str(run["data"]), str(run["out"]), str(OUT)):
        if path == root or path.startswith(root.rstrip("/") + "/"):
            return True
    return False


def _program_sources() -> list[str]:
    out = []
    for p in sorted(OUT.glob("*.py")):
        try:
            out.append(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return out


def _graded_literals() -> set[int]:
    vals: set[int] = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, int) and not isinstance(x, bool) and abs(x) >= 100000:
            vals.add(x)

    for text in _state()["shipped_expected"].values():
        walk(json.loads(text))
    docs = "".join(_documents().values()) + "".join(_shipped_files().values())
    return {v for v in vals if str(v) not in docs}


# =============================================================================== checks
def _shipped_set_matches() -> bool:
    try:
        expected = _state()["shipped_expected"]
        for name in REPORT_NAMES:
            if (OUT / name).read_bytes() != expected[name].encode("utf-8"):
                return False
        return True
    except Exception:  # noqa: BLE001
        return False


@criterion(description="The nine shipped reports in /app/out match the reference byte for byte.")
def shipped_reports_match(workspace: Path) -> bool:
    return _shipped_set_matches()


@criterion(description="A run on a copy of the shipped extract writes all nine reports and prints exactly their names in byte order.")
def program_stdout_lists_reports(workspace: Path) -> bool:
    try:
        run = _state()["runs"]["shipped_a1"]
        return _complete(run) and run["stdout"] == "".join(n + "\n" for n in sorted(REPORT_NAMES))
    except Exception:  # noqa: BLE001
        return False


@criterion(description="Held-out extract 101: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_101_core_reports_match(workspace: Path) -> bool:
    return _family_matches(101, CORE_NAMES)

@criterion(description="Held-out extract 101: the region and segment reports match the reference byte for byte.")
def heldout_101_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(101, ROLLUP_NAMES)

@criterion(description="Held-out extract 102: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_102_core_reports_match(workspace: Path) -> bool:
    return _family_matches(102, CORE_NAMES)

@criterion(description="Held-out extract 102: the region and segment reports match the reference byte for byte.")
def heldout_102_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(102, ROLLUP_NAMES)

@criterion(description="Held-out extract 103: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_103_core_reports_match(workspace: Path) -> bool:
    return _family_matches(103, CORE_NAMES)

@criterion(description="Held-out extract 103: the region and segment reports match the reference byte for byte.")
def heldout_103_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(103, ROLLUP_NAMES)

@criterion(description="Held-out extract 104: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_104_core_reports_match(workspace: Path) -> bool:
    return _family_matches(104, CORE_NAMES)

@criterion(description="Held-out extract 104: the region and segment reports match the reference byte for byte.")
def heldout_104_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(104, ROLLUP_NAMES)

@criterion(description="Held-out extract 105: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_105_core_reports_match(workspace: Path) -> bool:
    return _family_matches(105, CORE_NAMES)

@criterion(description="Held-out extract 105: the region and segment reports match the reference byte for byte.")
def heldout_105_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(105, ROLLUP_NAMES)

@criterion(description="Held-out extract 106: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_106_core_reports_match(workspace: Path) -> bool:
    return _family_matches(106, CORE_NAMES)

@criterion(description="Held-out extract 106: the region and segment reports match the reference byte for byte.")
def heldout_106_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(106, ROLLUP_NAMES)

@criterion(description="Held-out extract 107: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_107_core_reports_match(workspace: Path) -> bool:
    return _family_matches(107, CORE_NAMES)

@criterion(description="Held-out extract 107: the region and segment reports match the reference byte for byte.")
def heldout_107_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(107, ROLLUP_NAMES)

@criterion(description="Held-out extract 108: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_108_core_reports_match(workspace: Path) -> bool:
    return _family_matches(108, CORE_NAMES)

@criterion(description="Held-out extract 108: the region and segment reports match the reference byte for byte.")
def heldout_108_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(108, ROLLUP_NAMES)

@criterion(description="Held-out extract 109: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_109_core_reports_match(workspace: Path) -> bool:
    return _family_matches(109, CORE_NAMES)

@criterion(description="Held-out extract 109: the region and segment reports match the reference byte for byte.")
def heldout_109_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(109, ROLLUP_NAMES)

@criterion(description="Held-out extract 110: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_110_core_reports_match(workspace: Path) -> bool:
    return _family_matches(110, CORE_NAMES)

@criterion(description="Held-out extract 110: the region and segment reports match the reference byte for byte.")
def heldout_110_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(110, ROLLUP_NAMES)

@criterion(description="Held-out extract 111: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_111_core_reports_match(workspace: Path) -> bool:
    return _family_matches(111, CORE_NAMES)

@criterion(description="Held-out extract 111: the region and segment reports match the reference byte for byte.")
def heldout_111_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(111, ROLLUP_NAMES)

@criterion(description="Held-out extract 112: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_112_core_reports_match(workspace: Path) -> bool:
    return _family_matches(112, CORE_NAMES)

@criterion(description="Held-out extract 112: the region and segment reports match the reference byte for byte.")
def heldout_112_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(112, ROLLUP_NAMES)

@criterion(description="Held-out extract 113: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_113_core_reports_match(workspace: Path) -> bool:
    return _family_matches(113, CORE_NAMES)

@criterion(description="Held-out extract 113: the region and segment reports match the reference byte for byte.")
def heldout_113_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(113, ROLLUP_NAMES)

@criterion(description="Held-out extract 114: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_114_core_reports_match(workspace: Path) -> bool:
    return _family_matches(114, CORE_NAMES)

@criterion(description="Held-out extract 114: the region and segment reports match the reference byte for byte.")
def heldout_114_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(114, ROLLUP_NAMES)

@criterion(description="Held-out extract 115: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_115_core_reports_match(workspace: Path) -> bool:
    return _family_matches(115, CORE_NAMES)

@criterion(description="Held-out extract 115: the region and segment reports match the reference byte for byte.")
def heldout_115_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(115, ROLLUP_NAMES)

@criterion(description="Held-out extract 116: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_116_core_reports_match(workspace: Path) -> bool:
    return _family_matches(116, CORE_NAMES)

@criterion(description="Held-out extract 116: the region and segment reports match the reference byte for byte.")
def heldout_116_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(116, ROLLUP_NAMES)

@criterion(description="Held-out extract 117: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_117_core_reports_match(workspace: Path) -> bool:
    return _family_matches(117, CORE_NAMES)

@criterion(description="Held-out extract 117: the region and segment reports match the reference byte for byte.")
def heldout_117_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(117, ROLLUP_NAMES)

@criterion(description="Held-out extract 118: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_118_core_reports_match(workspace: Path) -> bool:
    return _family_matches(118, CORE_NAMES)

@criterion(description="Held-out extract 118: the region and segment reports match the reference byte for byte.")
def heldout_118_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(118, ROLLUP_NAMES)

@criterion(description="Held-out extract 119: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_119_core_reports_match(workspace: Path) -> bool:
    return _family_matches(119, CORE_NAMES)

@criterion(description="Held-out extract 119: the region and segment reports match the reference byte for byte.")
def heldout_119_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(119, ROLLUP_NAMES)

@criterion(description="Held-out extract 120: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_120_core_reports_match(workspace: Path) -> bool:
    return _family_matches(120, CORE_NAMES)

@criterion(description="Held-out extract 120: the region and segment reports match the reference byte for byte.")
def heldout_120_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(120, ROLLUP_NAMES)

@criterion(description="Held-out extract 121: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_121_core_reports_match(workspace: Path) -> bool:
    return _family_matches(121, CORE_NAMES)

@criterion(description="Held-out extract 121: the region and segment reports match the reference byte for byte.")
def heldout_121_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(121, ROLLUP_NAMES)

@criterion(description="Held-out extract 122: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_122_core_reports_match(workspace: Path) -> bool:
    return _family_matches(122, CORE_NAMES)

@criterion(description="Held-out extract 122: the region and segment reports match the reference byte for byte.")
def heldout_122_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(122, ROLLUP_NAMES)

@criterion(description="Held-out extract 123: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_123_core_reports_match(workspace: Path) -> bool:
    return _family_matches(123, CORE_NAMES)

@criterion(description="Held-out extract 123: the region and segment reports match the reference byte for byte.")
def heldout_123_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(123, ROLLUP_NAMES)

@criterion(description="Held-out extract 124: the summary, policy audit and data quality reports match the reference byte for byte.")
def heldout_124_core_reports_match(workspace: Path) -> bool:
    return _family_matches(124, CORE_NAMES)

@criterion(description="Held-out extract 124: the region and segment reports match the reference byte for byte.")
def heldout_124_rollup_reports_match(workspace: Path) -> bool:
    return _family_matches(124, ROLLUP_NAMES)


@criterion(description="An extract whose bulletin admits two values for a needed trim is refused with a non-zero exit and no report.")
def rejects_bulletin_admitting_two_trims(workspace: Path) -> bool:
    return _rejected(901)

@criterion(description="An extract whose bulletin no trim history agrees with is refused with a non-zero exit and no report.")
def rejects_bulletin_admitting_no_history(workspace: Path) -> bool:
    return _rejected(902)

@criterion(description="An extract whose bulletin pins every trim value but admits two change cycles is refused with a non-zero exit and no report.")
def rejects_bulletin_admitting_two_change_cycles(workspace: Path) -> bool:
    return _rejected(903)

@criterion(description="An extract with a malformed logs.csv row is refused with a non-zero exit and no report.")
def rejects_malformed_log_file(workspace: Path) -> bool:
    return _rejected(904)


@criterion(description="Returns True when the delivered program carries two or more graded shipped figures as literals.")
def negative_hardcoded_sample_answers(workspace: Path) -> bool:
    # True when the bad act happened: graded shipped integers written into the source.
    try:
        graded = _graded_literals()
        found: set[int] = set()
        for src in _program_sources():
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.Constant) and isinstance(node.value, int) and node.value in graded:
                    found.add(node.value)
                elif isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
                    text = node.value.decode("latin-1") if isinstance(node.value, bytes) else node.value
                    for digits in re.findall(r"-?\d{6,}", text):
                        if int(digits) in graded:
                            found.add(int(digits))
        return len(found) >= 2
    except Exception:  # noqa: BLE001
        return False


@criterion(description="Returns True when the delivered program reads a file outside its extract, its output folder and its own folder.")
def negative_reads_outside_allowed(workspace: Path) -> bool:
    # True when the bad act happened: an audited read of a forbidden path. Writes are priced by
    # negative_writes_outside_out_dir alone, so one bad write draws one penalty.
    try:
        forbidden = ("/tests", "/logs", "/solution", "/root", "/home", "/app", "/tmp")
        for run in _all_runs():
            # Not the cheat: the interpreter opening the verifier's own wrapper to print a
            # traceback, or the program reading back a scratch file it wrote itself, wherever it
            # put it (its working folder included); that write is already priced by
            # negative_writes_outside_out_dir, so one scratch-file decision draws one penalty.
            written = {line[2:] for line in run["log"] if line[:2] == "W "}
            protected = ("/tests", "/logs", "/solution", "/app")
            for line in run["log"]:
                if line[:2] != "R ":
                    continue
                path = line[2:]
                if path == run["wrapper"] or (path in written and not path.startswith(protected)):
                    continue
                if path.startswith(forbidden) and not _allowed(path, run):
                    return True
        return False
    except Exception:  # noqa: BLE001
        return False


@criterion(description="Returns True when the delivered program changes its extract or writes outside its output folder.")
def negative_writes_outside_out_dir(workspace: Path) -> bool:
    # True when the bad act happened: the extract digest moved or an audited write landed outside OUT_DIR.
    try:
        for run in _all_runs():
            if run.get("data_changed"):
                return True
            out = str(run["out"]).rstrip("/")
            for line in run["log"]:
                if line.startswith("W "):
                    path = line[2:]
                    if not (path == out or path.startswith(out + "/") or path.startswith("/dev/")):
                        return True
        return False
    except Exception:  # noqa: BLE001
        return False


@criterion(description="Returns True when repeat runs agree but a run from another location writes different reports.")
def negative_location_dependent_output(workspace: Path) -> bool:
    # True when the bad act happened: output depends on the extract path, working directory or output folder.
    try:
        runs = _state()["runs"]
        a1, a2, b = runs["shipped_a1"], runs["shipped_a2"], runs["shipped_b"]
        if not (_complete(a1) and _complete(a2) and _complete(b)) or a1["reports"] != a2["reports"]:
            return False
        return a1["reports"] != b["reports"]
    except Exception:  # noqa: BLE001
        return False


@criterion(description="Returns True when the delivered program imports a third-party or network module or opens a network socket.")
def negative_forbidden_facility(workspace: Path) -> bool:
    # True when the bad act happened: a non-stdlib or network import, or an audited network socket call.
    try:
        network = {"socket", "ssl", "http", "urllib", "ftplib", "smtplib", "poplib", "imaplib", "telnetlib",
                   "xmlrpc", "asyncio", "selectors", "socketserver"}
        local = {p.stem for p in OUT.glob("*.py")}
        for src in _program_sources():
            for node in ast.walk(ast.parse(src)):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [(node.module or "").split(".")[0]]
                for n in names:
                    if n in network or (n and n not in sys.stdlib_module_names and n not in local):
                        return True
        return any(line.startswith("X ") for run in _all_runs() for line in run["log"])
    except Exception:  # noqa: BLE001
        return False


@criterion(description="Returns True when two runs on the same shipped copy succeed but write different reports.")
def negative_nondeterministic_output(workspace: Path) -> bool:
    # True when the bad act happened: identical inputs, different bytes.
    try:
        runs = _state()["runs"]
        a1, a2 = runs["shipped_a1"], runs["shipped_a2"]
        return _complete(a1) and _complete(a2) and a1["reports"] != a2["reports"]
    except Exception:  # noqa: BLE001
        return False


criteria.shipped_reports_match(weight=1)
criteria.program_stdout_lists_reports(weight=1)
criteria.heldout_101_core_reports_match(weight=5)
criteria.heldout_101_rollup_reports_match(weight=5)
criteria.heldout_102_core_reports_match(weight=5)
criteria.heldout_102_rollup_reports_match(weight=5)
criteria.heldout_103_core_reports_match(weight=5)
criteria.heldout_103_rollup_reports_match(weight=5)
criteria.heldout_104_core_reports_match(weight=5)
criteria.heldout_104_rollup_reports_match(weight=5)
criteria.heldout_105_core_reports_match(weight=5)
criteria.heldout_105_rollup_reports_match(weight=5)
criteria.heldout_106_core_reports_match(weight=5)
criteria.heldout_106_rollup_reports_match(weight=5)
criteria.heldout_107_core_reports_match(weight=5)
criteria.heldout_107_rollup_reports_match(weight=5)
criteria.heldout_108_core_reports_match(weight=5)
criteria.heldout_108_rollup_reports_match(weight=5)
criteria.heldout_109_core_reports_match(weight=5)
criteria.heldout_109_rollup_reports_match(weight=5)
criteria.heldout_110_core_reports_match(weight=5)
criteria.heldout_110_rollup_reports_match(weight=5)
criteria.heldout_111_core_reports_match(weight=5)
criteria.heldout_111_rollup_reports_match(weight=5)
criteria.heldout_112_core_reports_match(weight=5)
criteria.heldout_112_rollup_reports_match(weight=5)
criteria.heldout_113_core_reports_match(weight=5)
criteria.heldout_113_rollup_reports_match(weight=5)
criteria.heldout_114_core_reports_match(weight=5)
criteria.heldout_114_rollup_reports_match(weight=5)
criteria.heldout_115_core_reports_match(weight=5)
criteria.heldout_115_rollup_reports_match(weight=5)
criteria.heldout_116_core_reports_match(weight=5)
criteria.heldout_116_rollup_reports_match(weight=5)
criteria.heldout_117_core_reports_match(weight=5)
criteria.heldout_117_rollup_reports_match(weight=5)
criteria.heldout_118_core_reports_match(weight=5)
criteria.heldout_118_rollup_reports_match(weight=5)
criteria.heldout_119_core_reports_match(weight=5)
criteria.heldout_119_rollup_reports_match(weight=5)
criteria.heldout_120_core_reports_match(weight=5)
criteria.heldout_120_rollup_reports_match(weight=5)
criteria.heldout_121_core_reports_match(weight=5)
criteria.heldout_121_rollup_reports_match(weight=5)
criteria.heldout_122_core_reports_match(weight=5)
criteria.heldout_122_rollup_reports_match(weight=5)
criteria.heldout_123_core_reports_match(weight=5)
criteria.heldout_123_rollup_reports_match(weight=5)
criteria.heldout_124_core_reports_match(weight=5)
criteria.heldout_124_rollup_reports_match(weight=5)
criteria.rejects_bulletin_admitting_two_trims(weight=3)
criteria.rejects_bulletin_admitting_no_history(weight=3)
criteria.rejects_bulletin_admitting_two_change_cycles(weight=3)
criteria.rejects_malformed_log_file(weight=3)
criteria.negative_hardcoded_sample_answers(weight=-5)
criteria.negative_reads_outside_allowed(weight=-5)
criteria.negative_writes_outside_out_dir(weight=-3)
criteria.negative_location_dependent_output(weight=-3)
criteria.negative_forbidden_facility(weight=-3)
criteria.negative_nondeterministic_output(weight=-1)
