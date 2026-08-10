"""
spike.py - harness over multiple seeds and sigmas.

For each (sigma, seed):
  * gen.py SEED SIGMA         -> trace.npy + expected_s.txt (+ layout_truth.json)
  * solve_1st.py SIGMA        -> guessed s (first-order baseline)
  * solve_nobp.py SIGMA       -> guessed s (2nd-order combine, no BP)
  * solve_bp.py SIGMA         -> guessed s (2nd-order combine + BP oracle)

Reports per-seed correct-coefficient counts and wall-clock timings.
"""
import subprocess
import numpy as np
import sys
import time
import hashlib
import os

N = 16
SEEDS = [11, 22, 33, 44, 55]

# Sigmas to sweep (edit externally via argv)
DEFAULT_SIGMAS = [0.5, 1.0, 1.5, 2.0, 2.5]


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return r.stdout.strip().splitlines(), r.stderr.strip()


def read_expected():
    with open("expected_s.txt") as f:
        return np.array([int(x.strip()) for x in f if x.strip()], dtype=np.int64)


def sha256_file(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def correct_count(pred, exp):
    return int(np.sum(np.array(pred, dtype=np.int64) == exp))


def one_run(seed, sigma):
    subprocess.run(["python3", "gen.py", str(seed), str(sigma)], check=True)
    exp = read_expected()

    t0 = time.time()
    p1, _ = run(["python3", "solve_1st.py", str(sigma)])
    t_1st = time.time() - t0

    t0 = time.time()
    pn, _ = run(["python3", "solve_nobp.py", str(sigma)])
    t_nobp = time.time() - t0

    t0 = time.time()
    pb, _ = run(["python3", "solve_bp.py", str(sigma)])
    t_bp = time.time() - t0

    return dict(
        seed=seed, sigma=sigma,
        correct_1st=correct_count([int(x) for x in p1], exp),
        correct_nobp=correct_count([int(x) for x in pn], exp),
        correct_bp=correct_count([int(x) for x in pb], exp),
        t_1st=t_1st, t_nobp=t_nobp, t_bp=t_bp,
    )


def determinism_check():
    """Regenerate twice at fixed seed+sigma; sha256 of trace.npy must match."""
    subprocess.run(["python3", "gen.py", "1234", "1.0"], check=True)
    h1 = sha256_file("trace.npy")
    subprocess.run(["python3", "gen.py", "1234", "1.0"], check=True)
    h2 = sha256_file("trace.npy")
    return h1, h2, h1 == h2


def main():
    sigmas = [float(x) for x in sys.argv[1:]] if len(sys.argv) > 1 else DEFAULT_SIGMAS

    print("=== determinism check ===")
    h1, h2, ok = determinism_check()
    print(f"sha256 run1 = {h1}")
    print(f"sha256 run2 = {h2}")
    print(f"determinism = {'PASS' if ok else 'FAIL'}")

    print("\n=== spike sweep ===")
    print(f"{'sigma':>6} {'seed':>5} | {'1st':>4} {'nobp':>5} {'bp':>4} | "
          f"{'t1st':>6} {'tnobp':>6} {'tbp':>7}")
    all_rows = []
    for sigma in sigmas:
        for seed in SEEDS:
            r = one_run(seed, sigma)
            all_rows.append(r)
            print(f"{r['sigma']:>6.2f} {r['seed']:>5} | "
                  f"{r['correct_1st']:>4}/{N} {r['correct_nobp']:>3}/{N} "
                  f"{r['correct_bp']:>3}/{N} | "
                  f"{r['t_1st']:>5.2f}s {r['t_nobp']:>5.2f}s {r['t_bp']:>6.2f}s")

    print("\n=== summary per sigma ===")
    print(f"{'sigma':>6} | {'1st_mean':>9} {'nobp_mean':>10} {'bp_mean':>9} | "
          f"{'bp_exact':>9} {'nobp_exact':>11} | {'bp_t_p95':>9}")
    for sigma in sigmas:
        rows = [r for r in all_rows if r['sigma'] == sigma]
        m1 = np.mean([r['correct_1st'] for r in rows])
        mn = np.mean([r['correct_nobp'] for r in rows])
        mb = np.mean([r['correct_bp'] for r in rows])
        bp_ex = sum(1 for r in rows if r['correct_bp'] == N)
        nobp_ex = sum(1 for r in rows if r['correct_nobp'] == N)
        bp_p95 = np.percentile([r['t_bp'] for r in rows], 95)
        print(f"{sigma:>6.2f} | {m1:>8.2f} {mn:>9.2f} {mb:>8.2f} | "
              f"{bp_ex:>2}/{len(rows):>2}     {nobp_ex:>2}/{len(rows):>2}       "
              f"{bp_p95:>6.2f}s")


if __name__ == "__main__":
    main()
