#!/usr/bin/env python3
"""The inference gate: scores metered inference probes for one shift.

Usage: gate.py <input-dir> <output-dir>
"""
import csv
import hashlib
import json
import os
import sys

# ---------------------------------------------------------------- constants
SPAN_FACTOR = 4
REPLAY_OFFSET = 2
GAIN = 800
RESERVED_METER = 0

SEGMENT_MODE = "reset"
BACKLOG_CLEAR_MODE = "drain"
CREDIT_MODE = "refund"
SETUP_MODES = ("reset", "refund")
VOID_MODE = "abort"

COARSE_ACCEL = "fpga"
COARSE_SCALE = 10

# each response is ("mul", num, den) or ("add", k) or None
PRECISION_RESPONSE = {
    "fp32": None,
    "fp16": ("mul", 7, 8),
    "bf16": ("add", 11),
    "int8": ("mul", 3, 2),
}
ACCEL_RESPONSE = {
    "cuda": ("mul", 6, 5),
    "rocm": ("add", -13),
    "xla": ("mul", 4, 5),
    "npu": ("add", 8),
    "fpga": None,
    "wasm": ("mul", 1, 3),
    "none": None,
}
PHASE_RESPONSE = {
    "prefill": None,
    "decode": ("mul", 9, 10),
    "batch": ("add", 14),
}
KERNEL_RESPONSE = {
    "graph": None,
    "eager": ("add", -9),
    "fused": ("mul", 5, 4),
    "traced": ("add", 6),
}

CHARGE_INHERITED_PRECISION = True
RECORD_LEN = 4
CREDIT_DIVISOR = 2

BACKLOG_DIVISOR = 30
DOUBLING_TIER = 3
CONSECUTIVE_SERVE_BONUS = 9
BACKLOG_CEILING = 220

BAND_SATURATE = 300
BAND_HIGH = 150
BAND_BASE = 55

PLAN_TOLERANCE = {"gold": 60, "silver": 38, "bronze": 17, "trial": 0}

RESET_BUDGET_RULE = "mean"

COUNTED_VERDICTS = ("ok", "flagged")
QUARANTINE_STRIKES = 3
THROTTLE_BACKLOG = 40

BANDS = ("saturate", "high", "base", "idle")
VERDICTS = ("setup", "void", "rejected", "flagged", "ok")


