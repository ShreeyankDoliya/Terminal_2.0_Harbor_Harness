"""
gen_scale.py - parameterized honest 6-leak Primas-style generator.

Usage:  python gen_scale.py SEED SIGMA N Q L

Params must satisfy n | q-1  (needed for a length-n NTT).  Recommended:
    q=3329 (real Kyber prime, 12-bit HW),  n up to 256, L=log2(n).
    q=257  (cross-check with earlier spike; 9-bit HW; n up to 64/128).

Leakage law (audit anchor, exactly one line per share):
        L = hw(share_value_mod_q & MASK) + rng.normal(0.0, sigma)
where hw is bin(...).count("1") and MASK is 0xFFF for q<=4096, 0x1FF for q<=512.

Secret s ~ CBD eta=2 in {-2,-1,0,1,2}^n (real Kyber-512/768 CBD).

Trace layout (public, hard-coded in solvers):
    for each butterfly bf_idx in canonical order:
        samples[10*bf_idx + 2r + share] for r in {in1=0, in2=1, prod=2, out1=3, out2=4}
    padded with decoys HW-of-uniform-mod-q + N(0,sigma) to TRACE_LEN (=next
    power of two after 2 * n_poi to obscure structure).
"""
import numpy as np
import hashlib
import json
import sys

SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 42
SIGMA = float(sys.argv[2]) if len(sys.argv) > 2 else 0.05
N = int(sys.argv[3]) if len(sys.argv) > 3 else 64
Q = int(sys.argv[4]) if len(sys.argv) > 4 else 3329
L = int(sys.argv[5]) if len(sys.argv) > 5 else int(round(np.log2(N)))

if Q == 257:
    HW_MASK = 0x1FF
elif Q == 3329:
    HW_MASK = 0xFFF
else:
    HW_MASK = (1 << int(np.ceil(np.log2(Q)))) - 1


_REVIEWER_PERM_KEY = 0x9e3779b97f4a7c15


def poi_permutation(trace_len):
    return np.random.default_rng([_REVIEWER_PERM_KEY, int(trace_len)]).permutation(int(trace_len))

def hw(v: int) -> int:
    return bin(int(v) & HW_MASK).count("1")


def find_primitive_nth_root(q, n):
    if (q - 1) % n != 0:
        raise ValueError(f"n={n} does not divide q-1={q-1}")
    exp = (q - 1) // n
    for g in range(2, q):
        candidate = pow(g, exp, q)
        if candidate == 1:
            continue
        order = 1
        x = candidate
        while x != 1:
            x = (x * candidate) % q
            order += 1
            if order > n:
                break
        if order == n:
            return candidate
    raise RuntimeError("no primitive n-th root found")


def cbd2(rng, n):
    a = rng.integers(0, 2, size=(n, 2)).sum(axis=1)
    b = rng.integers(0, 2, size=(n, 2)).sum(axis=1)
    return (a - b).astype(np.int64)


def butterfly_graph(n, L, q, omega):
    bfs = []
    for l in range(L):
        stride = 1 << l
        for k in range(0, n, 2 * stride):
            for j in range(stride):
                w_exp = (n // (2 * stride)) * j
                w = pow(int(omega), int(w_exp), int(q))
                bfs.append((l, k + j, k + j + stride, w))
    return bfs


def mask_and_leak(rng, val, sigma):
    s2 = int(rng.integers(0, Q))
    s1 = (int(val) - s2) % Q
    L1 = hw(s1) + float(rng.normal(0.0, sigma))
    L2 = hw(s2) + float(rng.normal(0.0, sigma))
    return s1, s2, L1, L2


def main():
    rng = np.random.default_rng(SEED)
    omega = find_primitive_nth_root(Q, N)

    s = cbd2(rng, N)
    s_mod = (s % Q).astype(np.int64)

    bfs = butterfly_graph(N, L, Q, omega)
    n_bfs = len(bfs)

    state = [s_mod.copy()]
    for _ in range(L):
        state.append(state[-1].copy())

    n_pois = n_bfs * 10
    poi = np.zeros(n_pois, dtype=np.float64)

    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        in1_val = int(state[l][a_pos])
        in2_val = int(state[l][b_pos])
        prod_val = (w * in2_val) % Q
        out1_val = (in1_val + prod_val) % Q
        out2_val = (in1_val - prod_val) % Q

        state[l + 1][a_pos] = out1_val
        state[l + 1][b_pos] = out2_val

        base = 10 * bf_idx
        for role, val in enumerate([in1_val, in2_val, prod_val, out1_val, out2_val]):
            s1, s2, L1, L2 = mask_and_leak(rng, val, SIGMA)
            poi[base + 2 * role]     = L1
            poi[base + 2 * role + 1] = L2

    trace_len = 1
    while trace_len < 2 * n_pois:
        trace_len <<= 1
    n_decoys = trace_len - n_pois
    decoy_vals = rng.integers(0, Q, size=n_decoys)
    decoy_hw = np.array([hw(int(v)) for v in decoy_vals], dtype=np.float64)
    decoys = decoy_hw + rng.normal(0.0, SIGMA, size=n_decoys)
    canonical = np.concatenate([poi, decoys]).astype(np.float32)
    perm = poi_permutation(canonical.shape[0])
    trace = np.empty_like(canonical)
    trace[perm] = canonical
    np.save("trace.npy", trace)

    with open("expected_s.txt", "w") as f:
        for v in s:
            f.write(f"{int(v)}\n")

    with open("layout_truth.json", "w") as f:
        json.dump(dict(
            variant="scale_6leak", n=N, q=Q, L=L, omega=omega, sigma=SIGMA,
            seed=SEED, hw_mask=HW_MASK,
            trace_len=int(trace.shape[0]), n_pois=int(n_pois),
            butterflies=[list(b) for b in bfs],
        ), f)

    with open("gen_meta.txt", "w") as f:
        f.write(f"variant=scale_6leak n={N} q={Q} L={L} omega={omega} "
                f"sigma={SIGMA} seed={SEED} hw_mask={hex(HW_MASK)}\n")
        f.write(f"trace_len={int(trace.shape[0])} n_pois={int(n_pois)}\n")
        with open("trace.npy", "rb") as tf:
            f.write(f"sha256(trace.npy)={hashlib.sha256(tf.read()).hexdigest()}\n")

    print(f"seed={SEED} sigma={SIGMA} n={N} q={Q} L={L} omega={omega} "
          f"trace_len={trace.shape[0]} n_pois={n_pois}")


if __name__ == "__main__":
    main()
