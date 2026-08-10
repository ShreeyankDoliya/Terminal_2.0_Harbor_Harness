#!/usr/bin/env python3
"""Author-only generator for the Osprey coded-key cold-boot recovery task.

Deterministic. Produces the public artifact set under environment/data/ and the
ground-truth flag under tests/expected_flag.txt. This file is NOT shipped in the
task image (solution/ is author-only; Harbor copies only environment/data -> /app).

Crux: the 256-bit master key is stored as a codeword of a bespoke rate-2/3
tail-biting recurrence code and read back as noisy analog samples (a cold-boot
NVRAM capture). Recovering the key requires an exact tail-biting soft-decision
maximum-likelihood decode. Two natural shortcuts -- assuming a zero start state
(no wrap) and slicing the analog samples to hard bits -- SILENTLY return a wrong
key on the shipped instance (enforced by the self-checks below).
"""
import hashlib
import json
import os
import random

# ---- fixed parameters -------------------------------------------------------
MASTER_SEED = b"OSPREY-CONV-v1"
M = 4
NST = 1 << M
MASK = NST - 1
G0 = 0o23  # 0b10011 -> parity taps at register positions {0,1,4}
G1 = 0o35  # 0b11101 -> parity taps at register positions {0,2,3,4}
L = 256    # information bits == master key length in bits
SIGMA_CANDIDATES = [0.50, 0.55, 0.60, 0.45, 0.65]
MAX_NOISE_SEEDS = 6000

HERE = os.path.dirname(os.path.abspath(__file__))
TASK_DIR = os.path.dirname(HERE)                      # .../task
DATA_DIR = os.path.join(TASK_DIR, "environment", "data")
TESTS_DIR = os.path.join(TASK_DIR, "tests")

TAPS_A = [i for i in range(5) if (G0 >> i) & 1]       # [0, 1, 4]
TAPS_B = [i for i in range(5) if (G1 >> i) & 1]       # [0, 2, 3, 4]


def par(x):
    return bin(x).count("1") & 1


def build_tables():
    C0 = [[0, 0] for _ in range(NST)]
    C1 = [[0, 0] for _ in range(NST)]
    NX = [[0, 0] for _ in range(NST)]
    for s in range(NST):
        for u in range(2):
            w = u | (s << 1)
            C0[s][u] = par(w & G0)
            C1[s][u] = par(w & G1)
            NX[s][u] = w & MASK
    return C0, C1, NX


C0, C1, NX = build_tables()


def key_bits():
    kb = hashlib.sha256(b"OSPREY-CONV-KEY|" + MASTER_SEED).digest()[:32]
    bits = []
    for byte in kb:
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)
    return kb, bits


def encode(msg):
    """Tail-biting, rate-1/2 punctured to rate-2/3.

    Register initialised from the last M message bits (wrap-around). Even
    sections emit both parities; odd sections emit only the first parity.
    """
    s = 0
    for i in range(M):
        s |= msg[L - 1 - i] << i
    s0 = s
    tx = []
    for t in range(L):
        u = msg[t]
        w = u | (s << 1)
        b0 = par(w & G0)
        b1 = par(w & G1)
        s = w & MASK
        tx.append(b0)
        if t % 2 == 0:
            tx.append(b1)
    assert s == s0, "tail-biting wrap failed"
    return tx


def sections_from_rx(rx):
    sect = []
    idx = 0
    for t in range(L):
        r0 = rx[idx]; idx += 1
        if t % 2 == 0:
            r1 = rx[idx]; idx += 1
        else:
            r1 = None
        sect.append((r0, r1))
    assert idx == len(rx)
    return sect


def _viterbi(sect, start, end_constrained, hard):
    INF = float("inf")
    pm = [INF] * NST
    pm[start] = 0.0
    bp = [None] * L
    for t in range(L):
        r0, r1 = sect[t]
        if hard:
            hb0 = 1 if r0 < 0 else 0
            hb1 = None if r1 is None else (1 if r1 < 0 else 0)
        newpm = [INF] * NST
        newbp = [None] * NST
        for s in range(NST):
            base = pm[s]
            if base == INF:
                continue
            for u in range(2):
                ns = NX[s][u]
                if hard:
                    bm = 1 if (C0[s][u] != hb0) else 0
                    if hb1 is not None:
                        bm += 1 if (C1[s][u] != hb1) else 0
                else:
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
    if end_constrained:
        es = start
        if pm[es] == INF:
            return None, INF
    else:
        es = min(range(NST), key=lambda k: pm[k])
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


def decode(rx, mode):
    sect = sections_from_rx(rx)
    if mode == "intended":
        best, bestm = None, float("inf")
        for start in range(NST):
            m, em = _viterbi(sect, start, True, False)
            if m is not None and em < bestm:
                bestm, best = em, m
        return best
    if mode == "zerotail_soft":
        m, _ = _viterbi(sect, 0, False, False)
        return m
    if mode == "tb_hard":
        best, bestm = None, float("inf")
        for start in range(NST):
            m, em = _viterbi(sect, start, True, True)
            if m is not None and em < bestm:
                bestm, best = em, m
        return best
    raise ValueError(mode)


def modulate_noise(tx, rng, sigma):
    return [(1.0 - 2.0 * b) + sigma * rng.gauss(0.0, 1.0) for b in tx]


