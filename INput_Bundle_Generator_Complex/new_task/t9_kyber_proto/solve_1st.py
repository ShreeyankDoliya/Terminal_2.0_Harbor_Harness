"""
solve_1st.py - naive FIRST-ORDER baseline.

Uses only ONE input-layer share leakage per input coefficient and template-matches
its Hamming-weight against the candidate values {-2,-1,0,1,2} mod q.

Because the share is uniform-mod-q independent of the secret (arithmetic mask),
this should be information-theoretically flat: ~random-guess correct count.

Reads: trace.npy only.
Does NOT read expected_s.txt or layout_truth.json.
"""
import numpy as np
import sys

N = 16
Q = 257
CAND = np.array([-2, -1, 0, 1, 2], dtype=np.int64)


def hw(v: int) -> int:
    return bin(int(v) & 0x1FF).count("1")


def main():
    sigma = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    trace = np.load("trace.npy").astype(np.float64)
    # Input-layer sample layout: state 0 => sample (0*N + pos)*2 + share
    hw_cand = np.array([hw(int(v) % Q) for v in CAND], dtype=np.float64)

    recovered = np.zeros(N, dtype=np.int64)
    for pos in range(N):
        L1 = trace[2 * pos]                        # single share leakage
        # Template match: minimize (L1 - HW(candidate))^2
        scores = -((L1 - hw_cand) ** 2) / (2 * sigma ** 2)
        recovered[pos] = CAND[int(np.argmax(scores))]

    for v in recovered:
        print(int(v))


if __name__ == "__main__":
    main()
