"""
gen_6leak.py - Primas-Pessl-Mangard style leak layout.

For every radix-2 butterfly (a, b) -> (a + w*b, a - w*b) at every layer we
mask AND leak both shares of ALL FIVE intermediates:

    in1 = a          (= state[l][a_pos])
    in2 = b          (= state[l][b_pos])
    prod = w * b     (twiddle product)
    out1 = a + w*b   (= state[l+1][a_pos])
    out2 = a - w*b   (= state[l+1][b_pos])

Masks are FRESHLY resampled for every leak (uniform mod q), so re-leaking the
same underlying value at a later butterfly gives an *independent* HW pair.
Under this convention:
    * state[0][pos] value is leaked exactly once (as in1/in2 of layer-0 butterflies)
    * state[l][pos] for 1<=l<=L-1 is leaked TWICE (once as output of layer l-1,
      once as input of layer l), each time with a fresh independent 2-share mask
    * state[L][pos] is leaked once (as output of layer L-1)
    * every twiddle-product prod = w*in2 is leaked once at its butterfly

Trace layout (public, hard-coded in solvers):

    For each butterfly bf_idx in canonical order (l=0..L-1, then within layer),
        samples[10*bf_idx + 0..1]  = HW(in1_share0..1)   + N(0,sigma)
        samples[10*bf_idx + 2..3]  = HW(in2_share0..1)   + N(0,sigma)
        samples[10*bf_idx + 4..5]  = HW(prod_share0..1)  + N(0,sigma)
        samples[10*bf_idx + 6..7]  = HW(out1_share0..1)  + N(0,sigma)
        samples[10*bf_idx + 8..9]  = HW(out2_share0..1)  + N(0,sigma)

    32 butterflies * 10 = 320 POI samples.  Padded to TRACE_LEN with decoy
    HW-of-uniform + N(0,sigma) samples (statistically identical form).

Reviewer-only artifacts: expected_s.txt, layout_truth.json.
Determinism: byte-identical trace.npy on repeated (SEED, SIGMA).
"""
import numpy as np
import hashlib
import json
import sys

SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 42
SIGMA = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0

N = 16
Q = 257
L = 4
OMEGA = 249
TRACE_LEN = 1024


def hw(v: int) -> int:
    return bin(int(v) & 0x1FF).count("1")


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
    s = cbd2(rng, N)
    s_mod = (s % Q).astype(np.int64)

    butterflies = butterfly_graph(N, L, Q, OMEGA)
    n_bfs = len(butterflies)

    state = [s_mod.copy()]
    for _ in range(L):
        state.append(state[-1].copy())

    n_pois = n_bfs * 10
    poi = np.zeros(n_pois, dtype=np.float64)
    layout = []

    for bf_idx, (l, a_pos, b_pos, w) in enumerate(butterflies):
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
            layout.append(dict(bf_idx=bf_idx, layer=l, role=role,
                               a_pos=a_pos, b_pos=b_pos, w=w,
                               sample_share0=base + 2 * role,
                               sample_share1=base + 2 * role + 1,
                               true_val=val, share0=s1, share1=s2))

    n_decoys = TRACE_LEN - n_pois
    decoy_vals = rng.integers(0, Q, size=n_decoys)
    decoy_hw = np.array([hw(int(v)) for v in decoy_vals], dtype=np.float64)
    decoys = decoy_hw + rng.normal(0.0, SIGMA, size=n_decoys)

    trace = np.concatenate([poi, decoys]).astype(np.float32)
    np.save("trace.npy", trace)

    with open("expected_s.txt", "w") as f:
        for v in s:
            f.write(f"{int(v)}\n")

    with open("layout_truth.json", "w") as f:
        json.dump(dict(
            variant="6leak_primas",
            n=N, q=Q, L=L, omega=OMEGA, sigma=SIGMA, seed=SEED,
            trace_len=int(trace.shape[0]), n_pois=int(n_pois),
            butterflies=[list(b) for b in butterflies],
            layout=layout,
        ), f)

    with open("gen_meta.txt", "w") as f:
        f.write(f"variant=6leak n={N} q={Q} L={L} omega={OMEGA} sigma={SIGMA} seed={SEED}\n")
        f.write(f"trace_len={int(trace.shape[0])} n_pois={int(n_pois)}\n")
        with open("trace.npy", "rb") as tf:
            f.write(f"sha256(trace.npy)={hashlib.sha256(tf.read()).hexdigest()}\n")

    print(f"seed={SEED} sigma={SIGMA} trace_len={trace.shape[0]} n_pois={n_pois}")


if __name__ == "__main__":
    main()
