"""
solve_nobp_6leak.py - competent-but-non-BP baseline for the 6-leak layout.

For each input coefficient s[i], take the layer-0 butterfly that reads it as
in1 or in2 and 2nd-order Bayesian combine its two share leakages by
marginalizing over the possible share pair (s1, s2) with s1+s2 = v mod q.
Argmax over CBD support {-2,-1,0,1,2}.

Treats butterflies independently.  Does NOT propagate through the NTT graph.
Does NOT use any leaks past layer 0 (an attacker who ignores the graph has
no way to attribute the layer-1+ leaks to specific input coefficients).
Emits a FULL 16-coefficient guess on every seed with no bail.

Reads trace.npy only.
"""
import numpy as np
import sys

N = 16
Q = 257
L = 4
OMEGA = 249
CAND = np.array([-2, -1, 0, 1, 2], dtype=np.int64)


def hw(v):
    return bin(int(v) & 0x1FF).count("1")


def logsumexp(a, axis=None):
    m = np.max(a, axis=axis, keepdims=True)
    out = m + np.log(np.sum(np.exp(a - m), axis=axis, keepdims=True))
    if axis is None:
        return float(out.reshape(()))
    return np.squeeze(out, axis=axis)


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


def main():
    sigma = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    trace = np.load("trace.npy").astype(np.float64)
    hw_arr = np.array([hw(v) for v in range(Q)], dtype=np.float64)
    bfs = butterfly_graph(N, L, Q, OMEGA)

    # Locate each input coefficient's layer-0 share pair
    share_pair = np.zeros((N, 2), dtype=np.int64)
    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        if l != 0:
            continue
        base = 10 * bf_idx
        share_pair[a_pos] = (base + 0, base + 1)     # in1 shares
        share_pair[b_pos] = (base + 2, base + 3)     # in2 shares

    s1_vals = np.arange(Q)
    recovered = np.zeros(N, dtype=np.int64)
    for pos in range(N):
        L1 = trace[share_pair[pos, 0]]
        L2 = trace[share_pair[pos, 1]]
        term1 = -((L1 - hw_arr) ** 2) / (2 * sigma ** 2)
        term2 = -((L2 - hw_arr) ** 2) / (2 * sigma ** 2)
        scores = np.zeros(CAND.shape[0])
        for ci, v in enumerate(CAND):
            v_mod = int(v) % Q
            s2_vals = (v_mod - s1_vals) % Q
            scores[ci] = logsumexp(term1[s1_vals] + term2[s2_vals])
        recovered[pos] = CAND[int(np.argmax(scores))]

    for v in recovered:
        print(int(v))


if __name__ == "__main__":
    main()
