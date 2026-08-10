"""spike_scale.py - parameterized scaling sweep.

Args: config groups as JSON-ish CSV rows via CLI; simpler here to hard-code
       the sweep grid inside main() and dump one line per (config, seed) to
       stdout and to spike_scale.log.
"""
import subprocess
import numpy as np
import sys
import time
import re
import json


SEEDS = [11, 22, 33, 44, 55]


def gen(seed, sigma, n, q, L):
    r = subprocess.run(['python3', 'gen_scale.py', str(seed), str(sigma),
                        str(n), str(q), str(L)],
                       check=True, capture_output=True, text=True)
    omega = int(re.search(r'omega=(\d+)', r.stdout).group(1))
    with open('expected_s.txt') as f:
        exp = np.array([int(l.strip()) for l in f if l.strip()])
    return omega, exp


def run_solver(script, sigma, n, q, L, omega, *extra, timeout=600):
    t0 = time.time()
    r = subprocess.run(['python3', script, str(sigma), str(n), str(q),
                        str(L), str(omega), *[str(e) for e in extra]],
                       capture_output=True, text=True, timeout=timeout)
    dt = time.time() - t0
    pred = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    if len(pred) != n:
        return None, dt, r.stderr.strip()
    return np.array([int(x) for x in pred]), dt, r.stderr.strip()


def one(seed, sigma, n, q, L, oracle='jt'):
    omega, exp = gen(seed, sigma, n, q, L)

    p1, t1, _ = run_solver('solve_1st_scale.py', sigma, n, q, L, omega, timeout=60)
    pn, tn, _ = run_solver('solve_nobp_scale.py', sigma, n, q, L, omega, timeout=60)

    if oracle == 'jt':
        pb, tb, err = run_solver('solve_bp_jt_scale.py', sigma, n, q, L, omega, 2000)
    else:
        pb, tb, err = run_solver('solve_bp_loopy.py', sigma, n, q, L, omega, 60, 0.2)

    r = dict(seed=seed, sigma=sigma, n=n, q=q, L=L, oracle=oracle,
             c_1st=int((p1 == exp).sum()) if p1 is not None else -1,
             c_nobp=int((pn == exp).sum()) if pn is not None else -1,
             c_bp=int((pb == exp).sum()) if pb is not None else -1,
             emit_1st=len(p1) if p1 is not None else 0,
             emit_nobp=len(pn) if pn is not None else 0,
             emit_bp=len(pb) if pb is not None else 0,
             t_1st=t1, t_nobp=tn, t_bp=tb, err=err)
    return r


def print_row(r):
    print(f"n={r['n']:>3} q={r['q']:>4} L={r['L']} oracle={r['oracle']:<5} "
          f"sigma={r['sigma']:>5.3f} seed={r['seed']:>3} | "
          f"1st={r['c_1st']:>3}/{r['n']} nobp={r['c_nobp']:>3}/{r['n']} "
          f"bp={r['c_bp']:>3}/{r['n']} | emit N/N/N={r['emit_1st']}/{r['emit_nobp']}/{r['emit_bp']} | "
          f"t_bp={r['t_bp']:>6.1f}s",
          flush=True)


def main():
    configs = [
        # (n, q, L, [sigmas], oracle)
        (16, 257, 4, [0.05, 0.1], 'jt'),
        (32, 257, 5, [0.05, 0.1], 'jt'),
        (64, 257, 6, [0.05, 0.1], 'jt'),
    ]
    if len(sys.argv) > 1 and sys.argv[1] == '128':
        configs.append((128, 257, 7, [0.05, 0.1], 'jt'))

    all_rows = []
    for n, q, L, sigmas, oracle in configs:
        for sigma in sigmas:
            for seed in SEEDS:
                r = one(seed, sigma, n, q, L, oracle=oracle)
                all_rows.append(r)
                print_row(r)

    with open('spike_scale_rows.json', 'w') as f:
        json.dump(all_rows, f, indent=2)

    print()
    print("=== summary ===")
    print(f"{'n':>3} {'q':>4} {'L':>2} {'oracle':>6} {'sigma':>6} | "
          f"{'bp_exact':>8} {'bp_p95':>8} {'nobp_exact':>10} {'1st_mean':>9} {'nobp_mean':>10} {'bp_mean':>9}")
    for n, q, L, sigmas, oracle in configs:
        for sigma in sigmas:
            rows = [r for r in all_rows if r['n'] == n and r['q'] == q
                    and abs(r['sigma'] - sigma) < 1e-9 and r['oracle'] == oracle]
            if not rows:
                continue
            bp_exact = sum(1 for r in rows if r['c_bp'] == n)
            nobp_exact = sum(1 for r in rows if r['c_nobp'] == n)
            bp_p95 = np.percentile([r['t_bp'] for r in rows], 95)
            m1 = np.mean([r['c_1st'] for r in rows])
            mn = np.mean([r['c_nobp'] for r in rows])
            mb = np.mean([r['c_bp'] for r in rows])
            print(f"{n:>3} {q:>4} {L:>2} {oracle:>6} {sigma:>6.3f} | "
                  f"{bp_exact:>2}/{len(rows):>2}     {bp_p95:>6.1f}s   {nobp_exact:>2}/{len(rows):>2}      "
                  f"{m1:>7.1f}  {mn:>8.1f}  {mb:>7.1f}")


if __name__ == '__main__':
    main()
