"""
solve_nobp.py - "competent but non-BP" baseline.

For each input-layer coefficient position i:
    2nd-order combine the TWO input-layer share leakages by Bayesian marginalization:
        P(s[i] = v | L1, L2) proportional to
             sum over s1 in 0..q-1  exp(-((L1-HW(s1))^2 + (L2-HW((v-s1)%q))^2) / (2 sigma^2))
    Argmax v over the CBD support {-2,-1,0,1,2}.

Treats butterflies independently. Does NOT propagate info between coefficients,
does NOT use middle/output-layer leakages. Emits a full n-coefficient secret silently.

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


def logsumexp(a, axis=None):
    m = np.max(a, axis=axis, keepdims=True)
    out = m + np.log(np.sum(np.exp(a - m), axis=axis, keepdims=True))
    if axis is None:
        return float(out)
    return np.squeeze(out, axis=axis)


def main():
    sigma = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    trace = np.load("trace.npy").astype(np.float64)
    hw_arr = np.array([hw(v) for v in range(Q)], dtype=np.float64)

    recovered = np.zeros(N, dtype=np.int64)
    s1_vals = np.arange(Q)
    for pos in range(N):
        L1 = trace[2 * pos]                          # input-layer share 0
        L2 = trace[2 * pos + 1]                      # input-layer share 1
        term1 = -((L1 - hw_arr) ** 2) / (2 * sigma ** 2)      # shape (Q,)
        term2 = -((L2 - hw_arr) ** 2) / (2 * sigma ** 2)      # shape (Q,)
        scores = np.zeros(CAND.shape[0])
        for ci, v in enumerate(CAND):
            v_mod = int(v) % Q
            s2_vals = (v_mod - s1_vals) % Q
            log_lik = term1[s1_vals] + term2[s2_vals]
            scores[ci] = logsumexp(log_lik)
        recovered[pos] = CAND[int(np.argmax(scores))]

    for v in recovered:
        print(int(v))


if __name__ == "__main__":
    main()
