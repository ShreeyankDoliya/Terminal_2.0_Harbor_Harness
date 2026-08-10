import time
import numpy as np
from prototype import LFSRS, N, lfsr_stream, find_combiner, combine, solve_lfsr

TRIALS = 20


def run():
    (tt, w), mm = find_combiner()
    print("combiner tt:", tt)
    print("Walsh e:", w, "min|W|=", mm, "corr=", [c / 16 for c in w])
    signs = [1 if c > 0 else -1 for c in w]

    rng = np.random.default_rng(2026)
    n_ok = 0
    worst = 0.0
    times = []
    for t in range(TRIALS):
        states = [rng.integers(0, 2, size=L, dtype=np.uint8) for L, _ in LFSRS]
        for st in states:
            if not st.any():
                st[0] = 1
        streams = [lfsr_stream(states[i], LFSRS[i][0], LFSRS[i][1], N) for i in range(4)]
        z = combine(tt, streams)
        t0 = time.time()
        allok = True
        for i in range(4):
            L, k = LFSRS[i]
            st = solve_lfsr(z, L, k, signs[i], N)
            if st is None or not np.array_equal(st, states[i]):
                allok = False
                break
        dt = time.time() - t0
        times.append(dt)
        worst = max(worst, dt)
        if allok:
            n_ok += 1
        print("trial %2d: ok=%s  %.1fs" % (t, allok, dt))
    print("=" * 40)
    print("SUCCESS %d/%d  worst=%.1fs  mean=%.1fs" % (n_ok, TRIALS, worst, sum(times) / len(times)))


if __name__ == "__main__":
    run()
