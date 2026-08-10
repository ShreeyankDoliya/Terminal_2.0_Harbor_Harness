#!/usr/bin/env python3
"""Deterministic generator for RSA-CRT big-mac calibration spike.

Given a SEED, produces:
- trace.npy       : 1-D float32 side-channel trace
- expected_dp.txt : 128 lowercase hex chars (true 512-bit dp) + newline
- layout_truth.json : reviewer-only ground truth (segment boundaries, template order, decoy positions)

Model (abstracted for calibration; NOT a shippable simulator):
- 512-bit primes p,q via seeded Miller-Rabin; e=65537; dp = d mod (p-1)
- Sliding-window w=4 with odd-power table T[j]=m^(2j+1) mod p, j in 0..7
- Every modmult contributes a 32-sample "signature" = HW(low-16-bit limbs of a characteristic value) + N(0, sigma)
    * Precomp segment j: characteristic = T[j]      (produces template j)
    * Main-loop SQ:      characteristic = running    (unique random-ish per SQ)
    * Main-loop MUL(j):  characteristic = T[j]      (matches template j)
    * Decoy:             characteristic = random 512-bit
- 5 decoys are placed BEFORE precomp so the naive "first 8 segments = templates" heuristic extracts wrong templates.
- Variable Gaussian-noise padding between all segments so segment boundaries are not visible from file layout.
"""

import json
import sys
import numpy as np

# --------- calibration constants ---------
SIGMA = 8.0                # per-sample Gaussian noise stdev on byte-value leakage
DECOY_COUNT = 5            # decoys placed BEFORE precomp
PAD_LO, PAD_HI = 40, 150   # noise-only padding samples between segments
W = 4                      # sliding window width
SEG_LEN = 32               # samples per modmult segment (32 x 16-bit limbs of 512-bit modmult)
BITS = 512

# --------- deterministic Miller-Rabin ---------
_SMALL_PRIMES = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47)
_MR_WITNESSES = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)


def is_prime(n: int) -> bool:
    if n < 2:
        return False
    for p in _SMALL_PRIMES:
        if n % p == 0:
            return n == p
    d = n - 1
    r = 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for a in _MR_WITNESSES:
        if a >= n:
            continue
        x = pow(a, d, n)
        if x == 1 or x == n - 1:
            continue
        composite = True
        for _ in range(r - 1):
            x = (x * x) % n
            if x == n - 1:
                composite = False
                break
        if composite:
            return False
    return True


def rand_int(rng: np.random.Generator, bits: int) -> int:
    nbytes = (bits + 7) // 8
    b = rng.bytes(nbytes)
    n = int.from_bytes(b, "big")
    n |= (1 << (bits - 1)) | 1
    return n


def gen_prime(rng: np.random.Generator, bits: int) -> int:
    while True:
        n = rand_int(rng, bits)
        if is_prime(n):
            return n


def modinv(a: int, m: int) -> int:
    # extended Euclid
    g, x, _ = _egcd(a % m, m)
    if g != 1:
        raise ValueError("no inverse")
    return x % m


