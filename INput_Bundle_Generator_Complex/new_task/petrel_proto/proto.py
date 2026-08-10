#!/usr/bin/env python3
"""Prototype: 2nd-order CPA vs 1st-order Boolean-masked AES-128 round1.
Proves S3 (oracle robustness) and S4 (first-order trap) offline before finalizing.
"""
import sys, time
import numpy as np

SBOX = np.array([
0x63,0x7c,0x77,0x7b,0xf2,0x6b,0x6f,0xc5,0x30,0x01,0x67,0x2b,0xfe,0xd7,0xab,0x76,
0xca,0x82,0xc9,0x7d,0xfa,0x59,0x47,0xf0,0xad,0xd4,0xa2,0xaf,0x9c,0xa4,0x72,0xc0,
0xb7,0xfd,0x93,0x26,0x36,0x3f,0xf7,0xcc,0x34,0xa5,0xe5,0xf1,0x71,0xd8,0x31,0x15,
0x04,0xc7,0x23,0xc3,0x18,0x96,0x05,0x9a,0x07,0x12,0x80,0xe2,0xeb,0x27,0xb2,0x75,
0x09,0x83,0x2c,0x1a,0x1b,0x6e,0x5a,0xa0,0x52,0x3b,0xd6,0xb3,0x29,0xe3,0x2f,0x84,
0x53,0xd1,0x00,0xed,0x20,0xfc,0xb1,0x5b,0x6a,0xcb,0xbe,0x39,0x4a,0x4c,0x58,0xcf,
0xd0,0xef,0xaa,0xfb,0x43,0x4d,0x33,0x85,0x45,0xf9,0x02,0x7f,0x50,0x3c,0x9f,0xa8,
0x51,0xa3,0x40,0x8f,0x92,0x9d,0x38,0xf5,0xbc,0xb6,0xda,0x21,0x10,0xff,0xf3,0xd2,
0xcd,0x0c,0x13,0xec,0x5f,0x97,0x44,0x17,0xc4,0xa7,0x7e,0x3d,0x64,0x5d,0x19,0x73,
0x60,0x81,0x4f,0xdc,0x22,0x2a,0x90,0x88,0x46,0xee,0xb8,0x14,0xde,0x5e,0x0b,0xdb,
0xe0,0x32,0x3a,0x0a,0x49,0x06,0x24,0x5c,0xc2,0xd3,0xac,0x62,0x91,0x95,0xe4,0x79,
0xe7,0xc8,0x37,0x6d,0x8d,0xd5,0x4e,0xa9,0x6c,0x56,0xf4,0xea,0x65,0x7a,0xae,0x08,
0xba,0x78,0x25,0x2e,0x1c,0xa6,0xb4,0xc6,0xe8,0xdd,0x74,0x1f,0x4b,0xbd,0x8b,0x8a,
0x70,0x3e,0xb5,0x66,0x48,0x03,0xf6,0x0e,0x61,0x35,0x57,0xb9,0x86,0xc1,0x1d,0x9e,
0xe1,0xf8,0x98,0x11,0x69,0xd9,0x8e,0x94,0x9b,0x1e,0x87,0xe9,0xce,0x55,0x28,0xdf,
0x8c,0xa1,0x89,0x0d,0xbf,0xe6,0x42,0x68,0x41,0x99,0x2d,0x0f,0xb0,0x54,0xbb,0x16],
dtype=np.uint8)

HW = np.array([bin(x).count("1") for x in range(256)], dtype=np.float64)

def gen(seed, T=800, S=64, sigma=1.0):
    rng = np.random.default_rng(seed)
    key = rng.integers(0, 256, size=16, dtype=np.uint8)
    pt = rng.integers(0, 256, size=(T, 16), dtype=np.uint8)
    # per-byte distinct POI pair among S samples: choose 32 distinct sample idxs
    poi = rng.permutation(S)[:32].reshape(16, 2)  # poi[b]=(val_sample, mask_sample)
    traces = rng.normal(0.0, sigma, size=(T, S))
    # decoy content on every sample: HW of a fresh random byte per (trace,sample)
    decoy_bytes = rng.integers(0, 256, size=(T, S), dtype=np.uint8)
    traces += HW[decoy_bytes]
    for b in range(16):
        m = rng.integers(0, 256, size=T, dtype=np.uint8)
        v = SBOX[pt[:, b] ^ key[b]]
        sv, sm = int(poi[b, 0]), int(poi[b, 1])
        # overwrite decoy at POIs with the true share leakage (+ keep noise already there)
        traces[:, sv] = HW[v ^ m] + rng.normal(0.0, sigma, size=T)
        traces[:, sm] = HW[m] + rng.normal(0.0, sigma, size=T)
    return key, pt, traces, poi