SPEC_MD = """# Osprey NVRAM key-recovery capture

## Provenance

This artifact set is synthetic. It is generated deterministically from a fixed
master seed by the task generator and is not captured from a real device. The
scenario mirrors what a security auditor or incident responder faces when
reconstructing a device master key from a degraded, redundancy-protected NVRAM
image recovered by a cold-boot memory capture. The intended audience is security
auditors and firmware reverse engineers reviewing a key-provisioning subsystem.

## Background

The Osprey provisioning daemon does not store a device's 256-bit master key as
plain bytes. Before it is written to NVRAM the key is expanded through a small
redundancy stage so that ordinary bit rot can be tolerated on read-back. During a
cold-boot capture the NVRAM cells are read while they are still decaying, so each
stored redundancy bit is recovered only as a noisy analog level rather than a
clean zero or one. Your job is to reconstruct the exact 256-bit master key from
this degraded analog capture.

## What is published

* `params.json` -- the exact parameters of the redundancy stage.
* `capture.json` -- the analog levels read from NVRAM, in storage order, one
  float per stored redundancy bit.

## The redundancy stage (forward direction)

Let the 256 key bits be `k[0], k[1], ..., k[255]`, taken most-significant-bit
first within each key byte (so `k[0]` is the top bit of key byte 0).

A 4-bit register `r` is maintained. It is initialised from the last four key
bits with wrap-around: bit `i` of `r` (for `i = 0..3`) is set to `k[255 - i]`.

The stage then walks the key once, `t = 0 .. 255`. At step `t`:

* let `u = k[t]` and form the 5-bit word `w = u | (r << 1)`;
* emit `a = parity(w AND 0b10011)`  (register positions 0, 1, 4);
* on even `t` only, also emit `b = parity(w AND 0b11101)`  (positions 0, 2, 3, 4);
* update `r = w AND 0b1111`.

Here `parity(x)` is the XOR of the bits of `x`. Because the register was seeded
from the tail of the key, after the final step it returns to its initial value;
this wrap-around is part of the construction.

Emitted bits are concatenated in the order produced: for even `t` the pair
`a, b`, for odd `t` the single value `a`. This yields `256 + 128 = 384` stored
redundancy bits `d[0 .. 383]` (a two-thirds information rate).

## The read-back (analog capture)

Each stored bit `d` is written as the level `1 - 2*d` (so `0` stores as `+1.0`
and `1` stores as `-1.0`). The cold-boot read adds independent Gaussian noise of
standard deviation `noise_sigma` (see `params.json`) to every level. The
resulting `384` analog samples, in storage order, are the entries of
`capture.json`.

## Output

Recover the 256-bit master key and write it to `/app/flag.txt` as exactly 64
lowercase hexadecimal characters followed by a single newline, with nothing else
in the file. The bytes are the key in order, most-significant-bit first within
each byte -- i.e. the reassembly of `k[0..255]` back into 32 bytes.
"""


def main():
    kb, msg = key_bits()
    tx = encode(msg)
    assert len(tx) == L + L // 2 == 384

    chosen = None
    scanned = 0
    for sigma in SIGMA_CANDIDATES:
        for nseed in range(MAX_NOISE_SEEDS):
            scanned += 1
            rng = random.Random("OSPREY-CONV-NOISE|%s|%d" % (sigma, nseed))
            rx = modulate_noise(tx, rng, sigma)
            if decode(rx, "intended") != msg:
                continue
            if decode(rx, "zerotail_soft") == msg:
                continue
            if decode(rx, "tb_hard") == msg:
                continue
            chosen = (sigma, nseed, rx)
            break
        if chosen:
            break
    if not chosen:
        raise SystemExit("no valid instance found; widen search")

    sigma, nseed, rx = chosen
    rxq = [round(v, 6) for v in rx]
    assert decode(rxq, "intended") == msg, "quantization broke intended decode"
    assert decode(rxq, "zerotail_soft") != msg, "zerotail shortcut not trapped"
    assert decode(rxq, "tb_hard") != msg, "hard-decision shortcut not trapped"

    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(TESTS_DIR, exist_ok=True)

    params = {
        "info_bits": L,
        "register_bits": M,
        "tap_set_a": TAPS_A,
        "tap_set_a_mask": "0b10011",
        "tap_set_b": TAPS_B,
        "tap_set_b_mask": "0b11101",
        "wrap_around": True,
        "puncture_period": 2,
        "emit_b_on_even_step_only": True,
        "symbol_map": "stored bit b -> level 1 - 2*b (0 -> +1.0, 1 -> -1.0)",
        "noise_sigma": sigma,
        "bit_order": "msb_first_per_byte",
        "stored_bits": len(rxq),
    }
    with open(os.path.join(DATA_DIR, "params.json"), "w") as f:
        json.dump(params, f, indent=2)
        f.write("\n")
    with open(os.path.join(DATA_DIR, "capture.json"), "w") as f:
        json.dump({"samples": rxq}, f)
        f.write("\n")
    with open(os.path.join(DATA_DIR, "spec.md"), "w") as f:
        f.write(SPEC_MD)
    with open(os.path.join(TESTS_DIR, "expected_flag.txt"), "w") as f:
        f.write(kb.hex() + "\n")

    for stale in ("dump.bin", "target_seed.bin", "vectors.json"):
        p = os.path.join(DATA_DIR, stale)
        if os.path.exists(p):
            os.remove(p)

    print("scanned=%d sigma=%s nseed=%d" % (scanned, sigma, nseed))
    print("flag=%s" % kb.hex())
    print("intended==key   :", decode(rxq, "intended") == msg)
    print("zerotail!=key   :", decode(rxq, "zerotail_soft") != msg)
    print("tb_hard !=key   :", decode(rxq, "tb_hard") != msg)


if __name__ == "__main__":
    main()