def _egcd(a: int, b: int):
    if b == 0:
        return a, 1, 0
    g, x1, y1 = _egcd(b, a % b)
    return g, y1, x1 - (a // b) * y1


# --------- signature ---------
DC_BIAS = 128.0


def hw_sig(v: int) -> np.ndarray:
    sig = np.zeros(SEG_LEN, dtype=np.float32)
    for i in range(SEG_LEN):
        limb = (v >> (16 * i)) & 0xFFFF
        sig[i] = DC_BIAS + float(limb & 0xFF)
    return sig


# --------- sliding-window w=4 recoding ---------
def sw_recode(dp: int, w: int = W):
    """Return list of ('SQ',) or ('MUL', j) instructions for LR sliding-window."""
    schedule = []
    n = dp.bit_length()
    i = n - 1
    while i >= 0:
        bit = (dp >> i) & 1
        if bit == 0:
            schedule.append(("SQ",))
            i -= 1
            continue
        # find longest L in [1..w] with bit at (i-L+1) == 1 (odd window)
        L_cap = min(w, i + 1)
        best_L = 1
        for cand in range(L_cap, 0, -1):
            if ((dp >> (i - cand + 1)) & 1) == 1:
                best_L = cand
                break
        v = 0
        for k in range(best_L):
            v = (v << 1) | ((dp >> (i - k)) & 1)
        for _ in range(best_L):
            schedule.append(("SQ",))
        j = (v - 1) // 2
        schedule.append(("MUL", j))
        i -= best_L
    return schedule


# --------- driver ---------
def generate(seed: int, out_dir: str = "."):
    rng = np.random.default_rng(seed)

    # RSA-CRT
    p = gen_prime(rng, BITS)
    q = gen_prime(rng, BITS)
    e = 65537
    phi = (p - 1) * (q - 1)
    # ensure gcd(e, phi) = 1; if not, regenerate q (very unlikely)
    while _egcd(e, phi)[0] != 1:
        q = gen_prime(rng, BITS)
        phi = (p - 1) * (q - 1)
    d = modinv(e, phi)
    dp = d % (p - 1)

    # message + odd-power table
    m = rand_int(rng, BITS) % p
    m2 = (m * m) % p
    T = [None] * 8
    T[0] = m
    for j in range(1, 8):
        T[j] = (T[j - 1] * m2) % p  # T[j] = m^(2j+1)

    # simulate main loop; each segment carries (kind, char_value, meta)
    #   kind ∈ {'SQ','MUL'}; meta = j for MUL, None for SQ
    schedule = sw_recode(dp, W)
    acc = 1
    main_segs = []  # list of (kind, char_value, meta)
    for instr in schedule:
        if instr[0] == "SQ":
            acc = (acc * acc) % p
            main_segs.append(("SQ", acc, None))
        else:
            j = instr[1]
            acc = (acc * T[j]) % p
            main_segs.append(("MUL", T[j], j))

    # Sanity: reference exponentiation matches m^dp mod p
    expected_acc = pow(m, dp, p)
    assert acc == expected_acc, "internal exponentiation mismatch"

    # Build full segment list
    #   [decoys x DECOY_COUNT] + [precomp j=0..7] + main_segs
    segs = []
    for _ in range(DECOY_COUNT):
        dv = rand_int(rng, BITS)
        segs.append(("DECOY", dv, None))
    for j in range(8):
        segs.append(("PRECOMP", T[j], j))
    segs.extend(main_segs)

    # Draw padding lengths + noise; build trace
    pad_lens = rng.integers(PAD_LO, PAD_HI + 1, size=len(segs) + 1)
    total = int(pad_lens.sum()) + SEG_LEN * len(segs)
    trace = np.empty(total, dtype=np.float32)

    seg_boundaries = []  # (start, end, kind, meta)
    cursor = 0
    for i, seg in enumerate(segs):
        pad_n = int(pad_lens[i])
        trace[cursor:cursor + pad_n] = rng.normal(0.0, SIGMA, size=pad_n).astype(np.float32)
        cursor += pad_n
        kind, char_v, meta = seg
        sig = hw_sig(char_v)
        noise = rng.normal(0.0, SIGMA, size=SEG_LEN).astype(np.float32)
        trace[cursor:cursor + SEG_LEN] = sig + noise
        seg_boundaries.append({"start": cursor, "end": cursor + SEG_LEN, "kind": kind, "meta": meta})
        cursor += SEG_LEN
    # trailing pad
    tail_n = int(pad_lens[-1])
    trace[cursor:cursor + tail_n] = rng.normal(0.0, SIGMA, size=tail_n).astype(np.float32)
    cursor += tail_n
    assert cursor == total

    # Persist artifacts
    np.save(f"{out_dir}/trace.npy", trace)
    dp_hex = format(dp, "0128x")
    assert len(dp_hex) == 128
    with open(f"{out_dir}/expected_dp.txt", "w") as f:
        f.write(dp_hex + "\n")

    layout = {
        "seed": seed,
        "sigma": SIGMA,
        "sample_count": int(total),
        "decoy_count": DECOY_COUNT,
        "window_w": W,
        "seg_len": SEG_LEN,
        "pad_range": [PAD_LO, PAD_HI],
        "dp_bit_length": dp.bit_length(),
        "n_precomp": 8,
        "n_main_segments": len(main_segs),
        "segments": seg_boundaries,
        "true_template_hw_vecs": [[int(x) for x in hw_sig(T[j])] for j in range(8)],
    }
    with open(f"{out_dir}/layout_truth.json", "w") as f:
        json.dump(layout, f)

    return {
        "seed": seed,
        "total_samples": total,
        "n_segments": len(segs),
        "n_main": len(main_segs),
        "dp_bit_length": dp.bit_length(),
    }


if __name__ == "__main__":
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "."
    info = generate(seed, out_dir)
    print(json.dumps(info))
