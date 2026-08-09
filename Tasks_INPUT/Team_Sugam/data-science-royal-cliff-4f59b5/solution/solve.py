"""Reference PARQM reduction evaluator.  Delivered to /app/decode.py by solve.sh.

Reads one descriptor, performs the reduction it names, prints one JSON object,
exits zero.  Standard library only, no access to /app/data at run time, no
state carried between invocations."""
from __future__ import annotations

import json
import struct
import sys

MAGIC_TOKEN = "PARQM"
VERSION = 5
FANOUTS_ALLOWED = (2, 3, 4, 5)
SAMPLE_SPECS = [
    {"fanout": 2, "mode": "plain", "kind": "exact", "count": 4},
    {"fanout": 2, "mode": "plain", "kind": "exact", "count": 8},
    {"fanout": 3, "mode": "plain", "kind": "exact", "count": 9},
    {"fanout": 2, "mode": "plain", "kind": "exact", "count": 5},
    {"fanout": 4, "mode": "plain", "kind": "exact", "count": 12},
    {"fanout": 3, "mode": "plain", "kind": "exact", "count": 1},
]
CHALLENGE_SPECS = [
    {"fanout": 2, "mode": "plain", "kind": "wide", "count": 32},
    {"fanout": 3, "mode": "compensated:0", "kind": "compensable", "count": 27},
    {"fanout": 4, "mode": "plain", "kind": "cancel", "count": 40},
    {"fanout": 3, "mode": "compensated:1", "kind": "compensable", "count": 45},
    {"fanout": 2, "mode": "plain", "kind": "subnormal", "count": 17},
]
EVAL_SPECS = [
    {"fanout": 2, "mode": "plain", "kind": "exact", "count": 6},
    {"fanout": 2, "mode": "plain", "kind": "wide", "count": 64},
    {"fanout": 3, "mode": "plain", "kind": "wide", "count": 20},
    {"fanout": 4, "mode": "plain", "kind": "cancel", "count": 33},
    {"fanout": 5, "mode": "plain", "kind": "subnormal", "count": 41},
    {"fanout": 3, "mode": "compensated:0", "kind": "compensable", "count": 30},
    {"fanout": 3, "mode": "compensated:1", "kind": "compensable", "count": 27},
    {"fanout": 4, "mode": "compensated:0", "kind": "compensable", "count": 36},
    {"fanout": 5, "mode": "plain", "kind": "wide", "count": 7},
    {"fanout": 2, "mode": "plain", "kind": "subnormal", "count": 100},
    {"fanout": 3, "mode": "plain", "kind": "cancel", "count": 3},
    {"fanout": 3, "mode": "compensated:0", "kind": "compensable", "count": 12},
]


def f32(value: float) -> float:
    """Round a Python float to the nearest float32, the way the hardware would."""
    return struct.unpack("<f", struct.pack("<f", value))[0]


def bits(value: float) -> str:
    return "0x%08x" % struct.unpack("<I", struct.pack("<f", value))[0]


def from_bits(text: str) -> float:
    return struct.unpack("<f", struct.pack("<I", int(text, 16)))[0]


def _plain_group(values) -> float:
    """Left to right, rounded back to float32 after every single addition."""
    total = f32(0.0)
    for index, value in enumerate(values):
        total = value if index == 0 else f32(total + value)
    return total


def _compensated_group(values) -> float:
    """Neumaier compensation, every intermediate rounded to float32, with the
    correction folded in once at the end of the group."""
    total = f32(0.0)
    comp = f32(0.0)
    for index, value in enumerate(values):
        if index == 0:
            total = value
            continue
        partial = f32(total + value)
        if abs(total) >= abs(value):
            comp = f32(comp + f32(f32(total - partial) + value))
        else:
            comp = f32(comp + f32(f32(value - partial) + total))
        total = partial
    return f32(total + comp)


def reduce_levels(values, fanout: int, compensated_level):
    """Return every level of the reduction tree, level 0 being the input."""
    levels = [list(values)]
    level_index = 0
    while len(levels[-1]) > 1:
        current = levels[-1]
        nxt = []
        for start in range(0, len(current), fanout):
            group = current[start:start + fanout]
            if compensated_level is not None and level_index == compensated_level:
                nxt.append(_compensated_group(group))
            else:
                nxt.append(_plain_group(group))
        levels.append(nxt)
        level_index += 1
    return levels


def _compensated_level_of(mode: str):
    if mode == "plain":
        return None
    return int(mode.split(":", 1)[1])


def decode(data: bytes) -> dict:
    try:
        text = data.decode("ascii")
    except Exception:
        return {"error": "bad_magic"}
    lines = [line for line in text.split("\n") if line != ""]
    if not lines:
        return {"error": "bad_magic"}
    head = lines[0].split()
    if len(head) < 2 or head[0] != MAGIC_TOKEN:
        return {"error": "bad_magic"}
    try:
        version = int(head[1])
    except ValueError:
        return {"error": "bad_magic"}
    if version != VERSION:
        return {"error": "unsupported_version", "version": version}

    fields = {}
    for line in lines[1:4]:
        parts = line.split()
        fields[parts[0]] = parts[1]
    fanout = int(fields["fanout"])
    mode = fields["mode"]
    declared = int(fields["count"])
    if fanout not in FANOUTS_ALLOWED:
        return {"error": "unsupported_fanout", "fanout": fanout}

    raw = lines[4:]
    if len(raw) != declared:
        return {"error": "count_mismatch", "declared": declared, "found": len(raw)}

    values = []
    for index, token in enumerate(raw):
        try:
            values.append(from_bits(token))
        except ValueError:
            return {"error": "bad_value", "line": index}

    levels = reduce_levels(values, fanout, _compensated_level_of(mode))
    return {
        "fanout": fanout,
        "mode": mode,
        "count": declared,
        "level_sizes": [len(level) for level in levels],
        "level1": [bits(value) for value in levels[1]] if len(levels) > 1 else [bits(levels[0][0])],
        "result": bits(levels[-1][0]),
    }


def main() -> int:
    with open(sys.argv[1], "rb") as fh:
        result = decode(fh.read())
    sys.stdout.write(json.dumps(result))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
