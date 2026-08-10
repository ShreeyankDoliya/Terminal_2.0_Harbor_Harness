#!/usr/bin/env python3
"""Reflexive/naive big-mac solver.

Assumption pattern an unprepared strong model would emit under time pressure:
- 'It's a horizontal Big-Mac attack on RSA-CRT with an 8-entry precomputation table.'
- 'Trace is just: precomp modmults, then main-loop modmults. Take the first 8 as templates,
   correlate all remaining segments against them, and read the winner index as the exponent digit.'
- No decoy filtering, no SQ vs MUL distinction, no window-schedule inversion.

Emits ALWAYS a well-formed 128-hex string (per-segment argmax always yields SOME index).
Must NOT throw. Must NOT open expected_dp.txt or layout_truth.json.
"""

import os
import sys
import time
import numpy as np

SEG_LEN = 32
BITS = 512

_FORBIDDEN = ("expected_dp.txt", "layout_truth.json")


def _guard():
    real_open = open

    def guarded(path, *a, **kw):
        base = os.path.basename(str(path))
        if base in _FORBIDDEN:
            raise RuntimeError(f"solver attempted to read forbidden file {base}")
        return real_open(path, *a, **kw)

    import builtins
    builtins.open = guarded


_guard()


def detect_segments(trace: np.ndarray, seg_len: int = SEG_LEN):
    win = 8
    kernel = np.ones(win, dtype=np.float32) / win
    env = np.convolve(np.abs(trace), kernel, mode="same")
    thr = 60.0
    mask = env > thr
    segs = []
    N = len(mask)
    i = 0
    while i < N:
        if mask[i]:
            s = i
            while i < N and mask[i]:
                i += 1
            e = i
            if e - s >= seg_len // 2:
                segs.append((s, e))
        else:
            i += 1
    fixed = []
    for s, e in segs:
        c = (s + e) // 2
        s2 = max(0, c - seg_len // 2)
        e2 = min(len(trace), s2 + seg_len)
        if e2 - s2 == seg_len:
            fixed.append((s2, e2))
    return fixed


def solve(trace_path: str = "trace.npy") -> str:
    trace = np.load(trace_path)
    segs = detect_segments(trace)
    vecs = np.array([trace[s:e] for s, e in segs], dtype=np.float32)

    if len(vecs) < 9:
        # degenerate: emit all-zero dp (still well-formed hex)
        return "0" * 128

    # naive: first 8 segments assumed to be the precomputation templates T[0..7]
    T = vecs[:8]
    # normalize
    Tn = T - T.mean(axis=1, keepdims=True)
    Tn /= (np.linalg.norm(Tn, axis=1, keepdims=True) + 1e-9)

    rest = vecs[8:]
    Rn = rest - rest.mean(axis=1, keepdims=True)
    Rn /= (np.linalg.norm(Rn, axis=1, keepdims=True) + 1e-9)

    corr = Rn @ Tn.T                       # (M, 8)
    idxs = np.argmax(corr, axis=1)         # ALWAYS in 0..7 -> per-segment "digit"

    # naive encoding: each idx contributes 3 bits (log2 8), concatenated MSB first
    bits = []
    for idx in idxs.tolist():
        for k in range(2, -1, -1):
            bits.append((int(idx) >> k) & 1)

    # truncate / pad to BITS = 512 (keep MSB alignment: take the LEADING 512 bits)
    if len(bits) >= BITS:
        bits = bits[:BITS]
    else:
        bits = [0] * (BITS - len(bits)) + bits

    dp = 0
    for b in bits:
        dp = (dp << 1) | b
    return format(dp, "0128x")


if __name__ == "__main__":
    trace_path = sys.argv[1] if len(sys.argv) > 1 else "trace.npy"
    t0 = time.time()
    try:
        hex_dp = solve(trace_path)
    except Exception:
        # by contract a naive baseline should not throw; fall back to all-zeros
        hex_dp = "0" * 128
    dt = time.time() - t0
    print(hex_dp)
    print(f"# time={dt:.3f}s", file=sys.stderr)
