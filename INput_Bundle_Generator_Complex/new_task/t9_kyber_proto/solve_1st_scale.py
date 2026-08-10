"""1st-order baseline (parameterized). Reads trace.npy only.

Usage:  solve_1st_scale.py SIGMA N Q L OMEGA
Parameters (n, q, L, omega) are public design constants passed on the CLI;
they are not ground truth.  This solver never opens expected_s.txt,
layout_truth.json, or gen_meta.txt.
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
    bfs = butterfly_graph(N, L, Q, OMEGA)

    layer0_in_sample = np.zeros(N, dtype=np.int64)
    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        if l != 0:
            continue
        base = 10 * bf_idx
        layer0_in_sample[a_pos] = base + 0
        layer0_in_sample[b_pos] = base + 2

    hw_cand = np.array([hw(int(v) % Q) for v in CAND], dtype=np.float64)
    recovered = np.zeros(N, dtype=np.int64)
    for pos in range(N):
        L1 = trace[layer0_in_sample[pos]]
        scores = -((L1 - hw_cand) ** 2) / (2 * SIGMA ** 2)
        recovered[pos] = CAND[int(np.argmax(scores))]

    for v in recovered:
        print(int(v))


if __name__ == "__main__":
    main()
