#!/usr/bin/env python3
"""PARQM v1.0 reduction descriptor decoder.

Reads a descriptor (one field per line, LF terminated) and prints a single
JSON object describing the exact float32 reduction, or a rejection object.

Numeric model (reconstructed from the DRAFT spec):
  - "Everything in the reduction happens in float32": every arithmetic step
    is carried out on float32 operands and rounded back to float32 (round to
    nearest, ties to even) immediately. A group of `fanout` values is reduced
    left to right as a running float32 sum.
  - Compensated levels use Neumaier summation with the running compensation
    kept in float32 and folded into the sum exactly once at the end of each
    group ("the correction is folded in once per group").
"""

import json
import math
import re
import struct
import sys


# ---------------------------------------------------------------------------
# float32 primitives
# ---------------------------------------------------------------------------

def f32(x):
    """Round a Python (binary64) value to the nearest float32 value.

    Uses the C float cast semantics of struct (round to nearest, ties to
    even). Overflow saturates to the correctly signed infinity.
    """
    try:
        return struct.unpack('<f', struct.pack('<f', x))[0]
    except OverflowError:
        return math.inf if x > 0 else -math.inf


def bits_to_f32(b):
    """Interpret a 32-bit unsigned integer as a float32 value."""
    return struct.unpack('<f', struct.pack('<I', b & 0xFFFFFFFF))[0]


def f32_to_bits(x):
    """Return the 32-bit pattern of the float32 nearest to x."""
    try:
        return struct.unpack('<I', struct.pack('<f', x))[0]
    except OverflowError:
        return 0x7F800000 if x > 0 else 0xFF800000


def hexbits(x):
    return "0x%08x" % f32_to_bits(x)


# ---------------------------------------------------------------------------
# group reductions (all arithmetic in float32)
# ---------------------------------------------------------------------------

def reduce_plain(vals):
    """Left-to-right running float32 sum of a group."""
    s = vals[0]
    for v in vals[1:]:
        s = f32(s + v)
    return s


def reduce_compensated(vals):
    """Neumaier compensated summation in float32.

    The compensation term `c` is accumulated in float32 across the group and
    folded into the running sum exactly once, at the end of the group.
    """
    s = 0.0
    c = 0.0
    for v in vals:
        t = f32(s + v)
        if abs(s) >= abs(v):
            c = f32(c + f32(f32(s - t) + v))
        else:
            c = f32(c + f32(f32(v - t) + s))
        s = t
    return f32(s + c)


def build_levels(vals, fanout, comp_level):
    """Build the reduction tree. comp_level is the level index reduced with
    compensated summation, or None for a fully plain reduction."""
    levels = [vals]
    cur = vals
    idx = 0
    while len(cur) > 1:
        use_comp = (comp_level is not None and idx == comp_level)
        reducer = reduce_compensated if use_comp else reduce_plain
        nxt = [reducer(cur[i:i + fanout]) for i in range(0, len(cur), fanout)]
        levels.append(nxt)
        cur = nxt
        idx += 1
    return levels


# ---------------------------------------------------------------------------
# parsing / rejection
# ---------------------------------------------------------------------------

VALUE_RE = re.compile(r'^0x[0-9a-fA-F]{8}$')


def parse_int(tok):
    try:
        return int(tok)
    except (TypeError, ValueError):
        return None


def decode(text):
    # Split into lines; drop a single trailing empty line from a terminal LF.
    lines = text.split('\n')
    if lines and lines[-1] == '':
        lines = lines[:-1]
    # Normalise any stray carriage returns (spec is LF, be defensive).
    lines = [ln[:-1] if ln.endswith('\r') else ln for ln in lines]

    # --- line 0: header token + version ---
    header = lines[0].split() if len(lines) >= 1 else []
    token = header[0] if len(header) >= 1 else ''
    if token != 'PARQM':
        return {"error": "bad_magic"}

    version_tok = header[1] if len(header) >= 2 else ''
    version = parse_int(version_tok)
    if version != 5:
        return {"error": "unsupported_version",
                "version": version if version is not None else version_tok}

    # --- line 1: fanout ---
    fparts = lines[1].split() if len(lines) >= 2 else []
    fanout_tok = fparts[1] if len(fparts) >= 2 else ''
    fanout = parse_int(fanout_tok)
    if fanout not in (2, 3, 4, 5):
        return {"error": "unsupported_fanout",
                "fanout": fanout if fanout is not None else fanout_tok}

    # --- line 2: mode ---
    mparts = lines[2].split() if len(lines) >= 3 else []
    mode = mparts[1] if len(mparts) >= 2 else ''
    comp_level = None
    if mode == 'plain':
        comp_level = None
    elif mode.startswith('compensated:'):
        comp_level = parse_int(mode.split(':', 1)[1])

    # --- line 3: count ---
    cparts = lines[3].split() if len(lines) >= 4 else []
    declared = parse_int(cparts[1] if len(cparts) >= 2 else '')

    # --- value lines ---
    value_lines = lines[4:]
    found = len(value_lines)
    if declared != found:
        return {"error": "count_mismatch",
                "declared": declared, "found": found}

    # first value line that does not parse (zero-based index)
    for i, ln in enumerate(value_lines):
        if not VALUE_RE.match(ln):
            return {"error": "bad_value", "line": i}

    # --- perform the reduction ---
    vals = [bits_to_f32(int(ln, 16)) for ln in value_lines]
    levels = build_levels(vals, fanout, comp_level)

    level_sizes = [len(l) for l in levels]
    level1 = levels[1] if len(levels) > 1 else levels[0]
    result = levels[-1][0]

    return {
        "fanout": fanout,
        "mode": mode,
        "count": declared,
        "level_sizes": level_sizes,
        "level1": [hexbits(v) for v in level1],
        "result": hexbits(result),
    }


def main():
    try:
        with open(sys.argv[1], 'r', encoding='ascii', errors='replace') as fh:
            text = fh.read()
        obj = decode(text)
    except Exception:
        # Guarantee a clean exit with a valid rejection object.
        obj = {"error": "bad_magic"}
    sys.stdout.write(json.dumps(obj))
    sys.stdout.write('\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
