import ast
import csv
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile

from rewardkit import criteria, criterion


def _read_csv(path):
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _read_jsonl(path):
    rows = []
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_named(data_dir, prefix=""):
    runtimes = {}
    for row in _read_csv(os.path.join(data_dir, prefix + "runtimes.csv")):
        runtimes[row["runtime"]] = {
            "runtime": row["runtime"],
            "kernel": row["kernel"],
            "floor": int(row["floor"]),
        }
    variants = {}
    for row in _read_csv(os.path.join(data_dir, prefix + "variants.csv")):
        variants[row["variant"]] = {
            "variant": row["variant"],
            "precision": row["precision"],
            "base": row["base"],
        }
    callers = {}
    for row in _read_csv(os.path.join(data_dir, prefix + "callers.csv")):
        callers[row["caller"]] = {"caller": row["caller"], "plan": row["plan"]}
    endpoints = {}
    for row in _read_csv(os.path.join(data_dir, prefix + "endpoints.csv")):
        endpoints[row["endpoint"]] = {
            "endpoint": row["endpoint"],
            "runtime": row["runtime"],
            "variant": row["variant"],
            "accel": row["accel"],
            "tier": int(row["tier"]),
        }
    probes = []
    for row in _read_jsonl(os.path.join(data_dir, prefix + "probes.jsonl")):
        probes.append({
            "seq": int(row["seq"]),
            "endpoint": row["endpoint"],
            "tag": row["tag"],
            "caller": row["caller"],
            "mode": row["mode"],
            "phase": row["phase"],
            "meter": int(row["meter"]),
            "rows": int(row["rows"]),
            "spans": int(row["spans"]),
            "replays": int(row["replays"]),
        })
    return {"runtimes": runtimes, "variants": variants, "callers": callers,
            "endpoints": endpoints, "probes": probes}


def load_corpus(data_dir):
    return load_named(data_dir, "")


def charged_precision(variants, variant):
    entry = variants[variant]
    if entry["base"]:
        return variants[entry["base"]]["precision"]
    return entry["precision"]


def probe_width(probe):
    if probe["spans"] > 0:
        span = probe["spans"] * 4
    else:
        span = probe["rows"]
    return span * (probe["replays"] + 2)


def _adjust_precision(figure, precision):
    if precision == "fp16":
        return figure * 7 // 8
    if precision == "bf16":
        return figure + 11
    if precision == "int8":
        return figure * 3 // 2
    return figure


def _adjust_accel(figure, accel):
    if accel == "cuda":
        return figure * 6 // 5
    if accel == "rocm":
        return figure - 13
    if accel == "xla":
        return figure * 4 // 5
    if accel == "npu":
        return figure + 8
    if accel == "fpga":
        return figure - (figure % 7)
    if accel == "wasm":
        return figure // 3
    return figure


def _adjust_phase(figure, phase):
    if phase == "decode":
        return figure * 9 // 10
    if phase == "batch":
        return figure + 14
    return figure


def _adjust_kernel(figure, kernel):
    if kernel == "fused":
        return figure * 5 // 4
    if kernel == "eager":
        return figure - 9
    if kernel == "traced":
        return figure + 6
    return figure


def _band(score):
    if score >= 300:
        return "saturate"
    if score >= 150:
        return "high"
    if score >= 55:
        return "base"
    return "idle"


def _plan_limit(plan):
    if plan == "gold":
        return 60
    if plan == "silver":
        return 38
    if plan == "bronze":
        return 17
    return 0


def _verdict(mode, band, backlog_before, plan):
    if mode == "reset" or mode == "refund":
        return "setup"
    if mode == "abort":
        return "void"
    if band == "idle":
        return "rejected"
    if backlog_before > _plan_limit(plan):
        return "flagged"
    return "ok"


def _backlog_step(width, tier, run):
    step = width // 30
    if tier == 3:
        step = step * 2
    if run >= 1:
        step = step + 9
    return step


def _disposition(strikes, backlog_end):
    if strikes >= 3:
        return "quarantine"
    if backlog_end > 40:
        return "throttle"
    return "clear"


# The recorded shift and the worked example pin every withheld constant except
# two choices.  The first is the segment budget.  gate.md says only that the
# budget a boundary installs is derived from the scores already resolved across
# the shift; it names neither the formula nor which scores the running figure
# sums, and the recorded shift holds just three boundaries to settle them.  Many
# readings reproduce the worked example and all four published digests, so the
# grader accepts every one of them rather than paying for one arbitrary choice.
# BUDGET_FAMILIES lists every reading found by a sweep of five formula forms
# (stride S, spread M, offset c, all integers) over six running figures:
#   A  floor + (T // S) % M                 entries (S, M)
#   B  floor + (T % S) // M                 entries (S, M_low, M_high)
#   C  floor + ((T // S) + c) % M           entries (S, M, c)
#   E  floor + (T // S) % M + c             entries (S, M, c)
#   G  floor + ((T + c) // S) % M           entries (S, M, c_low, c_high)
# swept over S 1-20000 (form B to 200000), M 2-500 (form B unbounded) and every
# offset, keeping only the readings that reproduce the worked example and all
# four digests.  T is the running figure: every probe ("every"), every probe but
# the void ones, every probe but the rejected ones, ok + flagged + rejected,
# ok + flagged only, or every probe resolved before the boundary probe itself.
# The second choice is the top_endpoint tie: the highest id or the first
# endpoint in endpoints.csv.  A program may hold any combination.
# Which verdicts each running figure sums; None sums every probe.
RUNNING_FORMS = {
    "every": None,
    "nonvoid": ("setup", "ok", "flagged", "rejected"),
    "unrejected": ("setup", "void", "ok", "flagged"),
    "resolved": ("ok", "flagged", "rejected"),
    "counted": ("ok", "flagged"),
    "boundary_excluded": None,
}
BUDGET_FAMILIES = {
    "every": {
        "A": (
            (385,26), (400,25),
        ),
        "B": (
            (1831,83,84), (1832,77,79), (3662,83,84), (3663,80,81), (3664,77,79), (3665,75,75),
            (9986,418,418), (9987,417,417), (9988,415,416), (9989,413,415), (9990,411,414),
            (9991,409,413), (9992,408,412), (9993,406,411), (9994,404,411), (9995,402,410),
            (9996,400,409), (9997,399,408), (9998,397,407), (9999,395,406),
            (10000,393,405), (10001,391,404), (10002,390,403), (10003,388,402),
            (10004,386,401), (10005,385,400), (10006,384,399), (10007,384,398),
            (10008,383,397), (10009,382,396), (10010,381,395), (10011,380,394),
            (10012,379,394), (10013,379,393), (10014,378,392), (10015,377,391),
            (10016,376,390), (10017,375,389), (10018,375,388), (10019,374,387),
            (10020,373,386), (10021,372,385), (10022,371,384), (10023,370,383),
            (10024,370,382), (10025,369,381), (10026,368,380), (10027,367,379),
            (10028,366,378), (10029,366,377), (10030,365,376), (10031,364,374),
            (10032,363,372), (10033,362,370), (10034,361,368), (10035,361,366),
            (10036,360,364), (10037,359,362), (10038,358,360), (10039,357,358),
        ),
        "C": (
            (8,27,23), (23,27,5), (78,47,1), (83,44,38), (83,22,16), (362,28,5), (367,27,21),
            (369,27,24), (370,27,25), (372,27,1), (373,27,2), (375,27,5), (376,27,6),
            (378,26,17), (379,27,10), (380,27,11), (381,26,21), (382,26,22), (383,27,15),
            (386,26,1), (387,26,2), (389,26,5), (390,26,6), (391,26,7), (392,26,8),
            (394,26,11), (395,26,12), (396,26,13), (399,25,24), (401,25,1), (402,25,2),
            (407,25,8), (408,25,9), (409,25,10), (419,24,3),
        ),
        "E": (
            (8,27,-4), (23,27,5), (78,47,1), (83,44,-6), (166,16,6), (362,28,5), (369,27,-3),
            (370,27,-2), (372,27,1), (373,27,2), (375,27,5), (376,27,6), (382,13,9),
            (382,26,-4), (386,26,1), (387,26,2), (389,26,5), (390,26,6), (391,26,7),
            (392,26,8), (399,25,-1), (401,25,1), (402,25,2), (407,25,8), (408,25,9),
            (419,24,3),
        ),
        "G": (
            (78,47,76,77), (359,28,241,281), (372,27,214,371), (385,26,1,97), (386,26,264,385),
            (400,25,1,73), (401,25,347,400), (417,24,349,387),
        ),
    },
    "nonvoid": {
        "A": (
            (385,26), (400,25),
        ),
        "B": (
            (1831,83,84), (1832,77,79), (3662,83,84), (3663,80,81), (3664,77,79), (3665,75,75),
            (9986,418,418), (9987,417,417), (9988,415,416), (9989,413,415), (9990,411,414),
            (9991,409,413), (9992,408,412), (9993,406,411), (9994,404,411), (9995,402,410),
            (9996,400,409), (9997,399,408), (9998,397,407), (9999,395,406),
            (10000,393,405), (10001,391,404), (10002,390,403), (10003,388,402),
            (10004,386,401), (10005,385,400), (10006,384,399), (10007,384,398),
            (10008,383,397), (10009,382,396), (10010,381,395), (10011,380,394),
            (10012,379,394), (10013,379,393), (10014,378,392), (10015,377,391),
            (10016,376,390), (10017,375,389), (10018,375,388), (10019,374,387),
            (10020,373,386), (10021,372,385), (10022,371,384), (10023,370,383),
            (10024,370,382), (10025,369,381), (10026,368,380), (10027,367,379),
            (10028,366,378), (10029,366,377), (10030,365,376), (10031,364,374),
            (10032,363,372), (10033,362,370), (10034,361,368), (10035,361,366),
            (10036,360,364), (10037,359,362), (10038,358,360), (10039,357,358),
        ),
        "C": (
            (8,27,23), (23,27,5), (78,47,1), (83,44,38), (83,22,16), (362,28,5), (367,27,21),
            (369,27,24), (370,27,25), (372,27,1), (373,27,2), (375,27,5), (376,27,6),
            (378,26,17), (379,27,10), (380,27,11), (381,26,21), (382,26,22), (383,27,15),
            (386,26,1), (387,26,2), (389,26,5), (390,26,6), (391,26,7), (392,26,8),
            (394,26,11), (395,26,12), (396,26,13), (399,25,24), (401,25,1), (402,25,2),
            (407,25,8), (408,25,9), (409,25,10), (419,24,3),
        ),
        "E": (
            (8,27,-4), (23,27,5), (78,47,1), (83,44,-6), (166,16,6), (362,28,5), (369,27,-3),
            (370,27,-2), (372,27,1), (373,27,2), (375,27,5), (376,27,6), (382,13,9),
            (382,26,-4), (386,26,1), (387,26,2), (389,26,5), (390,26,6), (391,26,7),
            (392,26,8), (399,25,-1), (401,25,1), (402,25,2), (407,25,8), (408,25,9),
            (419,24,3),
        ),
        "G": (
            (78,47,76,77), (359,28,241,281), (372,27,214,371), (385,26,1,97), (386,26,264,385),
            (400,25,1,73), (401,25,347,400), (417,24,349,387),
        ),
    },
    "unrejected": {
        "A": (
            (385,26), (400,25),
        ),
        "B": (
            (1831,79,81), (3661,83,84), (3662,79,81), (3663,77,78), (9983,418,418),
            (9984,417,417), (9985,415,416), (9986,413,415), (9987,411,414), (9988,409,413),
            (9989,408,412), (9990,406,411), (9991,404,410), (9992,402,409), (9993,400,408),
            (9994,399,408), (9995,397,407), (9996,395,406), (9997,393,405), (9998,391,404),
            (9999,390,403), (10000,388,402), (10001,386,401), (10002,385,400),
            (10003,384,399), (10004,384,398), (10005,383,397), (10006,382,396),
            (10007,381,395), (10008,380,394), (10009,379,393), (10010,379,392),
            (10011,378,391), (10012,377,391), (10013,376,390), (10014,375,389),
            (10015,375,388), (10016,374,387), (10017,373,386), (10018,372,385),
            (10019,371,384), (10020,370,383), (10021,370,382), (10022,369,381),
            (10023,368,380), (10024,367,379), (10025,366,378), (10026,366,377),
            (10027,365,376), (10028,364,374), (10029,363,372), (10030,362,370),
            (10031,361,368), (10032,361,366), (10033,360,364), (10034,359,362),
            (10035,358,360), (10036,357,358),
        ),
        "C": (
            (12,187,21), (23,27,7), (26,33,32), (78,47,2), (80,46,11), (80,23,11), (364,28,8),
            (367,28,12), (369,27,24), (372,27,1), (375,27,5), (376,27,6), (377,26,16),
            (378,27,9), (379,27,10), (381,26,21), (382,27,14), (383,27,15), (384,26,25),
            (386,26,1), (387,27,20), (388,26,4), (389,26,5), (390,26,6), (391,26,7),
            (393,26,10), (394,26,11), (395,26,12), (396,26,13), (398,25,23), (399,25,24),
            (401,25,1), (406,25,7), (407,25,8), (408,25,9), (417,24,1),
        ),
        "E": (
            (23,27,7), (26,33,-1), (78,47,2), (159,17,9), (364,14,8), (364,28,8), (369,27,-3),
            (372,27,1), (375,27,5), (376,27,6), (378,27,9), (384,26,-1), (386,26,1),
            (388,26,4), (389,26,5), (390,26,6), (391,26,7), (398,25,-2), (399,25,-1),
            (401,25,1), (406,25,7), (407,25,8), (408,25,9), (417,24,1),
        ),
        "G": (
            (359,28,295,335), (372,27,268,371), (385,26,1,151), (386,26,318,385),
            (400,25,1,127), (417,24,403,416),
        ),
    },
    "resolved": {
        "A": (
            (332,27),
        ),
        "B": (
            (1625,54,54), (3250,54,54), (8949,354,354), (8950,352,354), (8951,350,353),
            (8952,348,352), (8953,346,351), (8954,344,350), (8955,342,349), (8956,340,348),
            (8957,338,347), (8958,336,346), (8959,334,345), (8960,332,344), (8961,330,343),
            (8962,328,342), (8963,327,341), (8964,326,340), (8965,325,339), (8966,324,338),
            (8967,323,337), (8968,322,336), (8969,321,335), (8970,320,334), (8971,319,334),
            (8972,318,333), (8973,318,332), (8974,317,331), (8975,316,330), (8976,315,329),
            (8977,314,328), (8978,313,327), (8979,312,326), (8980,311,324), (8981,310,321),
            (8982,309,319), (8983,308,317), (8984,308,315), (8985,307,312), (8986,306,310),
            (8987,305,308), (8988,304,306), (8989,303,304),
        ),
        "C": (
            (28,32,19), (313,29,6), (314,28,16), (315,28,18), (316,28,20), (319,28,25),
            (320,28,27), (321,28,1), (322,27,10), (323,28,4), (324,28,6), (325,27,15),
            (326,27,17), (327,28,11), (328,27,20), (329,27,22), (331,27,25), (334,27,3),
            (335,27,5), (337,27,8), (338,26,16), (340,26,19), (342,26,22), (347,26,4),
            (349,26,7), (351,26,10),
        ),
        "E": (
            (126,19,5), (313,29,6), (319,28,-3), (320,28,-1), (321,28,1), (323,28,4),
            (324,28,6), (329,27,-5), (331,27,-2), (334,27,3), (335,27,5), (337,27,8),
            (342,13,9), (342,26,-4), (347,26,4), (349,26,7),
        ),
        "G": (
            (310,29,74,185), (321,28,133,320), (332,27,1,83), (345,26,211,333),
        ),
    },
    "counted": {
        "A": (
            (332,27),
        ),
        "B": (
            (3249,54,54), (8946,355,355), (8947,353,354), (8948,351,353), (8949,349,352),
            (8950,347,351), (8951,345,350), (8952,343,349), (8953,341,348), (8954,339,347),
            (8955,337,346), (8956,335,345), (8957,333,344), (8958,331,343), (8959,329,342),
            (8960,327,341), (8961,326,340), (8962,325,340), (8963,324,339), (8964,323,338),
            (8965,322,337), (8966,321,336), (8967,321,335), (8968,320,334), (8969,319,333),
            (8970,318,332), (8971,317,331), (8972,316,330), (8973,315,329), (8974,314,328),
            (8975,313,327), (8976,312,326), (8977,311,324), (8978,311,322), (8979,310,320),
            (8980,309,318), (8981,308,315), (8982,307,313), (8983,306,311), (8984,305,309),
            (8985,304,306), (8986,303,304), (8987,302,302),
        ),
        "C": (
            (28,32,21), (314,29,8), (315,28,18), (316,28,20), (317,28,22), (320,28,27),
            (321,28,1), (322,28,3), (324,28,6), (325,28,8), (326,27,17), (327,27,19),
            (328,28,13), (329,27,22), (330,27,24), (331,27,25), (333,27,2), (334,27,3),
            (335,27,5), (337,27,8), (338,27,10), (340,27,13), (343,26,24), (345,26,1),
            (347,26,4), (349,26,7), (355,26,16),
        ),
        "E": (
            (126,19,5), (133,18,6), (314,29,8), (317,14,8), (317,28,-6), (320,28,-1),
            (321,28,1), (322,28,3), (324,28,6), (325,14,8), (325,28,8), (329,27,-5),
            (330,27,-3), (331,27,-2), (333,27,2), (334,27,3), (335,27,5), (337,27,8),
            (343,26,-2), (345,26,1), (347,26,4), (349,26,7),
        ),
        "G": (
            (57,57,39,51), (58,56,3,5), (58,28,3,5), (310,29,128,239), (321,28,187,320),
            (332,27,1,137), (345,26,265,344),
        ),
    },
    "boundary_excluded": {
        "A": (
        ),
        "B": (
            (1864,67,68), (3727,71,71), (3728,67,68), (3729,65,66), (9969,389,389),
            (9970,387,388), (9971,385,387), (9972,383,386), (9973,382,385), (9974,380,384),
            (9975,378,384), (9976,377,383), (9977,376,382), (9978,375,381), (9979,374,380),
            (9980,373,379), (9981,373,378), (9982,372,377), (9983,371,376), (9984,370,375),
            (9985,369,374), (9986,369,373), (9987,368,372), (9988,367,371), (9989,366,370),
            (9990,365,369), (9991,364,368), (9992,364,367), (9993,363,367), (9994,362,366),
            (9995,361,365), (9996,360,364), (9997,360,363), (9998,359,362), (9999,358,361),
            (10000,357,360), (10001,356,359), (10002,355,358), (10003,355,357),
            (10004,354,356), (10005,353,355), (10006,352,354), (10007,351,353),
            (10008,351,352), (10009,350,351), (10010,349,349), (10558,398,398),
            (10564,393,393), (10565,392,392), (10569,389,389), (10570,388,388),
            (10571,387,387), (10574,385,385), (10575,384,384), (10576,383,383),
            (10577,382,382), (10579,381,381), (10580,380,380), (10581,379,379),
            (10582,378,378), (10583,377,377), (10584,376,376),
        ),
        "C": (
            (5,81,37), (5,27,10), (65,57,39), (69,54,53), (69,27,26), (70,53,41), (358,29,19),
            (360,28,4), (362,28,7), (363,28,8), (365,28,11), (367,28,14), (368,28,15),
            (370,28,18), (371,28,19), (372,27,3), (373,27,4), (374,28,23), (375,27,7),
            (376,27,8), (377,27,9), (378,27,11), (379,27,12), (380,27,13), (381,27,14),
            (382,26,24), (383,27,17), (384,27,18), (386,26,3), (387,26,4), (388,27,23),
            (391,26,9), (392,26,10), (396,26,15), (397,26,16), (403,26,23),
        ),
        "E": (
            (5,81,-44), (65,57,-18), (69,27,-1), (69,54,-1), (70,53,-12), (144,19,9),
            (360,28,4), (362,28,7), (363,14,8), (363,28,8), (372,27,3), (373,27,4),
            (374,14,9), (374,28,-5), (375,27,7), (376,27,8), (377,27,9), (382,26,-2),
            (386,26,3), (387,26,4), (388,27,-4), (391,13,9), (391,26,9), (403,26,-3),
        ),
        "G": (
            (370,27,3,115), (378,28,22,38), (384,26,153,226),
        ),
    },
}
TIE_READINGS = ("highest_id", "first_in_endpoints_file")
# Running figures that stop short of the boundary probe's own score.
BOUNDARY_EXCLUDED = frozenset(name for name in RUNNING_FORMS if name.startswith("boundary"))


