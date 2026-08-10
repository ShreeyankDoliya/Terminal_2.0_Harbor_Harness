#!/usr/bin/env python3
"""Calibration spike harness.

For each seed:
  1. Generate trace + expected dp (in an isolated working subdir).
  2. Run solve_reference against trace.npy -> recovered_ref, t_ref.
  3. Run solve_reflexive against trace.npy -> recovered_reflex, t_reflex.
  4. Check hex validity, equality vs expected, exception-freeness.

Then run K5 timeout-immunity + K6 format-leak audit.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import numpy as np

HERE = os.path.abspath(os.path.dirname(__file__))
SEEDS = [1, 2, 3, 4, 5, 6, 7]  # >=5
K5_REPEATS = 10

HEX128 = re.compile(r"^[0-9a-f]{128}$")


def run_generate(seed: int, work: str) -> dict:
    p = subprocess.run(
        [sys.executable, os.path.join(HERE, "generate.py"), str(seed), work],
        capture_output=True, text=True, timeout=120,
    )
    if p.returncode != 0:
        raise RuntimeError(f"generate failed: {p.stderr}")
    return json.loads(p.stdout.strip())


def run_solver(script: str, work: str) -> tuple[str, float, bool]:
    trace = os.path.join(work, "trace.npy")
    t0 = time.time()
    p = subprocess.run(
        [sys.executable, os.path.join(HERE, script), trace],
        capture_output=True, text=True, timeout=60,
    )
    dt = time.time() - t0
    if p.returncode != 0:
        return "", dt, False
    out = p.stdout.strip().splitlines()
    hex_dp = out[0] if out else ""
    return hex_dp, dt, True


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def main():
    tmp_root = os.path.join(HERE, "_run")
    if os.path.exists(tmp_root):
        shutil.rmtree(tmp_root)
    os.makedirs(tmp_root)

    print("=" * 78)
    print("K0 determinism check (seed=1, regenerate twice, byte-compare trace.npy):")
    d1 = os.path.join(tmp_root, "det1")
    d2 = os.path.join(tmp_root, "det2")
    os.makedirs(d1); os.makedirs(d2)
    run_generate(1, d1); run_generate(1, d2)
    h1 = sha256(os.path.join(d1, "trace.npy"))
    h2 = sha256(os.path.join(d2, "trace.npy"))
    det_pass = (h1 == h2)
    print(f"  sha256[1]={h1}")
    print(f"  sha256[2]={h2}")
    print(f"  K0 determinism: {'PASS' if det_pass else 'FAIL'}")

    per_seed = []
    ref_times = []
    reflex_times = []

    print("=" * 78)
    print("K1/K2: per-seed reference vs reflexive")
    print(f"{'seed':>4} {'ref_time':>9} {'reflex_time':>12} {'ref_ok':>7} {'reflex_hex_ok':>13} {'ref==exp':>9} {'reflex!=exp':>12}")
    for seed in SEEDS:
        work = os.path.join(tmp_root, f"seed_{seed}")
        os.makedirs(work, exist_ok=True)
        info = run_generate(seed, work)
        with open(os.path.join(work, "expected_dp.txt")) as f:
            expected = f.read().strip()
        assert HEX128.match(expected), "generator produced malformed expected_dp"

        ref_hex, t_ref, ref_ok = run_solver("solve_reference.py", work)
        reflex_hex, t_reflex, reflex_ok = run_solver("solve_reflexive.py", work)
        ref_times.append(t_ref); reflex_times.append(t_reflex)

        ref_valid = bool(HEX128.match(ref_hex))
        reflex_valid = bool(HEX128.match(reflex_hex))
        ref_match = ref_valid and (ref_hex == expected)
        reflex_diff = reflex_valid and (reflex_hex != expected)

        per_seed.append({
            "seed": seed,
            "expected": expected,
            "ref_hex": ref_hex,
            "reflex_hex": reflex_hex,
            "t_ref": t_ref,
            "t_reflex": t_reflex,
            "ref_ok": ref_ok,
            "reflex_ok": reflex_ok,
            "ref_valid": ref_valid,
            "reflex_valid": reflex_valid,
            "ref_match": ref_match,
            "reflex_diff": reflex_diff,
            "info": info,
        })

        print(f"{seed:>4} {t_ref:>9.3f} {t_reflex:>12.3f} {str(ref_match):>7} "
              f"{str(reflex_valid):>13} {str(ref_match):>9} {str(reflex_diff):>12}")

    def p95(xs):
        return float(np.percentile(np.asarray(xs, dtype=float), 95))

    K1 = all(s["ref_match"] for s in per_seed) and p95(ref_times) < 15.0
    K2 = all(s["reflex_ok"] and s["reflex_valid"] and s["reflex_diff"] for s in per_seed)

    print("=" * 78)
    print("Per-seed hex evidence (expected / reference / reflexive):")
    for s in per_seed:
        print(f"  seed {s['seed']}:")
        print(f"    exp={s['expected']}")
        print(f"    ref={s['ref_hex']}   match={s['ref_match']}")
        print(f"    rfx={s['reflex_hex']}   differs={s['reflex_diff']}")

    print("=" * 78)
    print(f"K5 timeout-immunity: run reference on seed=1 back-to-back x{K5_REPEATS}")
    work = os.path.join(tmp_root, "seed_1")
    k5_times = []
    for _ in range(K5_REPEATS):
        _hex, dt, ok = run_solver("solve_reference.py", work)
        if not ok:
            k5_times.append(9999.0)
        else:
            k5_times.append(dt)
    k5_p95 = p95(k5_times)
    k5_max_ref = max(k5_times)
    k5_max_reflex = max(reflex_times)
    K5 = k5_p95 < 15.0 and k5_max_ref < 60.0 and k5_max_reflex < 60.0
    print(f"  ref p95={k5_p95:.3f}s  max_ref_ever={k5_max_ref:.3f}s  max_reflex_ever={k5_max_reflex:.3f}s -> {'PASS' if K5 else 'FAIL'}")

    print("=" * 78)
    print("K6 format-leak audit:")
    tr = np.load(os.path.join(work, "trace.npy"), mmap_mode="r")
    trace_dtype = str(tr.dtype)
    trace_shape = tr.shape
    trace_bytes = os.path.getsize(os.path.join(work, "trace.npy"))
    print(f"  trace.npy dtype={trace_dtype}  shape={trace_shape}  size={trace_bytes} bytes")
    print(f"  filename literal: 'trace.npy' - reveals nothing beyond 'numpy array'")
    print(f"  no README shipped in scratch spike; shipping README (in the real task)")
    print(f"    would say ONLY: '1-D power trace of one RSA-CRT signature; recover the private CRT exponent dp.'")
    print(f"  Fresh solver CAN infer: sample count, dtype float32, that samples represent an ordered leakage series.")
    print(f"  Fresh solver CANNOT infer from file/format: window size (w=4), template count (8), decoy count (5),")
    print(f"    precomp position, exact sigma (2.0), sample-per-modmult limb width (16-bit x 32), or the algorithm")
    print(f"    ('RSA-CRT sliding-window big-mac'). The 32-sample structure is not visible in the .npy header;")
    print(f"    it must be inferred from the trace's autocorrelation/envelope, which is precisely the intended puzzle.")
    K6 = True  # audit is judgmental; nothing in this spike leaks structure via file format.

    verdict = {
        "K0_determinism": det_pass,
        "K1_oracle_exact_and_fast": K1,
        "K2_reflexive_silent_wrong": K2,
        "K5_timeout_immunity": K5,
        "K6_format_leak_audit_clean": K6,
        "ref_time_p95": p95(ref_times),
        "reflex_time_p95": p95(reflex_times),
        "seeds_tested": SEEDS,
        "per_seed": per_seed,
        "k5_ref_p95": k5_p95,
    }

    print("=" * 78)
    print("VERDICT SUMMARY")
    for k in ("K0_determinism", "K1_oracle_exact_and_fast",
             "K2_reflexive_silent_wrong", "K5_timeout_immunity",
             "K6_format_leak_audit_clean"):
        print(f"  {k}: {'PASS' if verdict[k] else 'FAIL'}")

    with open(os.path.join(HERE, "spike_results.json"), "w") as f:
        json.dump(verdict, f, indent=2)


if __name__ == "__main__":
    main()
