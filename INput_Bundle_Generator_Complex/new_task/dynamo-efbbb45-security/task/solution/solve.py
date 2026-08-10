#!/usr/bin/env python3
"""Reference solver for the Osprey coded-key cold-boot recovery task.

Reads the published capture and redundancy parameters from the app directory,
performs an exact tail-biting soft-decision maximum-likelihood decode of the
bespoke rate-2/3 recurrence code, and writes the recovered 256-bit master key to
/app/flag.txt as 64 lowercase hex characters plus a single newline.

Pure standard library: the task image ships python3 only (no numpy).
"""
import json
import os
import sys


def par(x):
    return bin(x).count("1") & 1


def main(app_dir):
    with open(os.path.join(app_dir, "params.json")) as f:
        params = json.load(f)
    with open(os.path.join(app_dir, "capture.json")) as f:
        rx = json.load(f)["samples"]

    L = params["info_bits"]
    M = params["register_bits"]
    NST = 1 << M
    MASK = NST - 1
    G0 = int(params["tap_set_a_mask"], 2)
    G1 = int(params["tap_set_b_mask"], 2)

    # transition / output tables
    C0 = [[0, 0] for _ in range(NST)]
    C1 = [[0, 0] for _ in range(NST)]
    NX = [[0, 0] for _ in range(NST)]
    for s in range(NST):
        for u in range(2):
            w = u | (s << 1)
            C0[s][u] = par(w & G0)
            C1[s][u] = par(w & G1)
            NX[s][u] = w & MASK

    # split received stream into per-step sections; odd steps are punctured (no b)
    sect = []
    idx = 0
    for t in range(L):
        r0 = rx[idx]; idx += 1
        if t % 2 == 0:
            r1 = rx[idx]; idx += 1
        else:
            r1 = None
        sect.append((r0, r1))

    INF = float("inf")

    def viterbi(start):
        pm = [INF] * NST
        pm[start] = 0.0
        bp = [None] * L
        for t in range(L):
            r0, r1 = sect[t]
            newpm = [INF] * NST
            newbp = [None] * NST
            for s in range(NST):
                base = pm[s]
                if base == INF:
                    continue
                for u in range(2):
                    ns = NX[s][u]
                    d0 = r0 - (1.0 - 2.0 * C0[s][u])
                    bm = d0 * d0
                    if r1 is not None:
                        d1 = r1 - (1.0 - 2.0 * C1[s][u])
                        bm += d1 * d1
                    cand = base + bm
                    if cand < newpm[ns]:
                        newpm[ns] = cand
                        newbp[ns] = (s, u)
            pm = newpm
            bp[t] = newbp
        es = start  # tail-biting: end state constrained to equal start
        if pm[es] == INF:
            return None, INF
        out = [0] * L
        ns = es
        for t in range(L - 1, -1, -1):
            entry = bp[t][ns]
            if entry is None:
                return None, INF
            ps, u = entry
            out[t] = u
            ns = ps
        return out, pm[es]

    best, bestm = None, INF
    for start in range(NST):
        m, em = viterbi(start)
        if m is not None and em < bestm:
            bestm, best = em, m
    if best is None:
        raise SystemExit("decode failed")

    # reassemble 256 bits (MSB-first per byte) into 32 bytes
    kb = bytearray(L // 8)
    for j in range(L // 8):
        v = 0
        for i in range(8):
            v = (v << 1) | best[j * 8 + i]
        kb[j] = v
    flag = kb.hex()

    with open(os.path.join(app_dir, "flag.txt"), "w") as f:
        f.write(flag + "\n")
    print(flag)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/app")
