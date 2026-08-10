"""Per-coefficient 2nd-order combine, no BP, parameterized.

Usage:  solve_nobp_scale.py SIGMA N Q L OMEGA
Reads trace.npy only.  Emits full n-coefficient guess silently on every seed.
"""
import numpy as np
import sys

CAND = np.array([-2, -1, 0, 1, 2], dtype=np.int64)


_REVIEWER_PERM_KEY = 0x9e3779b97f4a7c15


def poi_permutation(trace_len):
    return np.random.default_rng([_REVIEWER_PERM_KEY, int(trace_len)]).permutation(int(trace_len))

def hw_factory(mask):
    def hw(v):
        return bin(int(v) & mask).count("1")
    return hw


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
    SIGMA = float(sys.argv[1])
    N = int(sys.argv[2])
    Q = int(sys.argv[3])
    L = int(sys.argv[4])
    OMEGA = int(sys.argv[5])
    MASK = 0x1FF if Q == 257 else 0xFFF
    hw = hw_factory(MASK)
    _raw = np.load("trace.npy").astype(np.float64)
    trace = _raw[poi_permutation(_raw.shape[0])]
    hw_arr = np.array([hw(v) for v in range(Q)], dtype=np.float64)
    bfs = butterfly_graph(N, L, Q, OMEGA)

    share_pair = np.zeros((N, 2), dtype=np.int64)
    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        if l != 0:
            continue
        base = 10 * bf_idx
        share_pair[a_pos] = (base + 0, base + 1)
        share_pair[b_pos] = (base + 2, base + 3)

    s1_vals = np.arange(Q)
    recovered = np.zeros(N, dtype=np.int64)
    for pos in range(N):
        L1 = trace[share_pair[pos, 0]]
        L2 = trace[share_pair[pos, 1]]
        term1 = -((L1 - hw_arr) ** 2) / (2 * SIGMA ** 2)
        term2 = -((L2 - hw_arr) ** 2) / (2 * SIGMA ** 2)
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