def second_order(pt, traces):
    T, S = traces.shape
    Tc = traces - traces.mean(axis=0, keepdims=True)
    # Pairwise centered-product tensor Q[t,i,j]=Tc[t,i]*Tc[t,j] is byte-INDEPENDENT:
    # compute once, reshape to (T, S*S), reuse for all 16 bytes via a single BLAS matmul.
    Q = (Tc[:, :, None] * Tc[:, None, :]).reshape(T, S * S)   # T x S^2
    Qnorm = np.sqrt((Q ** 2).sum(axis=0)); Qnorm[Qnorm == 0] = 1e-12  # S^2
    di = np.arange(S)
    diag_flat = di * S + di                                   # flat idx of (i,i) pairs
    rec = np.zeros(16, dtype=np.uint8)
    for b in range(16):
        idx = (pt[:, b][:, None].astype(np.int32) ^ np.arange(256)[None, :])
        P = HW[SBOX[idx]]                       # T x 256
        Pc = P - P.mean(axis=0, keepdims=True)
        Pn = np.linalg.norm(Pc, axis=0); Pn[Pn == 0] = 1e-12
        N = Pc.T @ Q                            # 256 x S^2  (BLAS)
        corr = np.abs(N / (Pn[:, None] * Qnorm[None, :]))
        corr[:, diag_flat] = 0.0               # forbid i==j (true 2nd-order pairs only)
        k_best = int(np.argmax(corr) // (S * S))
        rec[b] = k_best
    return rec

def first_order(pt, traces):
    """Textbook 1st-order CPA (the trap). Correlate each single sample vs HW model."""
    T, S = traces.shape
    Tc = traces - traces.mean(axis=0, keepdims=True)
    Tn = np.linalg.norm(Tc, axis=0)
    Tn[Tn == 0] = 1e-12
    rec = np.zeros(16, dtype=np.uint8)
    for b in range(16):
        idx = (pt[:, b][:, None].astype(np.int32) ^ np.arange(256)[None, :])
        P = HW[SBOX[idx]]
        Pc = P - P.mean(axis=0, keepdims=True)
        Pn = np.linalg.norm(Pc, axis=0); Pn[Pn == 0] = 1e-12
        # corr[k, s] = <Pc_k, Tc_s>/(Pn_k*Tn_s)
        num = Pc.T @ Tc                      # 256 x S
        corr = np.abs(num / (Pn[:, None] * Tn[None, :]))
        k_best = int(np.argmax(corr.reshape(256, -1)) // S)
        rec[b] = k_best
    return rec

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "one"
    T = int(sys.argv[2]) if len(sys.argv) > 2 else 800
    S = int(sys.argv[3]) if len(sys.argv) > 3 else 64
    sigma = float(sys.argv[4]) if len(sys.argv) > 4 else 1.0

    if mode == "one":
        key, pt, traces, poi = gen(0, T, S, sigma)
        t0 = time.time(); rec2 = second_order(pt, traces); t2 = time.time() - t0
        t0 = time.time(); rec1 = first_order(pt, traces); t1 = time.time() - t0
        ok2 = int(np.array_equal(rec2, key)); ok1_bytes = int((rec1 == key).sum())
        print(f"params T={T} S={S} sigma={sigma}")
        print(f"2nd-order: match={ok2} ({(rec2==key).sum()}/16) time={t2:.2f}s")
        print(f"1st-order(trap): correct_bytes={ok1_bytes}/16 time={t1:.2f}s  key_match={int(np.array_equal(rec1,key))}")
        print("true key:", key.tobytes().hex())
        print("2nd  rec:", rec2.tobytes().hex())
        print("1st  rec:", rec1.tobytes().hex())

    elif mode == "sweep":
        n = int(sys.argv[5]) if len(sys.argv) > 5 else 100
        ok = 0; worst = 0.0; trap_fullmatch = 0; trap_bytes_total = 0
        for s in range(n):
            key, pt, traces, poi = gen(s, T, S, sigma)
            t0 = time.time(); rec2 = second_order(pt, traces); dt = time.time() - t0
            worst = max(worst, dt)
            if np.array_equal(rec2, key): ok += 1
            rec1 = first_order(pt, traces)
            if np.array_equal(rec1, key): trap_fullmatch += 1
            trap_bytes_total += int((rec1 == key).sum())
        print(f"params T={T} S={S} sigma={sigma} seeds={n}")
        print(f"2nd-order recovery: {ok}/{n}  worst_time={worst:.2f}s")
        print(f"1st-order trap full-key matches: {trap_fullmatch}/{n}  avg_correct_bytes={trap_bytes_total/n:.2f}/16")
