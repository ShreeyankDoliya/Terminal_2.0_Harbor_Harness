"""
solve_1st_6leak.py - naive first-order baseline for the 6-leak trace layout.

For each s[i], take the layer-0 butterfly whose in1 or in2 leaks that
coefficient, use ONE of its two share leakages, template-match HW against
candidates in {-2..2}, argmax.  Expected: near random (masking hides 1st-order).

Reads trace.npy only.  Does NOT read expected_s.txt / layout_truth.json.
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
    bfs = butterfly_graph(N, L, Q, OMEGA)

    role_share_offset = {'in1': 0, 'in2': 2}
    hw_cand = np.array([hw(int(v) % Q) for v in CAND], dtype=np.float64)

    layer0_in_sample = np.zeros(N, dtype=np.int64)
    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        if l != 0:
            continue
        base = 10 * bf_idx
        layer0_in_sample[a_pos] = base + role_share_offset['in1']
        layer0_in_sample[b_pos] = base + role_share_offset['in2']

    recovered = np.zeros(N, dtype=np.int64)
    for pos in range(N):
        L1 = trace[layer0_in_sample[pos]]
        scores = -((L1 - hw_cand) ** 2) / (2 * sigma ** 2)
        recovered[pos] = CAND[int(np.argmax(scores))]

    for v in recovered:
        print(int(v))


if __name__ == "__main__":
    main()
