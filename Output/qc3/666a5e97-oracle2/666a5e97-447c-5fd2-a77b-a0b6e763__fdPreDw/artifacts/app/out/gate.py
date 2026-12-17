#!/usr/bin/env python3
"""Inference gate: reduce one shift of metered probes into the four reports."""
import csv
import json
import os
import sys

SPAN_MULTIPLIER = 4
REPLAY_BIAS = 2
NORMALISATION_GAIN = 800
WIDE_ACCELERATOR = "fpga"
WIDE_SCALE = 5
REPEAT_METER = -1
SEGMENT_MODE = "reset"
DRAIN_MODE = "drain"
CREDIT_MODE = "refund"
SERVE_MODE = "serve"
VOID_MODE = "abort"
SETUP_MODES = ("reset", "refund")
RECORD_DEPTH = 4
CREDIT_DIVISOR = 3
BACKLOG_DIVISOR = 30
DOUBLING_TIER = 3
RUN_SURCHARGE = 9
BACKLOG_CAP = 120
BUDGET_STRIDE = 400
BUDGET_SPREAD = 25
QUARANTINE_STRIKES = 3
THROTTLE_BACKLOG = 40
BAND_LADDER = (("saturate", 300), ("high", 150), ("base", 55))
BAND_FLOOR = "idle"
BAND_NAMES = ("base", "high", "idle", "saturate")
VERDICT_NAMES = ("flagged", "ok", "rejected", "setup", "void")
COUNTING_VERDICTS = ("ok", "flagged")
PLAN_CEILING = {"gold": 60, "silver": 38, "bronze": 17, "trial": 0}


def ratio(numerator, denominator):
    return lambda value: value * numerator // denominator


def offset(delta):
    return lambda value: value + delta


def quantise(step):
    return lambda value: value - (value % step)


PRECISION_RESPONSE = {
    "fp16": ratio(7, 8),
    "bf16": offset(11),
    "int8": ratio(3, 2),
}
ACCELERATOR_RESPONSE = {
    "cuda": ratio(6, 5),
    "rocm": offset(-13),
    "xla": ratio(4, 5),
    "npu": offset(8),
    "fpga": quantise(7),
    "wasm": ratio(1, 3),
}
PHASE_RESPONSE = {
    "decode": ratio(9, 10),
    "batch": offset(14),
}
KERNEL_RESPONSE = {
    "fused": ratio(5, 4),
    "eager": offset(-9),
    "traced": offset(6),
}

RESPONSE_ORDER = (
    ("precision", PRECISION_RESPONSE),
    ("accel", ACCELERATOR_RESPONSE),
    ("phase", PHASE_RESPONSE),
    ("kernel", KERNEL_RESPONSE),
)


def keyed_rows(directory, stem, key, prefix=""):
    handle = open(os.path.join(directory, prefix + stem), "r", encoding="utf-8", newline="")
    try:
        return dict((row[key], row) for row in csv.DictReader(handle))
    finally:
        handle.close()


def jsonl_rows(directory, stem, prefix=""):
    handle = open(os.path.join(directory, prefix + stem), "r", encoding="utf-8")
    try:
        return [json.loads(text) for text in handle if text.strip()]
    finally:
        handle.close()


def read_shift(directory, prefix=""):
    runtimes = keyed_rows(directory, "runtimes.csv", "runtime", prefix)
    variants = keyed_rows(directory, "variants.csv", "variant", prefix)
    callers = keyed_rows(directory, "callers.csv", "caller", prefix)
    stations = keyed_rows(directory, "endpoints.csv", "endpoint", prefix)
    probes = jsonl_rows(directory, "probes.jsonl", prefix)
    probes.sort(key=lambda entry: int(entry["seq"]))
    return runtimes, variants, callers, stations, probes


def charged_precision(variants, name):
    entry = variants[name]
    parent = entry["base"]
    return variants[parent]["precision"] if parent else entry["precision"]


