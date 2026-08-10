import os
import sys
import time

import numpy as np

DATA = "/Users/macbookpro/Downloads/log-report/new_task/dynamo-1f65131-security/task/environment/data"
SOL = "/Users/macbookpro/Downloads/log-report/new_task/dynamo-1f65131-security/task/solution"

sys.path.insert(0, os.path.join(DATA, "kestrel_spec"))
sys.argv = ["solve", DATA]
sys.path.insert(0, SOL)
import solve  # uses shipped solver + kestrel_ref

K = solve.K
TRIALS = 500


def run():
    signs = [1 if c > 0 else -1 for c in solve.walsh_e(K.COMBINER)]
    rng = np.random.default_rng(777)
    n_ok = 0
    worst = 0.0
    for t in range(TRIALS):
        states = []
        for L, _ in K.LFSRS:
            st = rng.integers(0, 2, size=L, dtype=np.uint8)
            if not st.any():
                st[0] = 1
            states.append(st)
        z = K.keystream(states, K.STREAM_BITS)
        t0 = time.time()
        ok = True
        for j in range(4):
            L, k = K.LFSRS[j]
            rec = solve.solve_lfsr(z, L, k, signs[j], K.STREAM_BITS)
            if rec is None or not np.array_equal(rec, states[j]):
                ok = False
                break
        dt = time.time() - t0
        worst = max(worst, dt)
        if ok:
            n_ok += 1
        else:
            print("FAIL at trial", t, "in %.1fs" % dt)
        if (t + 1) % 50 == 0:
            print("... %d/%d ok=%d worst=%.1fs" % (t + 1, TRIALS, n_ok, worst))
    print("=" * 40)
    print("STRESS %d/%d recovered  worst=%.1fs" % (n_ok, TRIALS, worst))


if __name__ == "__main__":
    run()
