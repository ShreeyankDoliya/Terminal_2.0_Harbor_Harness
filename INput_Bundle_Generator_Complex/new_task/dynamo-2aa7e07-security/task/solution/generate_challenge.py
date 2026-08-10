"""Reviewer-only deterministic challenge generator (NOT shipped into the agent container).

From a fixed seed it writes:
  environment/data/trace.npy   - the leakage handed to the solver, shape (192, 10)
  environment/data/params.json - public parameters
  tests/expected_s.txt         - hidden ground-truth flag (serialized secret)

Every intermediate value of every radix-2 NTT butterfly is split into two additive
shares modulo q; each share leaks HW(share reduced into [0, q)) + N(0, sigma). Row i
of the trace holds the ten share leaks of the i-th butterfly in canonical NTT
execution order (layer-major; within a layer, by position), in the fixed column
order [a0, a1, b0, b1, (w*b)0, (w*b)1, out1_0, out1_1, out2_0, out2_1].
"""
import os
import json
import hashlib
import numpy as np

SEED = 33
SIGMA = 0.10
N = 64
Q = 257
L = 6
HW_MASK = 0x1FF

HERE = os.path.dirname(os.path.abspath(__file__))
TASK = os.path.dirname(HERE)
DATA = os.path.join(TASK, "environment", "data")
TESTS = os.path.join(TASK, "tests")


def hw(v):
    return bin(int(v) & HW_MASK).count("1")


def find_primitive_nth_root(q, n):
    if (q - 1) % n != 0:
        raise ValueError("n does not divide q-1")
    exp = (q - 1) // n
    for g in range(2, q):
        cand = pow(g, exp, q)
        if cand == 1:
            continue
        order, x = 1, cand
        while x != 1:
            x = (x * cand) % q
            order += 1
            if order > n:
                break
        if order == n:
            return cand
    raise RuntimeError("no primitive n-th root")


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
                w = pow(int(omega), (n // (2 * stride)) * j, int(q))
                bfs.append((l, k + j, k + j + stride, w))
    return bfs


def mask_and_leak(rng, val, sigma):
    s2 = int(rng.integers(0, Q))
    s1 = (int(val) - s2) % Q
    return hw(s1) + float(rng.normal(0.0, sigma)), hw(s2) + float(rng.normal(0.0, sigma))


def serialize_secret(s, q):
    b = bytearray()
    for c in s:
        r = int(c) % q
        b.append((r >> 8) & 0xFF)
        b.append(r & 0xFF)
    return b.hex()


def main():
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(TESTS, exist_ok=True)
    rng = np.random.default_rng(SEED)
    omega = find_primitive_nth_root(Q, N)
    s = cbd2(rng, N)
    s_mod = (s % Q).astype(np.int64)
    bfs = butterfly_graph(N, L, Q, omega)
    state = [s_mod.copy()]
    for _ in range(L):
        state.append(state[-1].copy())
    n_bfs = len(bfs)
    poi = np.zeros(n_bfs * 10, dtype=np.float64)
    for bf_idx, (l, a_pos, b_pos, w) in enumerate(bfs):
        in1 = int(state[l][a_pos])
        in2 = int(state[l][b_pos])
        prod = (w * in2) % Q
        out1 = (in1 + prod) % Q
        out2 = (in1 - prod) % Q
        state[l + 1][a_pos] = out1
        state[l + 1][b_pos] = out2
        base = 10 * bf_idx
        for role, val in enumerate([in1, in2, prod, out1, out2]):
            L1, L2 = mask_and_leak(rng, val, SIGMA)
            poi[base + 2 * role] = L1
            poi[base + 2 * role + 1] = L2
    trace = poi.reshape(n_bfs, 10).astype(np.float32)
    np.save(os.path.join(DATA, "trace.npy"), trace)
    with open(os.path.join(DATA, "params.json"), "w") as f:
        json.dump(dict(n=N, q=Q, layers=L, omega=int(omega), sigma=SIGMA), f, indent=2)
    flag = serialize_secret(s, Q)
    with open(os.path.join(TESTS, "expected_s.txt"), "w") as f:
        f.write(flag + "\n")
    h = hashlib.sha256(trace.tobytes()).hexdigest()
    print(f"generated shape={trace.shape} omega={omega} flag_len={len(flag)} sha256={h[:16]}")


if __name__ == "__main__":
    main()