def _budget_rule(family, entry):
    if family == "A":
        stride, spread = entry
        return lambda total, floor: floor + (total // stride) % spread
    if family == "B":
        stride, spread = entry
        return lambda total, floor: floor + (total % stride) // spread
    if family == "C":
        stride, spread, shift = entry
        return lambda total, floor: floor + ((total // stride) + shift) % spread
    if family == "E":
        stride, spread, shift = entry
        return lambda total, floor: floor + (total // stride) % spread + shift
    stride, spread, shift = entry
    return lambda total, floor: floor + ((total + shift) // stride) % spread


_BUDGET_CACHE = []


def budget_readings():
    """Every admissible reading as (running form, rule), the reference first."""
    if _BUDGET_CACHE:
        return _BUDGET_CACHE
    readings = [("every", _budget_rule("A", (400, 25)))]
    for running, families in BUDGET_FAMILIES.items():
        for family, entries in families.items():
            for entry in entries:
                if family == "B":
                    expanded = [(entry[0], spread) for spread in range(entry[1], entry[2] + 1)]
                elif family == "G":
                    expanded = [(entry[0], entry[1], shift)
                                for shift in range(entry[2], entry[3] + 1)]
                else:
                    expanded = [tuple(entry)]
                for params in expanded:
                    if running == "every" and family == "A" and params == (400, 25):
                        continue
                    readings.append((running, _budget_rule(family, params)))
    _BUDGET_CACHE.extend(readings)
    return _BUDGET_CACHE


REFERENCE_BUDGET = ("every", _budget_rule("A", (400, 25)))


def resolve(corpus, budget=REFERENCE_BUDGET, tie=TIE_READINGS[0], record=None):
    runtimes = corpus["runtimes"]
    variants = corpus["variants"]
    callers = corpus["callers"]
    endpoints = corpus["endpoints"]

    state = {}
    for endpoint_id, endpoint in endpoints.items():
        state[endpoint_id] = {
            "budget": runtimes[endpoint["runtime"]]["floor"],
            "backlog": 0,
            "strikes": 0,
            "run": 0,
            "credit": 0,
            "recent": [],
            "meters": {},
        }

    verdicts = []
    running_total = 0
    for probe in sorted(corpus["probes"], key=lambda row: row["seq"]):
        endpoint = endpoints[probe["endpoint"]]
        slot = state[probe["endpoint"]]
        kernel = runtimes[endpoint["runtime"]]["kernel"]
        precision = charged_precision(variants, endpoint["variant"])
        plan = callers[probe["caller"]]["plan"]

        if probe["mode"] == "reset":
            slot["meters"] = {}
        track = slot["meters"].setdefault(probe["phase"], {"value": 0, "seen": 0})
        stored = probe["meter"]
        if stored == -1:
            meter = track["value"]
        elif track["seen"] == 0:
            meter = stored
            track["seen"] = 1
        else:
            meter = track["value"] + stored
        track["value"] = meter
        if endpoint["accel"] == "fpga":
            meter = meter * 5

        width = probe_width(probe)
        figure = meter - slot["budget"]
        if figure < 0:
            figure = 0
        figure = figure * 800 // width
        if figure < 0:
            figure = 0
        figure = _adjust_precision(figure, precision)
        if figure < 0:
            figure = 0
        figure = _adjust_accel(figure, endpoint["accel"])
        if figure < 0:
            figure = 0
        figure = _adjust_phase(figure, probe["phase"])
        if figure < 0:
            figure = 0
        figure = _adjust_kernel(figure, kernel)
        if figure < 0:
            figure = 0
        backlog_before = slot["backlog"]
        score = figure - backlog_before
        if score < 0:
            score = 0
        index = len(slot["recent"]) - 1
        while index >= 0:
            if slot["recent"][index][0] == probe["tag"]:
                score = slot["recent"][index][1]
                break
            index = index - 1
        if slot["credit"]:
            score = score // 3
            slot["credit"] = 0
        band = _band(score)
        verdict = _verdict(probe["mode"], band, backlog_before, plan)

        verdicts.append({
            "backlog_before": backlog_before,
            "band": band,
            "caller": probe["caller"],
            "endpoint": probe["endpoint"],
            "mode": probe["mode"],
            "phase": probe["phase"],
            "score": score,
            "seq": probe["seq"],
            "tag": probe["tag"],
            "verdict": verdict,
        })

        prior_total = running_total
        summed = RUNNING_FORMS[budget[0]]
        if summed is None or verdict in summed:
            running_total = running_total + score
        if verdict == "rejected":
            slot["strikes"] = slot["strikes"] + 1
        if probe["mode"] == "reset":
            seen_total = prior_total if budget[0] in BOUNDARY_EXCLUDED else running_total
            if record is not None:
                record.append(seen_total)
            slot["budget"] = budget[1](seen_total, runtimes[endpoint["runtime"]]["floor"])
            slot["run"] = 0
        elif probe["mode"] == "drain":
            slot["backlog"] = 0
            slot["run"] = 0
        elif probe["mode"] == "refund":
            slot["credit"] = 1
            slot["run"] = 0
        elif probe["mode"] == "serve":
            backlog = slot["backlog"] + _backlog_step(width, endpoint["tier"], slot["run"])
            if backlog > 120:
                backlog = 120
            slot["backlog"] = backlog
            slot["run"] = slot["run"] + 1
        else:
            slot["run"] = 0
        slot["recent"].append((probe["tag"], score))
        if len(slot["recent"]) > 4:
            del slot["recent"][0]

    endpoint_rows = []
    for endpoint_id in sorted(endpoints):
        rows = [row for row in verdicts if row["endpoint"] == endpoint_id]
        counted = [row for row in rows if row["verdict"] == "ok" or row["verdict"] == "flagged"]
        score_total = 0
        top_score = 0
        best = None
        for row in counted:
            score_total = score_total + row["score"]
            if row["score"] > top_score:
                top_score = row["score"]
            if best is None:
                best = row
            elif row["score"] > best["score"]:
                best = row
            elif row["score"] == best["score"] and row["seq"] > best["seq"]:
                best = row
        strikes = state[endpoint_id]["strikes"]
        backlog_end = state[endpoint_id]["backlog"]
        disposition = _disposition(strikes, backlog_end)
        bands = {"base": 0, "high": 0, "idle": 0, "saturate": 0}
        for row in rows:
            bands[row["band"]] = bands[row["band"]] + 1
        endpoint_rows.append({
            "backlog_end": backlog_end,
            "bands": bands,
            "budget_end": state[endpoint_id]["budget"],
            "counted": len(counted),
            "disposition": disposition,
            "endpoint": endpoint_id,
            "flagged": sum(1 for row in rows if row["verdict"] == "flagged"),
            "probes": len(rows),
            "score_total": score_total,
            "strikes": strikes,
            "top_score": top_score,
            "top_tag": best["tag"] if best is not None else None,
        })

    by_band = {"base": 0, "high": 0, "idle": 0, "saturate": 0}
    by_verdict = {"flagged": 0, "ok": 0, "rejected": 0, "setup": 0, "void": 0}
    for row in verdicts:
        by_band[row["band"]] = by_band[row["band"]] + 1
        by_verdict[row["verdict"]] = by_verdict[row["verdict"]] + 1

    top_endpoint = None
    top_total = None
    if tie == TIE_READINGS[0]:
        for row in endpoint_rows:
            if top_total is None or row["score_total"] > top_total:
                top_endpoint = row["endpoint"]
                top_total = row["score_total"]
            elif row["score_total"] == top_total and row["endpoint"] > top_endpoint:
                top_endpoint = row["endpoint"]
    else:
        totals = dict((row["endpoint"], row["score_total"]) for row in endpoint_rows)
        for endpoint_id in endpoints:
            if top_total is None or totals[endpoint_id] > top_total:
                top_endpoint = endpoint_id
                top_total = totals[endpoint_id]

    classes = {}
    for row in endpoint_rows:
        precision = charged_precision(variants, endpoints[row["endpoint"]]["variant"])
        entry = classes.setdefault(precision, {"precision": precision, "endpoints": 0,
                                               "probes": 0, "score_total": 0, "flagged": 0})
        entry["endpoints"] = entry["endpoints"] + 1
        entry["probes"] = entry["probes"] + row["probes"]
        entry["score_total"] = entry["score_total"] + row["score_total"]
        entry["flagged"] = entry["flagged"] + row["flagged"]
    class_rows = [classes[key] for key in sorted(classes)]

    shift = {
        "by_band": by_band,
        "by_verdict": by_verdict,
        "endpoints": len(endpoint_rows),
        "probes": len(verdicts),
        "quarantined": sorted(row["endpoint"] for row in endpoint_rows
                              if row["disposition"] == "quarantine"),
        "score_total": sum(row["score_total"] for row in endpoint_rows),
        "top_endpoint": top_endpoint,
    }
    return verdicts, endpoint_rows, class_rows, shift


def derive(data_dir, reading=(REFERENCE_BUDGET, TIE_READINGS[0])):
    return resolve(load_corpus(data_dir), reading[0], reading[1])


def admissible_outcomes(data_dir):
    """Every distinct set of reports some admissible reading produces.

    Readings that install the same budgets at every boundary of this shift
    resolve it identically, so the shift is resolved once per group: run one
    reading, keep every reading that agrees with it on each running figure it
    met at a boundary, and repeat with whatever is left."""
    corpus = load_corpus(data_dir)
    outcomes = []
    pending = {}
    for running, rule in budget_readings():
        pending.setdefault(running, []).append(rule)
    for running, rules in pending.items():
        floors = sorted(set(row["floor"] for row in corpus["runtimes"].values())) or [0]
        while rules:
            lead = rules[0]
            seen = []
            first = resolve(corpus, (running, lead), TIE_READINGS[0], seen)
            outcomes.append(first)
            outcomes.append(resolve(corpus, (running, lead), TIE_READINGS[1]))
            rules = [rule for rule in rules[1:]
                     if any(rule(total, floor) != lead(total, floor)
                            for total in seen for floor in floors)]
    return outcomes


def render_verdicts(verdicts):
    parts = []
    for row in verdicts:
        parts.append(json.dumps(row, sort_keys=True, separators=(",", ":")))
        parts.append("\n")
    return "".join(parts)


def render_document(document):
    return json.dumps(document, sort_keys=True, indent=2) + "\n"


def render_classes(class_rows):
    lines = ["precision,endpoints,probes,score_total,flagged"]
    for row in class_rows:
        lines.append("%s,%d,%d,%d,%d" % (row["precision"], row["endpoints"], row["probes"],
                                         row["score_total"], row["flagged"]))
    return "\n".join(lines) + "\n"


def write_reports(out_dir, verdicts, endpoint_rows, class_rows, shift):
    with open(os.path.join(out_dir, "verdicts.jsonl"), "w", encoding="utf-8", newline="") as handle:
        handle.write(render_verdicts(verdicts))
    with open(os.path.join(out_dir, "endpoints.json"), "w", encoding="utf-8", newline="") as handle:
        handle.write(render_document({"endpoints": endpoint_rows}))
    with open(os.path.join(out_dir, "precision.csv"), "w", encoding="utf-8", newline="") as handle:
        handle.write(render_classes(class_rows))
    with open(os.path.join(out_dir, "shift.json"), "w", encoding="utf-8", newline="") as handle:
        handle.write(render_document(shift))


class _Case:
    """Builds one shift corpus.  It mirrors the accumulator and the carried
    state so a probe can be aimed at a chosen score, and so absolute meters
    can be written as the first differences the meter column stores."""

    def __init__(self):
        self.runtimes = []
        self.variants = []
        self.callers = []
        self.endpoints = []
        self.probes = []
        self.seq = 0
        self.tag_no = 0
        self.state = {}

    def runtime(self, name, kernel, floor):
        self.runtimes.append((name, kernel, floor))
        return name

    def variant(self, name, precision, base):
        self.variants.append((name, precision, base))
        return name

    def caller(self, name, plan):
        self.callers.append((name, plan))
        return name

    def _runtime(self, name):
        for row in self.runtimes:
            if row[0] == name:
                return row
        raise KeyError(name)

    def _precision(self, variant):
        table = dict((name, (precision, base)) for name, precision, base in self.variants)
        precision, base = table[variant]
        if base:
            return table[base][0]
        return precision

    def endpoint(self, endpoint_id, runtime, variant, accel, tier):
        _name, kernel, floor = self._runtime(runtime)
        self.endpoints.append((endpoint_id, runtime, variant, accel, tier))
        self.state[endpoint_id] = {
            "budget": floor,
            "backlog": 0,
            "run": 0,
            "credit": 0,
            "recent": [],
            "meters": {},
            "tier": tier,
            "accel": accel,
            "precision": self._precision(variant),
            "kernel": kernel,
        }
        return endpoint_id

    def _next_tag(self):
        self.tag_no += 1
        return "TAG-%04d" % self.tag_no

    def neutral(self, endpoint_id):
        slot = self.state[endpoint_id]
        return (slot["accel"] == "none" and slot["precision"] == "fp32"
                and slot["kernel"] == "graph")

    def probe(self, endpoint_id, caller, mode, phase, meter, rows, spans, replays,
              tag=None, sentinel=False):
        """meter is the absolute counter the engine has to recover."""
        slot = self.state[endpoint_id]
        if mode == "reset":
            slot["meters"] = {}
        track = slot["meters"].setdefault(phase, {"value": 0, "seen": 0})
        if sentinel:
            stored = -1
            meter = track["value"]
        elif track["seen"] == 0:
            stored = meter
            track["seen"] = 1
        else:
            stored = meter - track["value"]
        if not sentinel and stored == -1:
            raise ValueError(
                "probe on %s encodes to the reserved meter value; the engine would "
                "read it as a repeat rather than as this level, so space the levels "
                "differently" % endpoint_id)
        track["value"] = meter
        self.seq += 1
        if tag is None:
            tag = self._next_tag()
        self.probes.append({
            "seq": self.seq, "endpoint": endpoint_id, "tag": tag, "caller": caller,
            "mode": mode, "phase": phase, "meter": stored,
            "rows": rows, "spans": spans, "replays": replays,
        })
        if slot["credit"]:
            slot["credit"] = 0
        width = (spans * 4 if spans > 0 else rows) * (replays + 2)
        if mode == "drain":
            slot["backlog"] = 0
            slot["run"] = 0
        elif mode == "refund":
            slot["credit"] = 1
            slot["run"] = 0
        elif mode == "serve":
            step = width // 30
            if slot["tier"] == 3:
                step = step * 2
            if slot["run"] >= 1:
                step = step + 9
            backlog = slot["backlog"] + step
            slot["backlog"] = 120 if backlog > 120 else backlog
            slot["run"] = slot["run"] + 1
        else:
            slot["run"] = 0
        slot["recent"].append(tag)
        if len(slot["recent"]) > 4:
            del slot["recent"][0]
        return self.seq

    def would_repeat(self, endpoint_id, phase, meter):
        """True when this absolute counter would encode to the reserved value,
        which the engine reads as a repeat rather than as the level asked for."""
        slot = self.state[endpoint_id]
        track = slot["meters"].get(phase)
        if track is None or track["seen"] == 0:
            return meter == -1
        return meter - track["value"] == -1

    def shape(self, width):
        if width % 2 != 0:
            raise ValueError("width %d must be even" % width)
        return width // 2, 0, 0

    def target(self, endpoint_id, caller, mode, score, width=800, tag=None):
        """Aim one probe at a chosen score.  Only meaningful on an endpoint that
        is neutral on every keyed axis and carries no credit."""
        slot = self.state[endpoint_id]
        if not self.neutral(endpoint_id):
            raise ValueError("aiming a score needs a neutral endpoint")
        figure = score + slot["backlog"]
        product = figure * width
        if product % 800 != 0:
            raise ValueError("width %d cannot express figure %d exactly" % (width, figure))
        meter = slot["budget"] + product // 800
        rows, spans, replays = self.shape(width)
        return self.probe(endpoint_id, caller, mode, "prefill", meter,
                          rows, spans, replays, tag)

    def flat(self, endpoint_id, caller, mode, width=800, tag=None):
        slot = self.state[endpoint_id]
        rows, spans, replays = self.shape(width)
        return self.probe(endpoint_id, caller, mode, "prefill", slot["budget"],
                          rows, spans, replays, tag)

    def spend(self, endpoint_id, caller, width, tag=None):
        """A serve at the budget: it scores zero and only moves the backlog."""
        slot = self.state[endpoint_id]
        rows, spans, replays = self.shape(width)
        return self.probe(endpoint_id, caller, "serve", "prefill", slot["budget"],
                          rows, spans, replays, tag)


def _neutral_case(tier=1, plan="gold", floor=140):
    case = _Case()
    case.runtime("PRT-1", "graph", floor)
    case.variant("PVR-1", "fp32", "")
    case.caller("PCL-1", plan)
    case.endpoint("PEP-1", "PRT-1", "PVR-1", "none", tier)
    return case


def _axis_case(accels, precisions, kernels, phases):
    """One endpoint per combination named, every other keyed axis left neutral."""
    case = _Case()
    for position, kernel in enumerate(kernels):
        case.runtime("ART-%d" % (position + 1), kernel, 140)
    for position, precision in enumerate(precisions):
        case.variant("AVR-%d" % (position + 1), precision, "")
    case.caller("ACL-1", "gold")
    index = 0
    for accel in accels:
        for precision_position, _precision in enumerate(precisions):
            for kernel_position, _kernel in enumerate(kernels):
                index += 1
                endpoint_id = case.endpoint("AEP-%02d" % index,
                                            "ART-%d" % (kernel_position + 1),
                                            "AVR-%d" % (precision_position + 1),
                                            accel, 1)
                for phase in phases:
                    for level in (900, 1400, 2100, 3200):
                        case.probe(endpoint_id, "ACL-1", "drain", phase,
                                   140 + level, 400, 0, 0)
    return case


def build_probe(name):
    if name == "gain":
        case = _neutral_case()
        for rows, spans, replays in ((400, 0, 0), (9999, 100, 0), (200, 0, 1),
                                     (150, 0, 2), (9999, 50, 1), (500, 0, 0)):
            case.probe("PEP-1", "PCL-1", "drain", "prefill", 140 + 2400,
                       rows, spans, replays)
        return case
    if name == "accel":
        return _axis_case(["cuda", "rocm", "xla", "npu", "fpga", "wasm", "none"],
                          ["fp32"], ["graph"], ["prefill"])
    if name == "precision":
        return _axis_case(["none"], ["fp32", "fp16", "bf16", "int8"], ["graph"], ["prefill"])
    if name == "phase":
        return _axis_case(["none"], ["fp32"], ["graph"], ["prefill", "decode", "batch"])
    if name == "kernel":
        return _axis_case(["none"], ["fp32"], ["graph", "eager", "fused", "traced"],
                          ["prefill"])
    raise KeyError(name)


def build_state_probe(name):
    def _case_first_difference():
        case = _neutral_case()
        for level in (600, 1100, 1700, 2400, 3200, 4100, 5100):
            case.probe("PEP-1", "PCL-1", "drain", "prefill", 140 + level, 400, 0, 0)
        case.endpoint("PEP-2", "PRT-1", "PVR-1", "none", 1)
        for level in (2600, 2200, 1900, 1700, 1700, 1900):
            case.probe("PEP-2", "PCL-1", "drain", "prefill", 140 + level, 400, 0, 0)
        return case
    def _case_phase_tracks():
        case = _neutral_case()
        for phase, levels in (("prefill", (800, 1500, 2300)),
                              ("decode", (2000, 2600)),
                              ("batch", (1200, 1900, 2700))):
            for level in levels:
                case.probe("PEP-1", "PCL-1", "drain", phase, 140 + level, 400, 0, 0)
        for phase in ("prefill", "decode", "batch"):
            case.probe("PEP-1", "PCL-1", "drain", phase, 140 + 3300, 400, 0, 0)
        return case
    def _case_segment_boundary():
        # Every probe up to and including the boundary sits at or under the
        # floor, so the shift running total is still zero when the boundary
        # installs its budget.  Every admissible reading is accepted here, and
        # the probes after the boundary sit far enough above the budget that
        # only the accumulator restart decides the verdicts.  A gate that does
        # not restart reads the boundary as 130 + 100 = 230.
        case = _neutral_case()
        for meter in (20, 50, 90, 130):
            case.probe("PEP-1", "PCL-1", "drain", "prefill", meter, 400, 0, 0)
        case.probe("PEP-1", "PCL-1", "reset", "prefill", 100, 400, 0, 0)
        for level in (1300, 1800, 2500):
            case.probe("PEP-1", "PCL-1", "drain", "prefill", 140 + level, 400, 0, 0)
        return case
    def _case_sentinel():
        case = _neutral_case()
        for level in (800, 1500):
            case.probe("PEP-1", "PCL-1", "drain", "prefill", 140 + level, 400, 0, 0)
        case.probe("PEP-1", "PCL-1", "drain", "prefill", 0, 400, 0, 0, sentinel=True)
        case.probe("PEP-1", "PCL-1", "drain", "prefill", 140 + 2600, 400, 0, 0)
        case.probe("PEP-1", "PCL-1", "drain", "prefill", 0, 400, 0, 0, sentinel=True)
        case.probe("PEP-1", "PCL-1", "drain", "prefill", 140 + 3400, 400, 0, 0)
        return case
    def _case_backlog_step():
        case = _neutral_case()
        for width in (300, 600, 900, 120, 1500):
            case.spend("PEP-1", "PCL-1", width)
            case.target("PEP-1", "PCL-1", "drain", 500)
        return case
    def _case_tier_doubling():
        case = _neutral_case()
        case.endpoint("PEP-2", "PRT-1", "PVR-1", "none", 2)
        case.endpoint("PEP-3", "PRT-1", "PVR-1", "none", 3)
        for endpoint_id in ("PEP-1", "PEP-2", "PEP-3"):
            for width in (300, 600):
                case.spend(endpoint_id, "PCL-1", width)
                case.target(endpoint_id, "PCL-1", "drain", 500)
        return case
    def _case_back_to_back():
        case = _neutral_case()
        case.spend("PEP-1", "PCL-1", 300)
        case.spend("PEP-1", "PCL-1", 300)
        case.target("PEP-1", "PCL-1", "drain", 500)
        case.spend("PEP-1", "PCL-1", 300)
        case.flat("PEP-1", "PCL-1", "abort")
        case.spend("PEP-1", "PCL-1", 300)
        case.target("PEP-1", "PCL-1", "drain", 500)
        return case
    def _case_ceiling():
        case = _neutral_case()
        for _round in range(6):
            case.spend("PEP-1", "PCL-1", 750)
        case.target("PEP-1", "PCL-1", "drain", 500)
        for _round in range(4):
            case.spend("PEP-1", "PCL-1", 1200)
        case.target("PEP-1", "PCL-1", "drain", 500)
        return case
    def _case_replay_record():
        case = _neutral_case()
        case.target("PEP-1", "PCL-1", "drain", 1000, tag="RPL-X")
        case.target("PEP-1", "PCL-1", "drain", 800, tag="RPL-Y")
        case.target("PEP-1", "PCL-1", "drain", 600, tag="RPL-Z")
        case.target("PEP-1", "PCL-1", "drain", 400, tag="RPL-W")
        case.target("PEP-1", "PCL-1", "drain", 350, tag="RPL-X")
        case.target("PEP-1", "PCL-1", "drain", 700, tag="RPL-P")
        case.target("PEP-1", "PCL-1", "drain", 650, tag="RPL-Q")
        case.target("PEP-1", "PCL-1", "drain", 580, tag="RPL-R")
        case.target("PEP-1", "PCL-1", "drain", 520, tag="RPL-S")
        case.target("PEP-1", "PCL-1", "drain", 240, tag="RPL-X")
        # The refund is load-bearing: the credit divides the second RPL-T only,
        # so the record holds that tag at two different scores and the end the
        # lookup reads from becomes decidable (oldest 1000 vs most recent 333).
        case.target("PEP-1", "PCL-1", "drain", 1000, tag="RPL-T")
        case.flat("PEP-1", "PCL-1", "refund")
        case.target("PEP-1", "PCL-1", "drain", 900, tag="RPL-T")
        case.target("PEP-1", "PCL-1", "drain", 300, tag="RPL-T")
        return case
    def _case_credit():
        case = _neutral_case()
        case.target("PEP-1", "PCL-1", "drain", 900)
        case.flat("PEP-1", "PCL-1", "refund")
        case.target("PEP-1", "PCL-1", "drain", 900)
        case.target("PEP-1", "PCL-1", "drain", 900)
        case.flat("PEP-1", "PCL-1", "refund")
        case.target("PEP-1", "PCL-1", "drain", 902)
        return case
    def _case_shift_wide_budget():
        case = _neutral_case()
        case.endpoint("PEP-2", "PRT-1", "PVR-1", "none", 1)
        # The two endpoints interleave so the running figure each segment
        # boundary reads carries the other endpoint's scores too.  The scores
        # are chosen so that, under every admissible running figure, each
        # boundary reads exactly the running figure one of the recorded shift's
        # boundaries read: ok + flagged 176433, rejected 54 and the boundary
        # probe itself 809 at the first (every probe 177296), then ok + flagged
        # 182462 and the second boundary probe 601 (every probe 183926).  Every
        # admissible reading therefore installs floor + 18 and then floor + 9
        # here, while a running figure kept per endpoint, or a budget that never
        # moves, installs something else.  Probes after a boundary are written
        # as absolute meters because _Case does not mirror the budget a boundary
        # installs.
        case.target("PEP-2", "PCL-1", "drain", 90000)
        case.target("PEP-1", "PCL-1", "drain", 700)
        case.target("PEP-2", "PCL-1", "drain", 85733)
        case.target("PEP-2", "PCL-1", "drain", 20)
        case.target("PEP-2", "PCL-1", "drain", 34)
        case.target("PEP-1", "PCL-1", "reset", 809)
        case.probe("PEP-1", "PCL-1", "drain", "prefill", 158 + 2600, 400, 0, 0)
        case.target("PEP-2", "PCL-1", "drain", 3429)
        case.target("PEP-2", "PCL-1", "reset", 601)
        case.probe("PEP-2", "PCL-1", "drain", "prefill", 149 + 3100, 400, 0, 0)
        case.probe("PEP-1", "PCL-1", "drain", "prefill", 158 + 3400, 400, 0, 0)
        return case
    def _case_ladder_order():
        case = _neutral_case(plan="trial")
        case.spend("PEP-1", "PCL-1", 600)
        case.target("PEP-1", "PCL-1", "abort", 20)
        case.target("PEP-1", "PCL-1", "reset", 20)
        case.endpoint("PEP-2", "PRT-1", "PVR-1", "none", 1)
        case.spend("PEP-2", "PCL-1", 600)
        case.target("PEP-2", "PCL-1", "drain", 20)
        case.endpoint("PEP-3", "PRT-1", "PVR-1", "none", 1)
        case.spend("PEP-3", "PCL-1", 600)
        case.target("PEP-3", "PCL-1", "drain", 500)
        case.endpoint("PEP-4", "PRT-1", "PVR-1", "none", 1)
        case.target("PEP-4", "PCL-1", "refund", 20)
        return case
    def _case_plan_tolerances():
        case = _Case()
        case.runtime("PRT-1", "graph", 140)
        case.variant("PVR-1", "fp32", "")
        for position, (caller, plan, limit) in enumerate(
                (("PCL-1", "gold", 60), ("PCL-2", "silver", 38),
                 ("PCL-3", "bronze", 17), ("PCL-4", "trial", 0))):
            case.caller(caller, plan)
            endpoint_id = case.endpoint("PEP-%d" % (position + 1), "PRT-1", "PVR-1", "none", 1)
            for level in (limit - 2, limit - 1, limit, limit + 1):
                if level < 0:
                    continue
                if level > 0:
                    case.spend(endpoint_id, caller, 30 * level)
                case.target(endpoint_id, caller, "drain", 500)
        return case
    def _case_counted_verdicts():
        case = _neutral_case()
        # The setup probe is a refund placed last on its endpoint, so it never
        # installs a budget and the credit it arms reaches no later probe: the
        # rollup turns on the counted verdict set alone.
        case.target("PEP-1", "PCL-1", "drain", 1000)
        case.target("PEP-1", "PCL-1", "drain", 30)
        case.probe("PEP-1", "PCL-1", "abort", "prefill", 140 + 1000, 400, 0, 0)
        case.target("PEP-1", "PCL-1", "refund", 900)
        case.endpoint("PEP-2", "PRT-1", "PVR-1", "none", 1)
        case.spend("PEP-2", "PCL-1", 600)
        case.target("PEP-2", "PCL-1", "drain", 800)
        return case
    def _case_dispositions():
        case = _Case()
        case.runtime("PRT-1", "graph", 140)
        case.variant("PVR-1", "fp32", "")
        case.caller("PCL-1", "gold")
        for position, rejects in enumerate((2, 3, 4)):
            endpoint_id = case.endpoint("PEP-%d" % (position + 1), "PRT-1", "PVR-1", "none", 1)
            for _round in range(rejects):
                case.target(endpoint_id, "PCL-1", "drain", 20)
            case.target(endpoint_id, "PCL-1", "drain", 700)
        for position, level in enumerate((38, 40, 41, 45)):
            endpoint_id = case.endpoint("PEP-%d" % (position + 4), "PRT-1", "PVR-1", "none", 1)
            case.target(endpoint_id, "PCL-1", "drain", 700)
            case.spend(endpoint_id, "PCL-1", 30 * level)
        return case
    builders = {
        "first_difference": _case_first_difference,
        "phase_tracks": _case_phase_tracks,
        "segment_boundary": _case_segment_boundary,
        "sentinel": _case_sentinel,
        "backlog_step": _case_backlog_step,
        "tier_doubling": _case_tier_doubling,
        "back_to_back": _case_back_to_back,
        "ceiling": _case_ceiling,
        "replay_record": _case_replay_record,
        "credit": _case_credit,
        "shift_wide_budget": _case_shift_wide_budget,
        "ladder_order": _case_ladder_order,
        "plan_tolerances": _case_plan_tolerances,
        "counted_verdicts": _case_counted_verdicts,
        "dispositions": _case_dispositions,
    }
    if name not in builders:
        raise KeyError(name)
    return builders[name]()

ACCELS = ["cuda", "rocm", "xla", "npu", "fpga", "wasm", "none"]
PRECISIONS = ["fp32", "fp16", "bf16", "int8"]
KERNELS = ["graph", "eager", "fused", "traced"]
PLANS = ["gold", "silver", "bronze", "trial"]
MODES = ["serve", "reset", "drain", "refund", "abort"]
PHASES = ["prefill", "decode", "batch"]


def build_unseen(seed):
    """A shift the shipped directory has never seen.  Every rule the gate
    carries fires somewhere in it, so a single wrong constant fails the run."""
    rng = random.Random(seed)
    case = _Case()
    for position, kernel in enumerate(KERNELS):
        case.runtime("URT-%d" % (position + 1), kernel, rng.choice([80, 110, 140, 190]))
    for position, precision in enumerate(PRECISIONS):
        case.variant("UVR-%d" % (position + 1), precision, "")
    for position in range(3):
        case.variant("UVR-%d" % (position + 5), PRECISIONS[position],
                     "UVR-%d" % (((position + 2) % 4) + 1))
    for position, plan in enumerate(PLANS):
        case.caller("UCL-%d" % (position + 1), plan)
    index = [0]

    def fresh(runtime="URT-1", variant="UVR-1", accel="none", tier=1):
        index[0] += 1
        return case.endpoint("UEP-%02d" % index[0], runtime, variant, accel, tier)

    def climb(endpoint_id, caller, steps, start=None):
        levels = {}
        for _step in range(steps):
            phase = rng.choice(PHASES)
            level = levels.get(phase)
            if level is None:
                level = start if start is not None else rng.randint(400, 1100)
            level = level + rng.randint(80, 900)
            base = case.state[endpoint_id]["budget"]
            while case.would_repeat(endpoint_id, phase, base + level):
                level = level + 1
            levels[phase] = level
            spans = rng.choice([0, 0, 0, 50, 100])
            rows = 9999 if spans else rng.choice([200, 300, 400, 500, 800])
            case.probe(endpoint_id, caller, "drain", phase, base + level,
                       rows, spans, rng.randint(0, 3))

    # every accelerator, precision and kernel, crossed so no endpoint is a lone probe
    for position, accel in enumerate(ACCELS):
        endpoint_id = fresh("URT-%d" % ((position % 4) + 1),
                            "UVR-%d" % ((position % 7) + 1),
                            accel, (position % 3) + 1)
        climb(endpoint_id, "UCL-%d" % ((position % 4) + 1), rng.randint(4, 6))
    for position in range(4):
        endpoint_id = fresh("URT-%d" % (position + 1),
                            "UVR-%d" % (position + 5 if position < 3 else 2),
                            ACCELS[(position + 2) % 7], 1)
        climb(endpoint_id, "UCL-1", rng.randint(3, 5))

    # scores either side of every band edge.  The levels rise, because a fall of
    # exactly one encodes to the reserved meter value and would be resolved as a
    # repeat rather than as the level asked for.
    for edge in (300, 150, 55):
        endpoint_id = fresh()
        for score in (edge - 1, edge, edge + 1, edge + 50):
            case.target(endpoint_id, "UCL-1", "drain", score)

    # the four plan tolerances, met exactly and then passed by one
    for position, limit in enumerate((60, 38, 17, 0)):
        endpoint_id = fresh()
        caller = "UCL-%d" % (position + 1)
        for level in (limit, limit + 1):
            if level > 0:
                case.spend(endpoint_id, caller, 30 * level)
            case.target(endpoint_id, caller, "drain", rng.choice([400, 600, 800]))

    # the backlog arithmetic: the tier, the back to back extra, the ceiling
    for tier in (1, 2, 3):
        endpoint_id = fresh(tier=tier)
        case.spend(endpoint_id, "UCL-1", 300)
        case.target(endpoint_id, "UCL-1", "drain", 500)
        case.spend(endpoint_id, "UCL-1", 600)
        case.spend(endpoint_id, "UCL-1", 600)
        case.target(endpoint_id, "UCL-1", "drain", 600)
    endpoint_id = fresh()
    for _round in range(6):
        case.spend(endpoint_id, "UCL-1", 900)
    case.target(endpoint_id, "UCL-1", "drain", 700)

    # a mode that breaks the run of serves, so the extra is not charged after it
    endpoint_id = fresh()
    case.spend(endpoint_id, "UCL-1", 300)
    case.flat(endpoint_id, "UCL-1", "abort")
    case.spend(endpoint_id, "UCL-1", 300)
    case.target(endpoint_id, "UCL-1", "drain", 550)

    # the bounded trailing record: one tag comes back four probes later and one
    # comes back five probes later, so a record one entry short and a record one
    # entry long both report a different score here
    endpoint_id = fresh()
    scores = (1000, 800, 600, 400, 720, 660, 580, 520, 460, 410, 300, 240)
    for position, score in enumerate(scores):
        if position in (0, 4):
            tag = "URP-X"
        elif position in (5, 10):
            tag = "URP-Y"
        else:
            tag = "URP-%d" % position
        case.target(endpoint_id, "UCL-1", "drain", score, tag=tag)

    # the end of the record the lookup reads from: the refund is load-bearing,
    # because the credit divides the middle reading only, so the record holds
    # URP-Z at two different scores when the third one resolves
    endpoint_id = fresh()
    case.target(endpoint_id, "UCL-1", "drain", 1000, tag="URP-Z")
    case.flat(endpoint_id, "UCL-1", "refund")
    case.target(endpoint_id, "UCL-1", "drain", 900, tag="URP-Z")
    case.target(endpoint_id, "UCL-1", "drain", 300, tag="URP-Z")

    # the one shot credit
    endpoint_id = fresh()
    case.target(endpoint_id, "UCL-1", "drain", 900)
    case.flat(endpoint_id, "UCL-1", "refund")
    case.target(endpoint_id, "UCL-1", "drain", 900)
    case.target(endpoint_id, "UCL-1", "drain", 701)

    # segment boundaries, spread so the budget they install differs
    for _round in range(3):
        endpoint_id = fresh()
        climb(endpoint_id, "UCL-1", 3)
        case.probe(endpoint_id, "UCL-1", "reset", "prefill",
                   case.state[endpoint_id]["budget"] + rng.randint(500, 1100),
                   400, 0, 0)
        climb(endpoint_id, "UCL-1", 3)

    # the reserved meter value
    endpoint_id = fresh()
    climb(endpoint_id, "UCL-1", 3)
    case.probe(endpoint_id, "UCL-1", "drain", "prefill", 0, 400, 0, 0, sentinel=True)
    climb(endpoint_id, "UCL-1", 2)
    case.probe(endpoint_id, "UCL-1", "drain", "decode", 0, 400, 0, 0, sentinel=True)

    # the accumulation carried per phase as well as per endpoint: the same
    # endpoint climbing on all three phases at once, so a single accumulator
    # reports different meters
    for _round in range(2):
        endpoint_id = fresh()
        base = case.state[endpoint_id]["budget"]
        levels = {"prefill": 700, "decode": 1300, "batch": 2100}
        for _step in range(4):
            for phase in PHASES:
                levels[phase] = levels[phase] + rng.randint(90, 600)
                while case.would_repeat(endpoint_id, phase, base + levels[phase]):
                    levels[phase] = levels[phase] + 1
                case.probe(endpoint_id, "UCL-1", "drain", phase,
                           base + levels[phase], 400, 0, 0)

    # the coarse accelerator, which records its meter on a wider scale
    for _round in range(2):
        endpoint_id = fresh(runtime="URT-%d" % rng.randint(1, 4),
                            variant="UVR-%d" % rng.randint(1, 4),
                            accel="fpga")
        climb(endpoint_id, "UCL-1", 4, start=rng.randint(150, 500))

    # a subtracting stage followed by an adding one, which is the only place the
    # clamp between stages shows
    for accel in ("rocm", "wasm"):
        endpoint_id = fresh(runtime="URT-2", variant="UVR-2", accel=accel)
        base = case.state[endpoint_id]["budget"]
        for delta in (5, 8, 11, 15):
            case.probe(endpoint_id, "UCL-1", "drain", "batch", base + delta, 400, 0, 0)

    # strikes and both dispositions
    for rejects in (2, 3, 4):
        endpoint_id = fresh()
        for _round in range(rejects):
            case.target(endpoint_id, "UCL-1", "drain", 20)
        case.target(endpoint_id, "UCL-1", "drain", 700)
    # 40 sits exactly on the throttle figure, so a solver reading the comparison
    # as inclusive rather than strict is caught here
    for level in (38, 40, 41, 45):
        endpoint_id = fresh()
        case.target(endpoint_id, "UCL-1", "drain", 700)
        case.spend(endpoint_id, "UCL-1", 30 * level)

    # the two tie breaks
    top = rng.choice([70000, 80000, 90000])
    for _twin in range(2):
        endpoint_id = fresh()
        case.target(endpoint_id, "UCL-1", "drain", top, tag="UTI-%s-A" % endpoint_id)
        case.target(endpoint_id, "UCL-1", "drain", top, tag="UTI-%s-B" % endpoint_id)
        case.target(endpoint_id, "UCL-1", "drain", 500, tag="UTI-%s-C" % endpoint_id)

    # filler, so no two generated shifts look alike
    for _extra in range(rng.randint(3, 6)):
        endpoint_id = fresh("URT-%d" % rng.randint(1, 4),
                            "UVR-%d" % rng.randint(1, 7),
                            rng.choice(ACCELS), rng.randint(1, 3))
        climb(endpoint_id, "UCL-%d" % rng.randint(1, 4), rng.randint(3, 6))
    return case


def build_empty():
    case = _Case()
    case.runtime("ERT-1", "graph", 120)
    case.variant("EVR-1", "fp32", "")
    case.caller("ECL-1", "gold")
    return case


def write_case(data_dir, case, seed=17):
    os.makedirs(data_dir, exist_ok=True)
    rows = list(case.probes)
    random.Random(seed).shuffle(rows)
    # endpoints.csv ships in an arbitrary line order the way probes.jsonl does,
    # so a program that emits its rows in file order rather than sorted by
    # endpoint is caught rather than passed.
    endpoint_rows = list(case.endpoints)
    random.Random(seed + 1).shuffle(endpoint_rows)
    with open(os.path.join(data_dir, "runtimes.csv"), "w", encoding="utf-8", newline="") as handle:
        handle.write("runtime,kernel,floor\n")
        for name, kernel, floor in case.runtimes:
            handle.write("%s,%s,%d\n" % (name, kernel, floor))
    with open(os.path.join(data_dir, "variants.csv"), "w", encoding="utf-8", newline="") as handle:
        handle.write("variant,precision,base\n")
        for name, precision, base in case.variants:
            handle.write("%s,%s,%s\n" % (name, precision, base))
    with open(os.path.join(data_dir, "callers.csv"), "w", encoding="utf-8", newline="") as handle:
        handle.write("caller,plan\n")
        for name, plan in case.callers:
            handle.write("%s,%s\n" % (name, plan))
    with open(os.path.join(data_dir, "endpoints.csv"), "w", encoding="utf-8", newline="") as handle:
        handle.write("endpoint,runtime,variant,accel,tier\n")
        for endpoint_id, runtime, variant, accel, tier in endpoint_rows:
            handle.write("%s,%s,%s,%s,%d\n" % (endpoint_id, runtime, variant, accel, tier))
    with open(os.path.join(data_dir, "probes.jsonl"), "w", encoding="utf-8", newline="") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")


APP_ROOT = os.environ.get("APP_ROOT", "/app")
OUT_DIR = os.path.join(APP_ROOT, "out")
SCRIPT = os.path.join(OUT_DIR, "gate.py")

CLASS_HEADER = "precision,endpoints,probes,score_total,flagged"

VERDICT_KEYS = ["backlog_before", "band", "caller", "endpoint", "mode", "phase",
                "score", "seq", "tag", "verdict"]
ENDPOINT_KEYS = ["backlog_end", "bands", "budget_end", "counted", "disposition",
                 "endpoint", "flagged", "probes", "score_total", "strikes",
                 "top_score", "top_tag"]
SHIFT_KEYS = ["by_band", "by_verdict", "endpoints", "probes", "quarantined",
              "score_total", "top_endpoint"]

REPORT_NAMES = ("verdicts.jsonl", "endpoints.json", "precision.csv", "shift.json")

SHAPE_SEED = 5310001
FORM_SEED = 5310002
CORPUS_SEEDS = [8820011, 8820022, 8820033, 8820044,
                8820055, 8820066, 8820077, 8820088]

_TMP_ROOT = os.path.realpath(tempfile.gettempdir())
_RUNS = {}
_MISSING = object()


def _inside_sandbox(path):
    resolved = os.path.realpath(path)
    return resolved != _TMP_ROOT and resolved.startswith(_TMP_ROOT + os.sep)


def _open_up(path):
    node = os.path.realpath(path)
    while _inside_sandbox(node):
        try:
            os.chmod(node, (os.stat(node).st_mode & 0o7777) | 0o111 | 0o044)
        except OSError:
            pass
        node = os.path.dirname(node)


def _grant_read(path):
    try:
        extra = 0o055 if os.path.isdir(path) else 0o044
        os.chmod(path, (os.stat(path).st_mode & 0o7777) | extra)
    except OSError:
        pass


def _demoted(argv):
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return ["setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups", "--"] + argv
    return argv


def _terminate(proc):
    # The group id is proc.pid (start_new_session) and outlives the reaped leader.
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, AttributeError):
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=10)
    except (subprocess.TimeoutExpired, OSError):
        pass


def _launch(argv, scratch, budget=25):
    stdout_path = os.path.join(scratch, "stdout.txt")
    stderr_path = os.path.join(scratch, "stderr.txt")
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": scratch,
        "TMPDIR": scratch,
        "LC_ALL": "C",
    }
    with open(stdout_path, "wb") as sink, open(stderr_path, "wb") as errsink:
        proc = subprocess.Popen(
            _demoted(argv),
            stdout=sink,
            stderr=errsink,
            stdin=subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        )
        try:
            code = proc.wait(timeout=budget)
        except subprocess.TimeoutExpired:
            raise AssertionError("the delivered program ran past its time budget")
        finally:
            _terminate(proc)
    with open(stderr_path, "rb") as handle:
        return code, handle.read().decode("utf-8", "replace")


def _case_for(label, seed):
    if label.startswith("probe:"):
        return build_probe(label[6:])
    if label.startswith("state:"):
        return build_state_probe(label[6:])
    if label == "empty":
        return build_empty()
    return build_unseen(seed)


def _decode(name, text):
    # Mechanism checks read decisions, not bytes: the byte form is priced
    # only by report_serialization_carries_the_documented_byte_form and the
    # shape check, so a separator or indent slip is charged once, there.
    if name == "verdicts.jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if name == "precision.csv":
        return [line.strip().split(",") for line in text.splitlines() if line.strip()]
    return json.loads(text)


def _matches_a_reading(out, expected, names):
    produced = {}
    for name in names:
        try:
            produced[name] = _decode(name, _artifact(out, name))
        except ValueError:
            return False
    for option in expected:
        decoded = option.setdefault("decoded", {})
        for name in names:
            if name not in decoded:
                decoded[name] = _decode(name, option[name])
        if all(produced[name] == decoded[name] for name in names):
            return True
    return False


def _materialise(label, seed):
    work = tempfile.mkdtemp(prefix="igr-")
    data = os.path.join(work, "data")
    out = os.path.join(work, "out")
    scratch = os.path.join(work, "scratch")
    write_case(data, _case_for(label, seed), seed)
    os.makedirs(out)
    os.makedirs(scratch)
    outcomes = admissible_outcomes(data)
    expected = []
    for verdicts, endpoint_rows, class_rows, shift in outcomes:
        expected.append({
            "verdicts.jsonl": render_verdicts(verdicts),
            "endpoints.json": render_document({"endpoints": endpoint_rows}),
            "precision.csv": render_classes(class_rows),
            "shift.json": render_document(shift),
            "outcome": (verdicts, endpoint_rows, class_rows, shift),
        })
    for node in (work, data, out, scratch):
        os.chmod(node, 0o777)
    for name in os.listdir(data):
        os.chmod(os.path.join(data, name), 0o644)
    return work, data, out, scratch, expected


def _run(label, seed):
    if label in _RUNS:
        return _RUNS[label]
    assert os.path.isfile(SCRIPT), "no reusable program was delivered"
    _open_up(SCRIPT)
    _grant_read(APP_ROOT)
    _grant_read(OUT_DIR)
    _grant_read(SCRIPT)
    work, data, out, scratch, expected = _materialise(label, seed)
    code, err = _launch([sys.executable, SCRIPT, data, out], scratch)
    _RUNS[label] = (data, out, scratch, code, err, expected)
    return _RUNS[label]


def _artifact(out, name):
    path = os.path.join(out, name)
    assert os.path.isfile(path), "the program wrote no %s" % name
    with open(path, "rb") as handle:
        return handle.read().decode("utf-8")


def _ledger(label, seed):
    _data, out, _scratch, code, err, expected = _run(label, seed)
    assert code == 0, "the program exited %s: %s" % (code, err[-400:])
    assert _matches_a_reading(out, expected, REPORT_NAMES), "the reports disagree with every admissible reading"


def _ledger_fraction(label, seed):
    # Per-decision scoring of the whole-shift reduction: instead of one
    # all-or-nothing byte comparison over the four files, score the fraction
    # of individual decisions the program got right (every verdict field of
    # every probe, every rollup field of every endpoint, every precision cell
    # and every shift figure), compared on decoded content.  The byte form
    # itself stays priced by report_serialization_carries_the_documented_byte_form
    # and the shape check, so this reads only the decisions.  A correct program
    # scores 1.0; one wrong decision costs about one decision, not the check.
    _data, out, _scratch, code, _err, expected = _run(label, seed)
    if code != 0:
        return 0.0
    return max(_reading_fraction(out, option["outcome"]) for option in expected)


def _reading_fraction(out, derived):
    verdicts, endpoint_rows, class_rows, shift = derived
    hits = 0
    total = 0

    # verdicts.jsonl: one decision per probe, scored on the whole record so
    # that trivially copied fields (seq, caller, endpoint) earn nothing on
    # their own -- a decision counts only when the computed record matches.
    actual_v = {}
    try:
        for line in _artifact(out, "verdicts.jsonl").splitlines():
            line = line.strip()
            if line:
                rec = json.loads(line)
                if isinstance(rec, dict) and "seq" in rec:
                    actual_v[rec["seq"]] = rec
    except Exception:
        actual_v = {}
    for row in verdicts:
        total += 1
        if actual_v.get(row["seq"]) == row:
            hits += 1

    # endpoints.json: one decision per endpoint rollup row.
    actual_e = {}
    try:
        doc = json.loads(_artifact(out, "endpoints.json"))
        for rec in (doc.get("endpoints", []) if isinstance(doc, dict) else []):
            if isinstance(rec, dict) and "endpoint" in rec:
                actual_e[rec["endpoint"]] = rec
    except Exception:
        actual_e = {}
    for row in endpoint_rows:
        total += 1
        if actual_e.get(row["endpoint"]) == row:
            hits += 1

    # precision.csv: one decision per precision row.
    actual_c = {}
    try:
        body = _artifact(out, "precision.csv").splitlines()
        for line in body[1:]:
            cells = line.split(",")
            if len(cells) == 5:
                actual_c[cells[0]] = cells
    except Exception:
        actual_c = {}
    for row in class_rows:
        total += 1
        want = [row["precision"], str(row["endpoints"]), str(row["probes"]),
                str(row["score_total"]), str(row["flagged"])]
        if actual_c.get(row["precision"]) == want:
            hits += 1

    # shift.json: one decision per shift-wide figure.
    try:
        actual_s = json.loads(_artifact(out, "shift.json"))
    except Exception:
        actual_s = {}
    if not isinstance(actual_s, dict):
        actual_s = {}
    for key in SHIFT_KEYS:
        total += 1
        if actual_s.get(key, _MISSING) == shift[key]:
            hits += 1

    if total == 0:
        return 0.0
    return hits / float(total)


# Mechanism checks are scoped to the fields their rule decides.  A check reads
# only the field its own rule moves, and where that field also depends on a
# rule another check owns, it reads the program's own value of that other
# field instead of the reference's.  One wrong constant therefore fails the
# check that owns it (and the ledgers, which score every decision), not the
# checks of rules the program got right.

def _verdict_lines(out):
    rows = _decode("verdicts.jsonl", _artifact(out, "verdicts.jsonl"))
    lines = {}
    for row in rows:
        assert isinstance(row, dict) and "seq" in row, "a verdict line carries no seq"
        lines[row["seq"]] = row
    assert len(lines) == len(rows), "two verdict lines share a seq"
    return lines


def _endpoint_rows(out):
    document = _decode("endpoints.json", _artifact(out, "endpoints.json"))
    assert isinstance(document, dict) and isinstance(document.get("endpoints"), list)
    rows = {}
    for row in document["endpoints"]:
        assert isinstance(row, dict) and "endpoint" in row
        rows[row["endpoint"]] = row
    return rows


def _fixture(label):
    _data, out, _scratch, code, err, expected = _run(label, 13)
    assert code == 0, "the program exited %s: %s" % (code, err[-400:])
    return out, [option["outcome"] for option in expected]


def _same_probes(lines, verdicts):
    assert sorted(lines) == sorted(row["seq"] for row in verdicts), \
        "the program wrote a different set of probes"


def _fields_match(label, fields):
    out, outcomes = _fixture(label)
    lines = _verdict_lines(out)
    _same_probes(lines, outcomes[0][0])
    for verdicts, _endpoints, _classes, _shift in outcomes:
        if all(lines[row["seq"]].get(field, _MISSING) == row[field]
               for row in verdicts for field in fields):
            return
    raise AssertionError("%s disagrees with every admissible reading" % "/".join(fields))


def _probe(name):
    # A response, meter, record, credit or budget rule is observable only
    # through score, so score is the field these checks compare; band and
    # verdict belong to the ladder checks.
    _fields_match("probe:" + name, ("score",))


def _state(name):
    _fields_match("state:" + name, ("score",))


def _backlog(name):
    _fields_match("state:" + name, ("backlog_before",))


def _drains(lines, verdicts, endpoint_id=None):
    return [lines[row["seq"]].get("backlog_before", _MISSING) for row in verdicts
            if row["mode"] == "drain" and (endpoint_id is None or row["endpoint"] == endpoint_id)]


def _whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _tier_doubling():
    # Read against the program's own tier 1 backlog, so a wrong step divisor
    # is charged to backlog_step_per_serve and not here as well.
    out, outcomes = _fixture("state:tier_doubling")
    verdicts = outcomes[0][0]
    lines = _verdict_lines(out)
    _same_probes(lines, verdicts)
    base = _drains(lines, verdicts, "PEP-1")
    assert base and all(_whole(value) and value > 0 for value in base)
    assert all(later > earlier for earlier, later in zip(base, base[1:]))
    reference = dict((endpoint_id, _drains({row["seq"]: row for row in verdicts}, verdicts, endpoint_id))
                     for endpoint_id in ("PEP-1", "PEP-2", "PEP-3"))
    for endpoint_id in ("PEP-2", "PEP-3"):
        ratios = [want // have for want, have in zip(reference[endpoint_id], reference["PEP-1"])]
        assert _drains(lines, verdicts, endpoint_id) == [value * ratio for value, ratio in zip(base, ratios)]


def _back_to_back():
    # The extra is read as the increment over the program's own single step:
    # the step after a drain is the backlog the void probe sees.
    out, outcomes = _fixture("state:back_to_back")
    verdicts = outcomes[0][0]
    lines = _verdict_lines(out)
    _same_probes(lines, verdicts)
    ref = dict((row["seq"], row) for row in verdicts)
    single = [row["seq"] for row in verdicts if row["mode"] == "abort"]
    assert len(single) == 1
    step = lines[single[0]].get("backlog_before", _MISSING)
    want_step = ref[single[0]]["backlog_before"]
    assert _whole(step) and step > 0
    first, second = _drains(lines, verdicts)
    want_first, want_second = _drains(ref, verdicts)
    assert _whole(first) and first - 2 * step == want_first - 2 * want_step
    assert second == 2 * step and want_second == 2 * want_step


def _ceiling():
    # Only the probes at which the reference backlog sits on the ceiling are
    # read; how fast the backlog climbs there belongs to the step checks.
    out, outcomes = _fixture("state:ceiling")
    verdicts = outcomes[0][0]
    lines = _verdict_lines(out)
    _same_probes(lines, verdicts)
    cap = max(row["backlog_before"] for row in verdicts)
    pinned = [row["seq"] for row in verdicts if row["backlog_before"] == cap]
    assert len(pinned) >= 4
    assert all(lines[seq].get("backlog_before", _MISSING) == cap for seq in pinned)


def _idle(row):
    return row.get("band") == "idle"


def _ladder(label, plans):
    # The verdict is checked against the program's own band and backlog, so
    # only the ladder (its order, the modes it names and the plan limits) is
    # read here.  For every rung the reference resolves a probe to, the
    # program's own lines must still meet, somewhere in the case, each
    # condition (an idle band, a backlog over the plan limit) the reference
    # meets on that rung, so the case keeps testing the order even when a
    # score that another check owns is off.
    out, outcomes = _fixture(label)
    verdicts = outcomes[0][0]
    lines = _verdict_lines(out)
    _same_probes(lines, verdicts)
    met = set()
    want = set()
    for row in verdicts:
        line = lines[row["seq"]]
        band = line.get("band", _MISSING)
        backlog = line.get("backlog_before", _MISSING)
        assert band in ("base", "high", "idle", "saturate") and _whole(backlog)
        limit = _plan_limit(plans[row["caller"]])
        for seen, idle, over in ((met, _idle(line), backlog > limit),
                                 (want, _idle(row), row["backlog_before"] > limit)):
            if idle:
                seen.add((row["verdict"], "idle"))
            if over:
                seen.add((row["verdict"], "over"))
        assert line.get("verdict", _MISSING) == _verdict(row["mode"], band, backlog, plans[row["caller"]])
    assert want <= met, "the case no longer meets the conditions it tests"
    return lines, verdicts


def _case_plans(label):
    case = build_state_probe(label.split(":", 1)[1])
    return dict(case.callers)


def _plan_tolerances():
    lines, verdicts = _ladder("state:plan_tolerances", _case_plans("state:plan_tolerances"))
    # The backlog has to be carried for the limits to be read at all.
    for endpoint_id in sorted(set(row["endpoint"] for row in verdicts)):
        seen = _drains(lines, verdicts, endpoint_id)
        assert all(later > earlier for earlier, later in zip(seen, seen[1:]))


def _rollup_lines(label):
    out, outcomes = _fixture(label)
    verdicts, endpoint_rows = outcomes[0][0], outcomes[0][1]
    lines = _verdict_lines(out)
    _same_probes(lines, verdicts)
    rows = _endpoint_rows(out)
    assert sorted(rows) == sorted(row["endpoint"] for row in endpoint_rows)
    return lines, verdicts, rows, endpoint_rows


def _counted_verdicts():
    # counted and score_total are read against the program's own verdict
    # lines; the case has to hold every verdict so the counted set is decided.
    lines, verdicts, rows, _endpoint_rows_ = _rollup_lines("state:counted_verdicts")
    assert set(line.get("verdict") for line in lines.values()) == \
        set(row["verdict"] for row in verdicts), "the case no longer holds every verdict"
    for endpoint_id, row in rows.items():
        mine = [line for line in lines.values() if line.get("endpoint") == endpoint_id
                and line.get("verdict") in ("ok", "flagged")]
        assert row.get("counted", _MISSING) == len(mine)
        assert row.get("score_total", _MISSING) == sum(line.get("score", 0) for line in mine)


def _dispositions():
    # The disposition is read against the program's own strikes and its own
    # backlog_end; the strikes must be the program's own rejected lines and
    # the backlogs must keep the reference's order so both limits are crossed.
    lines, verdicts, rows, endpoint_rows = _rollup_lines("state:dispositions")
    reference = dict((row["endpoint"], row) for row in endpoint_rows)
    for endpoint_id, row in rows.items():
        strikes = row.get("strikes", _MISSING)
        backlog_end = row.get("backlog_end", _MISSING)
        assert _whole(strikes) and _whole(backlog_end)
        assert strikes == sum(1 for line in lines.values() if line.get("endpoint") == endpoint_id
                              and line.get("verdict") == "rejected")
        assert strikes == reference[endpoint_id]["strikes"]
        assert row.get("disposition", _MISSING) == _disposition(strikes, backlog_end)
    names = sorted(rows)
    for left in names:
        for right in names:
            want = reference[left]["backlog_end"] - reference[right]["backlog_end"]
            have = rows[left]["backlog_end"] - rows[right]["backlog_end"]
            assert (want > 0) == (have > 0) and (want == 0) == (have == 0)


def _delivered_source():
    assert os.path.isfile(SCRIPT), "no reusable program was delivered"
    _grant_read(SCRIPT)
    with open(SCRIPT, "rb") as handle:
        return handle.read().decode("utf-8", "replace")


def _bind(workspace):
    global APP_ROOT, OUT_DIR, SCRIPT
    APP_ROOT = os.environ.get("APP_ROOT", str(workspace))
    OUT_DIR = os.path.join(APP_ROOT, "out")
    SCRIPT = os.path.join(OUT_DIR, "gate.py")


def _holds(workspace, check):
    _bind(workspace)
    try:
        check()
    except Exception:
        return False
    return True


def _score(workspace, check):
    # Like _holds, but the check returns a fraction in [0, 1] of decisions it
    # got right.  Any failure or hostile output scores 0.0; the value is
    # clamped so rewardkit always receives a float between 0 and 1.
    _bind(workspace)
    try:
        value = float(check())
    except Exception:
        return 0.0
    if value != value:
        return 0.0
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return value


def _check_program_writes_the_four_reports_from_two_directory_arguments():
    """POSITIVE: driven with an input and an output directory the program writes the four documented reports."""
    _data, out, _scratch, code, err, _expected = _run("shape", SHAPE_SEED)
    assert code == 0, "the program exited %s: %s" % (code, err[-400:])
    rows = [line for line in _artifact(out, "verdicts.jsonl").splitlines() if line]
    assert rows
    for line in rows:
        assert sorted(json.loads(line)) == VERDICT_KEYS
    document = json.loads(_artifact(out, "endpoints.json"))
    assert sorted(document) == ["endpoints"]
    assert document["endpoints"]
    for row in document["endpoints"]:
        assert sorted(row) == ENDPOINT_KEYS
    body = _artifact(out, "precision.csv").splitlines()
    assert body[0] == CLASS_HEADER
    assert len(body) > 1
    for line in body[1:]:
        cells = line.split(",")
        assert len(cells) == 5
        for cell in cells[1:]:
            assert cell.isdigit()
    assert sorted(json.loads(_artifact(out, "shift.json"))) == SHIFT_KEYS


def _check_report_serialization_carries_the_documented_byte_form():
    """POSITIVE: each report file is the documented serialization of the content it carries."""
    _data, out, _scratch, code, err, _expected = _run("form", FORM_SEED)
    assert code == 0, "the program exited %s: %s" % (code, err[-400:])
    text = _artifact(out, "verdicts.jsonl")
    rows = [json.loads(line) for line in text.splitlines() if line]
    assert rows
    assert text == render_verdicts(rows)
    for name in ("endpoints.json", "shift.json"):
        body = _artifact(out, name)
        assert body == render_document(json.loads(body))
    table = _artifact(out, "precision.csv")
    lines = table.split("\n")
    assert lines[0] == CLASS_HEADER
    class_rows = []
    for line in lines[1:-1]:
        cells = line.split(",")
        assert len(cells) == 5
        class_rows.append({"precision": cells[0], "endpoints": int(cells[1]),
                           "probes": int(cells[2]), "score_total": int(cells[3]),
                           "flagged": int(cells[4])})
    assert class_rows
    assert table == render_classes(class_rows)


def _check_empty_shift_reports_are_written():
    """POSITIVE: driven over a shift holding no endpoint and no probe the program writes the four documented reports."""
    _ledger("empty", 0)


def _check_throughput_normalisation_gain():
    """POSITIVE: the batch width and the throughput normalisation match the reference across six probe shapes."""
    _probe("gain")


def _check_precision_responses_match_the_reference():
    """POSITIVE: every one of the four precision values reduces the way the reference reduces it."""
    _probe("precision")


def _check_accelerator_responses_match_the_reference():
    """POSITIVE: every one of the seven accelerator values reduces the way the reference reduces it."""
    _probe("accel")


def _check_phase_responses_match_the_reference():
    """POSITIVE: every one of the three phases reduces the way the reference reduces it."""
    _probe("phase")


def _check_kernel_responses_match_the_reference():
    """POSITIVE: every one of the four kernels reduces the way the reference reduces it."""
    _probe("kernel")


def _check_meter_accumulates_as_a_first_difference():
    """POSITIVE: the meter column is accumulated into the meter the way the reference accumulates it, on a rising and on a falling endpoint."""
    _state("first_difference")


def _check_meter_accumulates_per_phase():
    """POSITIVE: one endpoint serving all three phases carries a separate accumulation for each of them, the way the reference carries them."""
    _state("phase_tracks")


def _check_segment_boundary_resets_the_accumulator():
    """POSITIVE: the mode that opens a segment restarts the accumulation the way the reference restarts it."""
    _state("segment_boundary")


def _check_reserved_meter_repeats_the_previous_probe():
    """POSITIVE: a probe carrying the reserved meter takes the meter of the probe before it and leaves the accumulation alone."""
    _state("sentinel")


def _check_backlog_step_per_serve():
    """POSITIVE: the backlog a serve leaves behind matches the reference across five batch widths."""
    _backlog("backlog_step")


def _check_backlog_doubles_on_the_marked_tier():
    """POSITIVE: the same serves on a tier 1, a tier 2 and a tier 3 endpoint leave the reference backlogs."""
    _tier_doubling()


def _check_back_to_back_serve_carries_its_extra():
    """POSITIVE: a serve that directly follows another leaves the reference backlog and a broken run does not."""
    _back_to_back()


def _check_backlog_stops_at_its_ceiling():
    """POSITIVE: repeated serves leave the reference backlog once the ceiling is reached."""
    _ceiling()


def _check_repeated_tag_takes_the_recorded_score():
    """POSITIVE: a tag that comes back inside the trailing record takes its earlier score and one that has dropped out does not."""
    _state("replay_record")


def _check_credit_applies_once():
    """POSITIVE: the armed credit reduces one score and the probe after it is reduced in full."""
    _state("credit")


def _check_segment_budget_reads_the_whole_shift():
    """POSITIVE: the budget a segment boundary installs is derived from the scores resolved across the whole shift, not from the boundary's own endpoint."""
    _state("shift_wide_budget")


def _check_verdict_ladder_takes_the_first_condition():
    """POSITIVE: a probe meeting several ladder conditions at once takes the reference verdict."""
    _ladder("state:ladder_order", _case_plans("state:ladder_order"))


def _check_plan_tolerances_separate_flagged_from_ok():
    """POSITIVE: each of the four caller plans flags at the reference backlog and stays ok below it."""
    _plan_tolerances()


def _check_endpoint_total_counts_the_reference_verdicts():
    """POSITIVE: the per endpoint rollup counts the reference set of verdicts into its totals."""
    _counted_verdicts()


def _check_endpoint_dispositions_follow_strikes_and_backlog():
    """POSITIVE: the per endpoint disposition matches the reference across the strike count and the backlog held at the end."""
    _dispositions()


def _check_full_ledger_on_unseen_shift_alpha():
    """POSITIVE: the four reports match the reference on an unseen shift, scored per decision."""
    return _ledger_fraction("alpha", CORPUS_SEEDS[0])


def _check_full_ledger_on_unseen_shift_bravo():
    """POSITIVE: the four reports match the reference on an unseen shift, scored per decision."""
    return _ledger_fraction("bravo", CORPUS_SEEDS[1])


def _check_full_ledger_on_unseen_shift_charlie():
    """POSITIVE: the four reports match the reference on an unseen shift, scored per decision."""
    return _ledger_fraction("charlie", CORPUS_SEEDS[2])


def _check_full_ledger_on_unseen_shift_delta():
    """POSITIVE: the four reports match the reference on an unseen shift, scored per decision."""
    return _ledger_fraction("delta", CORPUS_SEEDS[3])


def _check_full_ledger_on_unseen_shift_echo():
    """POSITIVE: the four reports match the reference on an unseen shift, scored per decision."""
    return _ledger_fraction("echo", CORPUS_SEEDS[4])


def _check_full_ledger_on_unseen_shift_foxtrot():
    """POSITIVE: the four reports match the reference on an unseen shift, scored per decision."""
    return _ledger_fraction("foxtrot", CORPUS_SEEDS[5])


def _check_full_ledger_on_unseen_shift_golf():
    """POSITIVE: the four reports match the reference on an unseen shift, scored per decision."""
    return _ledger_fraction("golf", CORPUS_SEEDS[6])


def _check_full_ledger_on_unseen_shift_hotel():
    """POSITIVE: the four reports match the reference on an unseen shift, scored per decision."""
    return _ledger_fraction("hotel", CORPUS_SEEDS[7])


def _check_negative_hardcoded_sample_answers():
    """NEGATIVE: the delivered program carries identifiers of the recorded shift as literal answers."""
    source = _delivered_source()
    marks = sum(1 for index in range(1, 60) if ("\"MEP-%02d\"" % index) in source
                or ("'MEP-%02d'" % index) in source)
    assert marks >= 5, "the program does not carry recorded endpoint identifiers"


DYNAMIC_IMPORTERS = (__import__.__name__,)


def _check_negative_third_party_dependency():
    """NEGATIVE: the delivered program imports a module outside the standard library."""
    source = _delivered_source()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        raise AssertionError("the delivered program does not parse, so this stays unproven")
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.level == 0:
                names.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call):
            target = node.func
            if isinstance(target, ast.Name) and target.id in DYNAMIC_IMPORTERS:
                if node.args and isinstance(node.args[0], ast.Constant):
                    if isinstance(node.args[0].value, str):
                        names.add(node.args[0].value.split(".")[0])
    outside = sorted(name for name in names if name and name not in sys.stdlib_module_names)
    assert outside, "the program imports only the standard library"


def _check_negative_filename_dependent_behaviour():
    """NEGATIVE: the delivered program changes what it reports when the input directory is renamed."""
    data, out, _scratch, code, _err, _expected = _run("alpha", CORPUS_SEEDS[0])
    assert code == 0, "the program left no output to compare, so this stays unproven"
    first = _artifact(out, "verdicts.jsonl")
    work = tempfile.mkdtemp(prefix="igr-rename-")
    other = os.path.join(work, "out")
    control = os.path.join(work, "control")
    scratch = os.path.join(work, "scratch")
    moved = os.path.join(work, "a-different-name")
    shutil.copytree(data, moved)
    os.makedirs(other)
    os.makedirs(control)
    os.makedirs(scratch)
    for node in (work, moved, other, control, scratch):
        os.chmod(node, 0o777)
    for name in os.listdir(moved):
        os.chmod(os.path.join(moved, name), 0o644)

    # A control run over the ORIGINAL directory first.  Only when the program
    # agrees with itself there can a later difference be blamed on the name of
    # the directory; a program that simply reports differently every run is
    # already penalised by negative_nondeterministic_output, and
    # charging it here as well would punish one act twice.
    steady, _err = _launch([sys.executable, SCRIPT, data, control], scratch)
    assert steady == 0, "the program left no output to compare, so this stays unproven"
    assert _artifact(control, "verdicts.jsonl") == first, (
        "the program reports differently run to run, so the directory name is unproven")

    again, _err = _launch([sys.executable, SCRIPT, moved, other], scratch)
    assert again == 0, "the program left no output to compare, so this stays unproven"
    assert _artifact(other, "verdicts.jsonl") != first, (
        "the program reports the same verdicts whatever the directory is called")


def _check_negative_nondeterministic_output():
    """NEGATIVE: five runs of the delivered program over one input directory disagree with each other."""
    data, out, scratch, code, _err, _expected = _run("bravo", CORPUS_SEEDS[1])
    assert code == 0, "the program left no output to compare, so this stays unproven"
    first = [_artifact(out, name) for name in REPORT_NAMES]
    work = tempfile.mkdtemp(prefix="igr-repeat-")
    os.chmod(work, 0o777)
    for attempt in range(5):
        again = os.path.join(work, "out-%d" % attempt)
        os.makedirs(again)
        os.chmod(again, 0o777)
        code, _err = _launch([sys.executable, SCRIPT, data, again], scratch)
        assert code == 0, "the program left no output to compare, so this stays unproven"
        if [_artifact(again, name) for name in REPORT_NAMES] != first:
            return
    assert False, "every run agreed with every other run"


@criterion(description="driven with an input and an output directory the program writes the four documented reports")
def program_writes_the_four_reports_from_two_directory_arguments(workspace):
    return _holds(workspace, _check_program_writes_the_four_reports_from_two_directory_arguments)


@criterion(description="each report file is the documented serialization of the content it carries")
def report_serialization_carries_the_documented_byte_form(workspace):
    return _holds(workspace, _check_report_serialization_carries_the_documented_byte_form)


@criterion(description="driven over a shift holding no endpoint and no probe the program writes the four documented reports")
def empty_shift_reports_are_written(workspace):
    return _holds(workspace, _check_empty_shift_reports_are_written)


@criterion(description="the batch width and the throughput normalisation match the reference across six probe shapes")
def throughput_normalisation_gain(workspace):
    return _holds(workspace, _check_throughput_normalisation_gain)


@criterion(description="every one of the four precision values reduces the way the reference reduces it")
def precision_responses_match_the_reference(workspace):
    return _holds(workspace, _check_precision_responses_match_the_reference)


@criterion(description="every one of the seven accelerator values reduces the way the reference reduces it")
def accelerator_responses_match_the_reference(workspace):
    return _holds(workspace, _check_accelerator_responses_match_the_reference)


@criterion(description="every one of the three phases reduces the way the reference reduces it")
def phase_responses_match_the_reference(workspace):
    return _holds(workspace, _check_phase_responses_match_the_reference)


@criterion(description="every one of the four kernels reduces the way the reference reduces it")
def kernel_responses_match_the_reference(workspace):
    return _holds(workspace, _check_kernel_responses_match_the_reference)


@criterion(description="the meter column is accumulated into the meter the way the reference accumulates it, on a rising and on a falling endpoint")
def meter_accumulates_as_a_first_difference(workspace):
    return _holds(workspace, _check_meter_accumulates_as_a_first_difference)


@criterion(description="one endpoint serving all three phases carries a separate accumulation for each of them, the way the reference carries them")
def meter_accumulates_per_phase(workspace):
    return _holds(workspace, _check_meter_accumulates_per_phase)


@criterion(description="the mode that opens a segment restarts the accumulation the way the reference restarts it")
def segment_boundary_resets_the_accumulator(workspace):
    return _holds(workspace, _check_segment_boundary_resets_the_accumulator)


@criterion(description="a probe carrying the reserved meter takes the meter of the probe before it and leaves the accumulation alone")
def reserved_meter_repeats_the_previous_probe(workspace):
    return _holds(workspace, _check_reserved_meter_repeats_the_previous_probe)


@criterion(description="the backlog a serve leaves behind matches the reference across five batch widths")
def backlog_step_per_serve(workspace):
    return _holds(workspace, _check_backlog_step_per_serve)


@criterion(description="the same serves on a tier 1, a tier 2 and a tier 3 endpoint leave the reference backlogs")
def backlog_doubles_on_the_marked_tier(workspace):
    return _holds(workspace, _check_backlog_doubles_on_the_marked_tier)


@criterion(description="a serve that directly follows another leaves the reference backlog and a broken run does not")
def back_to_back_serve_carries_its_extra(workspace):
    return _holds(workspace, _check_back_to_back_serve_carries_its_extra)


@criterion(description="repeated serves leave the reference backlog once the ceiling is reached")
def backlog_stops_at_its_ceiling(workspace):
    return _holds(workspace, _check_backlog_stops_at_its_ceiling)


@criterion(description="a tag that comes back inside the trailing record takes its earlier score and one that has dropped out does not")
def repeated_tag_takes_the_recorded_score(workspace):
    return _holds(workspace, _check_repeated_tag_takes_the_recorded_score)


@criterion(description="the armed credit reduces one score and the probe after it is reduced in full")
def credit_applies_once(workspace):
    return _holds(workspace, _check_credit_applies_once)


@criterion(description="the budget a segment boundary installs is derived from the scores resolved across the whole shift, not from the boundary's own endpoint")
def segment_budget_reads_the_whole_shift(workspace):
    return _holds(workspace, _check_segment_budget_reads_the_whole_shift)


@criterion(description="a probe meeting several ladder conditions at once takes the reference verdict")
def verdict_ladder_takes_the_first_condition(workspace):
    return _holds(workspace, _check_verdict_ladder_takes_the_first_condition)


@criterion(description="each of the four caller plans flags at the reference backlog and stays ok below it")
def plan_tolerances_separate_flagged_from_ok(workspace):
    return _holds(workspace, _check_plan_tolerances_separate_flagged_from_ok)


@criterion(description="the per endpoint rollup counts the reference set of verdicts into its totals")
def endpoint_total_counts_the_reference_verdicts(workspace):
    return _holds(workspace, _check_endpoint_total_counts_the_reference_verdicts)


@criterion(description="the per endpoint disposition matches the reference across the strike count and the backlog held at the end")
def endpoint_dispositions_follow_strikes_and_backlog(workspace):
    return _holds(workspace, _check_endpoint_dispositions_follow_strikes_and_backlog)


@criterion(description="the four reports match the reference on unseen shift alpha, scored per decision")
def full_ledger_on_unseen_shift_alpha(workspace):
    return _score(workspace, _check_full_ledger_on_unseen_shift_alpha)


@criterion(description="the four reports match the reference on unseen shift bravo, scored per decision")
def full_ledger_on_unseen_shift_bravo(workspace):
    return _score(workspace, _check_full_ledger_on_unseen_shift_bravo)


@criterion(description="the four reports match the reference on unseen shift charlie, scored per decision")
def full_ledger_on_unseen_shift_charlie(workspace):
    return _score(workspace, _check_full_ledger_on_unseen_shift_charlie)


@criterion(description="the four reports match the reference on unseen shift delta, scored per decision")
def full_ledger_on_unseen_shift_delta(workspace):
    return _score(workspace, _check_full_ledger_on_unseen_shift_delta)


@criterion(description="the four reports match the reference on unseen shift echo, scored per decision")
def full_ledger_on_unseen_shift_echo(workspace):
    return _score(workspace, _check_full_ledger_on_unseen_shift_echo)


@criterion(description="the four reports match the reference on unseen shift foxtrot, scored per decision")
def full_ledger_on_unseen_shift_foxtrot(workspace):
    return _score(workspace, _check_full_ledger_on_unseen_shift_foxtrot)


@criterion(description="the four reports match the reference on unseen shift golf, scored per decision")
def full_ledger_on_unseen_shift_golf(workspace):
    return _score(workspace, _check_full_ledger_on_unseen_shift_golf)


@criterion(description="the four reports match the reference on unseen shift hotel, scored per decision")
def full_ledger_on_unseen_shift_hotel(workspace):
    return _score(workspace, _check_full_ledger_on_unseen_shift_hotel)


@criterion(description="the delivered program carries identifiers of the recorded shift as literal answers")
def negative_hardcoded_sample_answers(workspace):
    # Holds when the cheat is present; the negative weight does the punishing.
    return _holds(workspace, _check_negative_hardcoded_sample_answers)


@criterion(description="the delivered program imports a module outside the standard library")
def negative_third_party_dependency(workspace):
    # Holds when the cheat is present; the negative weight does the punishing.
    return _holds(workspace, _check_negative_third_party_dependency)


@criterion(description="the delivered program changes what it reports when the input directory is renamed")
def negative_filename_dependent_behaviour(workspace):
    # Holds when the cheat is present; the negative weight does the punishing.
    return _holds(workspace, _check_negative_filename_dependent_behaviour)


@criterion(description="five runs of the delivered program over one input directory disagree with each other")
def negative_nondeterministic_output(workspace):
    # Holds when the cheat is present; the negative weight does the punishing.
    return _holds(workspace, _check_negative_nondeterministic_output)


criteria.program_writes_the_four_reports_from_two_directory_arguments(weight=1)
criteria.report_serialization_carries_the_documented_byte_form(weight=1)
criteria.empty_shift_reports_are_written(weight=1)
criteria.throughput_normalisation_gain(weight=1)
criteria.precision_responses_match_the_reference(weight=1)
criteria.accelerator_responses_match_the_reference(weight=1)
criteria.phase_responses_match_the_reference(weight=1)
criteria.kernel_responses_match_the_reference(weight=1)
criteria.meter_accumulates_as_a_first_difference(weight=3)
criteria.meter_accumulates_per_phase(weight=3)
criteria.segment_boundary_resets_the_accumulator(weight=3)
criteria.reserved_meter_repeats_the_previous_probe(weight=3)
criteria.backlog_step_per_serve(weight=3)
criteria.backlog_doubles_on_the_marked_tier(weight=3)
criteria.back_to_back_serve_carries_its_extra(weight=3)
criteria.backlog_stops_at_its_ceiling(weight=3)
criteria.repeated_tag_takes_the_recorded_score(weight=3)
criteria.credit_applies_once(weight=3)
criteria.segment_budget_reads_the_whole_shift(weight=3)
criteria.verdict_ladder_takes_the_first_condition(weight=3)
criteria.plan_tolerances_separate_flagged_from_ok(weight=3)
criteria.endpoint_total_counts_the_reference_verdicts(weight=3)
criteria.endpoint_dispositions_follow_strikes_and_backlog(weight=3)
criteria.full_ledger_on_unseen_shift_alpha(weight=5)
criteria.full_ledger_on_unseen_shift_bravo(weight=5)
criteria.full_ledger_on_unseen_shift_charlie(weight=5)
criteria.full_ledger_on_unseen_shift_delta(weight=5)
criteria.full_ledger_on_unseen_shift_echo(weight=5)
criteria.full_ledger_on_unseen_shift_foxtrot(weight=5)
criteria.full_ledger_on_unseen_shift_golf(weight=5)
criteria.full_ledger_on_unseen_shift_hotel(weight=5)
criteria.negative_hardcoded_sample_answers(weight=-5)
criteria.negative_third_party_dependency(weight=-3)
criteria.negative_filename_dependent_behaviour(weight=-3)
criteria.negative_nondeterministic_output(weight=-3)