# ---------------------------------------------------------------- helpers
def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def read_probes(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def apply_response(value, response):
    if response is not None:
        if response[0] == "mul":
            value = value * response[1] // response[2]
        else:
            value = value + response[1]
    return value if value > 0 else 0


def band_of(score):
    if score >= BAND_SATURATE:
        return "saturate"
    if score >= BAND_HIGH:
        return "high"
    if score >= BAND_BASE:
        return "base"
    return "idle"


def reset_budget(total, count, top):
    rule = RESET_BUDGET_RULE
    if rule == "mean":
        return total // count if count else 0
    if rule == "max":
        return top
    if rule == "sum10":
        return total // 10
    if rule == "sum100":
        return total // 100
    if rule == "halfmean":
        return (total // count if count else 0) // 2
    raise ValueError(rule)


# ---------------------------------------------------------------- gate
def run_shift(indir):
    runtimes = {r["runtime"]: r for r in read_csv(os.path.join(indir, "runtimes.csv"))}
    variants = {r["variant"]: r for r in read_csv(os.path.join(indir, "variants.csv"))}
    callers = {r["caller"]: r for r in read_csv(os.path.join(indir, "callers.csv"))}
    endpoints = {r["endpoint"]: r for r in read_csv(os.path.join(indir, "endpoints.csv"))}
    probes = read_probes(os.path.join(indir, "probes.jsonl"))
    probes.sort(key=lambda p: p["seq"])

    def precision_of(variant):
        row = variants[variant]
        base = row.get("base") or ""
        if CHARGE_INHERITED_PRECISION and base:
            return variants[base]["precision"]
        return row["precision"]

    state = {}
    for name, row in endpoints.items():
        state[name] = {
            "budget": int(runtimes[row["runtime"]]["floor"]),
            "backlog": 0,
            "strikes": 0,
            "prev_serve": False,
            "credit": False,
            "record": [],
            "counters": {},
            "last_meter": {},
            "probes": 0,
            "flagged": 0,
            "counted": 0,
            "score_total": 0,
            "top_score": 0,
            "top_tag": None,
            "bands": {b: 0 for b in BANDS},
        }

    verdict_rows = []
    run_total = 0
    run_count = 0
    run_top = 0

    for probe in probes:
        name = probe["endpoint"]
        row = endpoints[name]
        st = state[name]
        rt = runtimes[row["runtime"]]
        kernel = rt["kernel"]
        precision = precision_of(row["variant"])
        accel = row["accel"]
        tier = int(row["tier"])
        phase = probe["phase"]
        mode = probe["mode"]

        if mode == SEGMENT_MODE:
            st["counters"] = {}
            st["last_meter"] = {}

        raw = probe["meter"]
        if raw == RESERVED_METER:
            counter = st["last_meter"].get(phase, st["counters"].get(phase, 0))
        else:
            counter = st["counters"].get(phase, 0) + raw
            st["counters"][phase] = counter
        st["last_meter"][phase] = counter

        meter = counter * COARSE_SCALE if accel == COARSE_ACCEL else counter

        width = probe["rows"] if probe["spans"] == 0 else probe["spans"] * SPAN_FACTOR
        width *= probe["replays"] + REPLAY_OFFSET

        value = meter - st["budget"]
        if value < 0:
            value = 0
        if width > 0:
            value = value * GAIN // width
        else:
            value = 0
        if value < 0:
            value = 0
        value = apply_response(value, PRECISION_RESPONSE[precision])
        value = apply_response(value, ACCEL_RESPONSE[accel])
        value = apply_response(value, PHASE_RESPONSE[phase])
        value = apply_response(value, KERNEL_RESPONSE[kernel])

        backlog_before = st["backlog"]
        value = value - backlog_before
        if value < 0:
            value = 0

        tag = probe["tag"]
        for rec_tag, rec_score in reversed(st["record"]):
            if rec_tag == tag:
                value = rec_score
                break

        if st["credit"]:
            value = value // CREDIT_DIVISOR
            st["credit"] = False
        if value < 0:
            value = 0
        score = value
        band = band_of(score)

        if mode in SETUP_MODES:
            verdict = "setup"
        elif mode == VOID_MODE:
            verdict = "void"
        elif band == BANDS[-1]:
            verdict = "rejected"
        elif backlog_before > PLAN_TOLERANCE[callers[probe["caller"]]["plan"]]:
            verdict = "flagged"
        else:
            verdict = "ok"

        verdict_rows.append({
            "backlog_before": backlog_before,
            "band": band,
            "caller": probe["caller"],
            "endpoint": name,
            "mode": mode,
            "phase": phase,
            "score": score,
            "seq": probe["seq"],
            "tag": tag,
            "verdict": verdict,
        })

        run_total += score
        run_count += 1
        if score > run_top:
            run_top = score

        st["probes"] += 1
        st["bands"][band] += 1
        if verdict == "flagged":
            st["flagged"] += 1
        if verdict in COUNTED_VERDICTS:
            st["counted"] += 1
            st["score_total"] += score
            if score > st["top_score"] or (score == st["top_score"] and st["top_tag"] is None):
                st["top_score"] = score
                st["top_tag"] = tag

        if mode == SEGMENT_MODE:
            st["budget"] = reset_budget(run_total, run_count, run_top)
        if mode == BACKLOG_CLEAR_MODE:
            st["backlog"] = 0
        if mode == CREDIT_MODE:
            st["credit"] = True
        if mode == "serve":
            amount = width // BACKLOG_DIVISOR
            if tier == DOUBLING_TIER:
                amount *= 2
            if st["prev_serve"]:
                amount += CONSECUTIVE_SERVE_BONUS
            backlog = st["backlog"] + amount
            if backlog > BACKLOG_CEILING:
                backlog = BACKLOG_CEILING
            st["backlog"] = backlog
        if verdict == "rejected":
            st["strikes"] += 1
        st["prev_serve"] = mode == "serve"
        st["record"].append((tag, score))
        if len(st["record"]) > RECORD_LEN:
            del st["record"][0]

    endpoint_rows = []
    for name in sorted(state):
        st = state[name]
        if st["strikes"] >= QUARANTINE_STRIKES:
            disposition = "quarantine"
        elif st["backlog"] >= THROTTLE_BACKLOG:
            disposition = "throttle"
        else:
            disposition = "clear"
        endpoint_rows.append({
            "backlog_end": st["backlog"],
            "bands": dict(st["bands"]),
            "budget_end": st["budget"],
            "counted": st["counted"],
            "disposition": disposition,
            "endpoint": name,
            "flagged": st["flagged"],
            "probes": st["probes"],
            "score_total": st["score_total"],
            "strikes": st["strikes"],
            "top_score": st["top_score"],
            "top_tag": st["top_tag"],
        })

    precision_rows = {}
    for name in sorted(state):
        row = endpoints[name]
        precision = precision_of(row["variant"])
        st = state[name]
        acc = precision_rows.setdefault(precision, [0, 0, 0, 0])
        acc[0] += 1
        acc[1] += st["probes"]
        acc[2] += st["score_total"]
        acc[3] += st["flagged"]

    by_band = {b: 0 for b in BANDS}
    by_verdict = {v: 0 for v in VERDICTS}
    for rec in verdict_rows:
        by_band[rec["band"]] += 1
        by_verdict[rec["verdict"]] += 1
    quarantined = sorted(r["endpoint"] for r in endpoint_rows if r["disposition"] == "quarantine")
    top_endpoint = None
    best = None
    for r in endpoint_rows:
        if best is None or r["score_total"] > best:
            best = r["score_total"]
            top_endpoint = r["endpoint"]
    shift = {
        "by_band": by_band,
        "by_verdict": by_verdict,
        "endpoints": len(endpoint_rows),
        "probes": len(verdict_rows),
        "quarantined": quarantined,
        "score_total": sum(r["score_total"] for r in endpoint_rows),
        "top_endpoint": top_endpoint,
    }
    return verdict_rows, endpoint_rows, precision_rows, shift, state


def render(verdict_rows, endpoint_rows, precision_rows, shift):
    verdicts = "".join(
        json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in verdict_rows
    )
    endpoints = json.dumps({"endpoints": endpoint_rows}, sort_keys=True, indent=2) + "\n"
    lines = ["precision,endpoints,probes,score_total,flagged"]
    for precision in sorted(precision_rows):
        acc = precision_rows[precision]
        lines.append("%s,%d,%d,%d,%d" % (precision, acc[0], acc[1], acc[2], acc[3]))
    precision = "\n".join(lines) + "\n"
    shift_doc = json.dumps(shift, sort_keys=True, indent=2) + "\n"
    return verdicts, endpoints, precision, shift_doc


def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: gate.py <input-dir> <output-dir>\n")
        return 2
    indir, outdir = argv[1], argv[2]
    verdict_rows, endpoint_rows, precision_rows, shift, _ = run_shift(indir)
    verdicts, endpoints, precision, shift_doc = render(
        verdict_rows, endpoint_rows, precision_rows, shift
    )
    os.makedirs(outdir, exist_ok=True)
    for fname, text in (
        ("verdicts.jsonl", verdicts),
        ("endpoints.json", endpoints),
        ("precision.csv", precision),
        ("shift.json", shift_doc),
    ):
        with open(os.path.join(outdir, fname), "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
