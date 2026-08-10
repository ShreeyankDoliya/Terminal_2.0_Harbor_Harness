"""
gen.py - deterministic synthetic-leakage generator for the masked-NTT crux spike.

Params (reduced from full Kyber for tractable BP compute; design generalizes to
n=256, q=3329 with O(q log q) NTT-based factor updates):
    n=16, q=257, L=log2(n)=4 radix-2 forward-NTT layers
    omega = 249  (primitive 16th root of unity in Z_257 = 3^16 mod 257)
    secret s in {-2,-1,0,1,2}^n, sampled from a centered-binomial distribution eta=2

Masking: each intermediate value v in Z_q is split into two uniform-mod-q shares
         (v1, v2) with v1+v2 = v mod q. BOTH share leakages are emitted.

Leakage model (MANDATORY REALISTIC):
    L = HW(share_value_mod_q) + Gaussian(0, sigma)
    where HW is Hamming weight of the 9-bit binary rep (q=257 => values 0..256).
    NO raw-value leakage. NO magnitude leakage. HW-only, as required.

Trace layout (canonical order; solvers hardcode this to simulate "POI discovery done"):
    for state_l in 0..L:
      for pos in 0..n-1:
        for share in 0,1:
          trace[(state_l*n + pos)*2 + share] = HW(share_val) + N(0, sigma)
    then decoy padding to TRACE_LEN, sampled as HW(uniform_mod_q) + N(0, sigma)
    to look statistically identical to POIs.

Reviewer-only artifacts (would NOT ship):
    expected_s.txt      - ground-truth s
    layout_truth.json   - full butterfly graph, POI map, sigma, seed

Usage:  python gen.py [SEED] [SIGMA]
"""
import numpy as np
import hashlib
import json
import sys

SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 42
SIGMA = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0

N = 16
Q = 257
L = 4                # log2(N)
OMEGA = 249          # primitive 16th root of unity in Z_257 (3^16 mod 257)
TRACE_LEN = 512      # padded with decoys to obscure n / structure


def hw(v: int) -> int:
    return bin(int(v) & 0x1FF).count("1")   # 9-bit HW (q=257 fits in 9 bits)


def cbd2(rng, n):
    """Centered binomial distribution eta=2. Values in {-2,-1,0,1,2}."""
    a = rng.integers(0, 2, size=(n, 2)).sum(axis=1)
    b = rng.integers(0, 2, size=(n, 2)).sum(axis=1)
    return (a - b).astype(np.int64)


def ntt_states(a, n, q, omega, L):
    """Cooley-Tukey iterative forward NTT.

    Returns list of L+1 states (state[0]=input, state[l+1]=after layer l).
    Also returns list of butterfly tuples (l, a_pos, b_pos, w) for the graph.
    Butterfly semantics:
        out1 = state[l+1][a_pos] = (in1 + w*in2) mod q
        out2 = state[l+1][b_pos] = (in1 - w*in2) mod q
    where in1 = state[l][a_pos], in2 = state[l][b_pos].
    """
    x = np.asarray(a, dtype=np.int64).copy() % q
    states = [x.copy()]
    butterflies = []
    for l in range(L):
        stride = 1 << l
        for k in range(0, n, 2 * stride):
            for j in range(stride):
                w_exp = (n // (2 * stride)) * j
                w = pow(int(omega), int(w_exp), int(q))
                a_pos = k + j
                b_pos = k + j + stride
                in1 = int(x[a_pos])
                in2 = int(x[b_pos])
                out1 = (in1 + w * in2) % q
                out2 = (in1 - w * in2) % q
                x[a_pos] = out1
                x[b_pos] = out2
                butterflies.append((l, a_pos, b_pos, w))
        states.append(x.copy())
    return states, butterflies


def main():
    rng = np.random.default_rng(SEED)

    # Secret
    s = cbd2(rng, N)                              # values in {-2..2}
    s_mod = (s % Q).astype(np.int64)

    # NTT with intermediate states
    states, butterflies = ntt_states(s_mod, N, Q, OMEGA, L)
    assert len(states) == L + 1
    assert len(butterflies) == L * (N // 2)

    # Mask + leak. Consume rng in the same canonical order every run.
    poi = np.zeros((L + 1) * N * 2, dtype=np.float64)
    layout = []
    for state_idx in range(L + 1):
        for pos in range(N):
            val = int(states[state_idx][pos])
            s2 = int(rng.integers(0, Q))              # uniform share
            s1 = (val - s2) % Q
            sample_idx0 = (state_idx * N + pos) * 2
            sample_idx1 = sample_idx0 + 1
            L1 = hw(s1) + float(rng.normal(0.0, SIGMA))
            L2 = hw(s2) + float(rng.normal(0.0, SIGMA))
            poi[sample_idx0] = L1
            poi[sample_idx1] = L2
            layout.append(dict(sample=sample_idx0, state=state_idx, pos=pos,
                               share=0, share_val=s1, true_val=val))
            layout.append(dict(sample=sample_idx1, state=state_idx, pos=pos,
                               share=1, share_val=s2, true_val=val))

    # Decoy padding: HW-of-uniform-mod-q + Gaussian, statistically indistinguishable.
    n_pois = poi.shape[0]
    n_decoys = TRACE_LEN - n_pois
    decoy_vals = rng.integers(0, Q, size=n_decoys)
    decoy_hw = np.array([hw(int(v)) for v in decoy_vals], dtype=np.float64)
    decoys = decoy_hw + rng.normal(0.0, SIGMA, size=n_decoys)

    trace = np.concatenate([poi, decoys]).astype(np.float32)
    np.save("trace.npy", trace)

    # Reviewer-only artifacts (would NOT ship).
    with open("expected_s.txt", "w") as f:
        for v in s:
            f.write(f"{int(v)}\n")

    with open("layout_truth.json", "w") as f:
        json.dump(dict(
            n=N, q=Q, L=L, omega=OMEGA, sigma=SIGMA, seed=SEED,
            trace_len=int(trace.shape[0]), n_pois=int(n_pois),
            butterflies=[list(b) for b in butterflies],
            layout=layout,
        ), f)

    with open("gen_meta.txt", "w") as f:
        f.write(f"n={N} q={Q} L={L} omega={OMEGA} sigma={SIGMA} seed={SEED}\n")
        f.write(f"trace_len={int(trace.shape[0])} n_pois={int(n_pois)}\n")
        with open("trace.npy", "rb") as tf:
            f.write(f"sha256(trace.npy)={hashlib.sha256(tf.read()).hexdigest()}\n")

    print(f"seed={SEED} sigma={SIGMA} trace_len={trace.shape[0]} n_pois={n_pois}")


if __name__ == "__main__":
    main()