class Station:
    """One endpoint and every piece of state it carries across the shift."""

    def __init__(self, row, runtimes, variants):
        runtime = runtimes[row["runtime"]]
        self.name = row["endpoint"]
        self.tier = int(row["tier"])
        self.accel = row["accel"]
        self.kernel = runtime["kernel"]
        self.floor = int(runtime["floor"])
        self.precision = charged_precision(variants, row["variant"])
        self.budget = self.floor
        self.backlog = 0
        self.strikes = 0
        self.serving = False
        self.credit = False
        self.record = []
        self.tracks = {}

    def meter_of(self, probe):
        """Undo the first difference the meter column stores."""
        if probe["mode"] == SEGMENT_MODE:
            self.tracks.clear()
        phase = probe["phase"]
        stored = int(probe["meter"])
        if stored == REPEAT_METER:
            level = self.tracks.get(phase, 0)
        elif phase in self.tracks:
            level = self.tracks[phase] + stored
        else:
            level = stored
        self.tracks[phase] = level
        return level * WIDE_SCALE if self.accel == WIDE_ACCELERATOR else level

    def recall(self, tag):
        for held_tag, held_score in reversed(self.record):
            if held_tag == tag:
                return held_score
        return None

    def remember(self, tag, score):
        self.record.append((tag, score))
        del self.record[:-RECORD_DEPTH]

    def advance(self, probe, width, verdict, running_total):
        mode = probe["mode"]
        if verdict == "rejected":
            self.strikes += 1
        if mode == SEGMENT_MODE:
            self.budget = self.floor + (running_total // BUDGET_STRIDE) % BUDGET_SPREAD
        elif mode == DRAIN_MODE:
            self.backlog = 0
        elif mode == CREDIT_MODE:
            self.credit = True
        elif mode == SERVE_MODE:
            step = width // BACKLOG_DIVISOR
            if self.tier == DOUBLING_TIER:
                step *= 2
            if self.serving:
                step += RUN_SURCHARGE
            self.backlog = min(self.backlog + step, BACKLOG_CAP)
        self.serving = mode == SERVE_MODE
        self.remember(probe["tag"], probe["_score"])


def batch_width(probe):
    spans = int(probe["spans"])
    span = spans * SPAN_MULTIPLIER if spans > 0 else int(probe["rows"])
    return span * (int(probe["replays"]) + REPLAY_BIAS)


def band_of(score):
    for name, edge in BAND_LADDER:
        if score >= edge:
            return name
    return BAND_FLOOR


def verdict_of(mode, band, backlog_before, plan):
    if mode in SETUP_MODES:
        return "setup"
    if mode == VOID_MODE:
        return "void"
    if band == BAND_FLOOR:
        return "rejected"
    return "flagged" if backlog_before > PLAN_CEILING[plan] else "ok"


def score_probe(station, probe, width):
    """Walk the response chain, clamping at zero before every next stage."""
    figure = max(station.meter_of(probe) - station.budget, 0)
    figure = max(figure * NORMALISATION_GAIN // width, 0)
    axis_value = {"precision": station.precision, "accel": station.accel,
                  "phase": probe["phase"], "kernel": station.kernel}
    for axis, table in RESPONSE_ORDER:
        response = table.get(axis_value[axis])
        if response is not None:
            figure = response(figure)
        figure = max(figure, 0)
    backlog_before = station.backlog
    score = max(figure - backlog_before, 0)
    recalled = station.recall(probe["tag"])
    if recalled is not None:
        score = recalled
    if station.credit:
        score //= CREDIT_DIVISOR
        station.credit = False
    return backlog_before, score


def reduce_shift(runtimes, variants, callers, stations, probes):
    desks = dict((name, Station(row, runtimes, variants)) for name, row in stations.items())
    verdicts = []
    running_total = 0
    for probe in probes:
        station = desks[probe["endpoint"]]
        width = batch_width(probe)
        backlog_before, score = score_probe(station, probe, width)
        band = band_of(score)
        plan = callers[probe["caller"]]["plan"]
        verdict = verdict_of(probe["mode"], band, backlog_before, plan)
        verdicts.append({
            "backlog_before": backlog_before,
            "band": band,
            "caller": probe["caller"],
            "endpoint": probe["endpoint"],
            "mode": probe["mode"],
            "phase": probe["phase"],
            "score": score,
            "seq": int(probe["seq"]),
            "tag": probe["tag"],
            "verdict": verdict,
        })
        running_total += score
        probe["_score"] = score
        station.advance(probe, width, verdict, running_total)
    return desks, verdicts


def endpoint_rollup(desks, verdicts):
    grouped = dict((name, []) for name in desks)
    for entry in verdicts:
        grouped[entry["endpoint"]].append(entry)
    rows = []
    for name in sorted(desks):
        station = desks[name]
        mine = grouped[name]
        counted = [entry for entry in mine if entry["verdict"] in COUNTING_VERDICTS]
        leader = None
        for entry in counted:
            if leader is None or (entry["score"], entry["seq"]) > (leader["score"], leader["seq"]):
                leader = entry
        if station.strikes >= QUARANTINE_STRIKES:
            disposition = "quarantine"
        elif station.backlog > THROTTLE_BACKLOG:
            disposition = "throttle"
        else:
            disposition = "clear"
        tally = dict((name_, 0) for name_ in BAND_NAMES)
        for entry in mine:
            tally[entry["band"]] += 1
        rows.append({
            "backlog_end": station.backlog,
            "bands": tally,
            "budget_end": station.budget,
            "counted": len(counted),
            "disposition": disposition,
            "endpoint": name,
            "flagged": sum(1 for entry in mine if entry["verdict"] == "flagged"),
            "probes": len(mine),
            "score_total": sum(entry["score"] for entry in counted),
            "strikes": station.strikes,
            "top_score": max([entry["score"] for entry in counted] + [0]),
            "top_tag": leader["tag"] if leader else None,
        })
    return rows


def precision_rollup(desks, endpoint_rows):
    buckets = {}
    for row in endpoint_rows:
        name = desks[row["endpoint"]].precision
        bucket = buckets.setdefault(name, {"precision": name, "endpoints": 0,
                                           "probes": 0, "score_total": 0, "flagged": 0})
        bucket["endpoints"] += 1
        bucket["probes"] += row["probes"]
        bucket["score_total"] += row["score_total"]
        bucket["flagged"] += row["flagged"]
    return [buckets[name] for name in sorted(buckets)]


def shift_rollup(verdicts, endpoint_rows):
    bands = dict((name, 0) for name in BAND_NAMES)
    outcomes = dict((name, 0) for name in VERDICT_NAMES)
    for entry in verdicts:
        bands[entry["band"]] += 1
        outcomes[entry["verdict"]] += 1
    leader = None
    for row in endpoint_rows:
        if leader is None or (row["score_total"], row["endpoint"]) > (leader["score_total"], leader["endpoint"]):
            leader = row
    return {
        "by_band": bands,
        "by_verdict": outcomes,
        "endpoints": len(endpoint_rows),
        "probes": len(verdicts),
        "quarantined": sorted(row["endpoint"] for row in endpoint_rows
                              if row["disposition"] == "quarantine"),
        "score_total": sum(row["score_total"] for row in endpoint_rows),
        "top_endpoint": leader["endpoint"] if leader else None,
    }


def reduce_directory(directory, prefix=""):
    runtimes, variants, callers, stations, probes = read_shift(directory, prefix)
    desks, verdicts = reduce_shift(runtimes, variants, callers, stations, probes)
    endpoint_rows = endpoint_rollup(desks, verdicts)
    return (verdicts, endpoint_rows, precision_rollup(desks, endpoint_rows),
            shift_rollup(verdicts, endpoint_rows))


def as_lines(records):
    return "".join(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
                   for record in records)


def as_document(document):
    return json.dumps(document, sort_keys=True, indent=2) + "\n"


def as_table(rows):
    body = ["precision,endpoints,probes,score_total,flagged"]
    for row in rows:
        body.append("%s,%d,%d,%d,%d" % (row["precision"], row["endpoints"],
                                        row["probes"], row["score_total"], row["flagged"]))
    return "\n".join(body) + "\n"


def rendered(verdicts, endpoint_rows, class_rows, shift):
    return {
        "verdicts.jsonl": as_lines(verdicts),
        "endpoints.json": as_document({"endpoints": endpoint_rows}),
        "precision.csv": as_table(class_rows),
        "shift.json": as_document(shift),
    }


def emit(out_dir, payload):
    for name, text in payload.items():
        target = open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="")
        try:
            target.write(text)
        finally:
            target.close()


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: gate.py <input directory> <output directory>\n")
        return 2
    os.makedirs(argv[2], exist_ok=True)
    emit(argv[2], rendered(*reduce_directory(argv[1])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
