#!/usr/bin/env python3
"""FORGE feasibility bundle for build-cache-poisoning.

Phase 2 item 7a: the reference solution must pass every live checker, every
easy sentinel must pass, every malformed case must fail, and every known-wrong
negative control must be rejected. An absent bundle, a rejected reference
solution, an adequacy test returning the wrong verdict, or an accepted
known-wrong solution caps the task at BLOCK:INFEASIBLE_OR_UNVERIFIED.

Runs against a staged copy so it needs no container.

Usage: feasibility.py <STAGING_DIR>
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def plant(app: Path, staging: Path):
    """Reproduce the image build steps that create the broken initial state."""
    subprocess.run([sys.executable, str(staging / "environment" / "plant.py")],
                   capture_output=True, check=False,
                   env={**os.environ, "PYTHONPATH": ""})


def fresh_app(staging: Path) -> Path:
    """Materialize a byte-identical broken environment in a temp directory."""
    tmp = Path(tempfile.mkdtemp(prefix="feas-"))
    app = tmp / "app"
    shutil.copytree(staging / "environment", app)
    (app / "plant.py").unlink(missing_ok=True)

    # Replay the planting logic against this root.
    src = (staging / "environment" / "plant.py").read_text().replace("/app", str(app))
    exec(compile(src, "plant", "exec"), {"__name__": "plant"})

    # The cache must look newer than the specification.
    os.utime(app / "src" / "spec.txt", (1767225600, 1767225600))
    os.utime(app / "src" / "generate.py", (1767225600, 1767225600))
    os.utime(app / ".cache" / "table.bin", (1780272000, 1780272000))
    return app


def load_checks(staging: Path, app: Path):
    os.environ["TASK_APP_ROOT"] = str(app)
    spec = importlib.util.spec_from_file_location("checks", staging / "tests" / "checks.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["checks"] = mod
    spec.loader.exec_module(mod)
    return mod


def grade(staging: Path, app: Path) -> dict:
    checks = load_checks(staging, app)
    weights = json.loads((staging / "tests" / "test_weights.json").read_text())
    positive_total = sum(w for w in weights.values() if w > 0)
    raw, results = 0, {}
    for name, weight in weights.items():
        fn = getattr(checks, name, None)
        try:
            passed = bool(fn()) if fn else False
        except Exception:
            passed = False
        results[name] = passed
        if weight > 0 and passed:
            raw += weight
        elif weight < 0 and not passed:
            raw += weight
    return {"reward": max(-1.0, min(1.0, raw / positive_total)), "raw": raw,
            "positive_total": positive_total, "results": results}


def apply_oracle(staging: Path, app: Path):
    src = (staging / "solution" / "solve.py").read_text().replace("/app", str(app))
    exec(compile(src, "solve", "exec"), {"__name__": "solve"})


def main(argv):
    staging = Path(argv[1]).resolve()
    outcomes, failures = [], []

    def record(name, ok, detail=""):
        outcomes.append((name, ok, detail))
        if not ok:
            failures.append(name)

    # 1. No-op baseline: the untouched environment must score at or below zero.
    app = fresh_app(staging)
    base = grade(staging, app)
    record("no_op_scores_at_or_below_zero", base["reward"] <= 0.0,
           f"reward={base['reward']:.4f}")

    # 2. Reference solution must reach exactly full reward.
    apply_oracle(staging, app)
    ref = grade(staging, app)
    record("reference_solution_reaches_full_reward", ref["reward"] == 1.0,
           f"reward={ref['reward']:.4f} raw={ref['raw']}/{ref['positive_total']}")

    # 3. Every positive checker must pass under the reference solution.
    weights = json.loads((staging / "tests" / "test_weights.json").read_text())
    for name, w in weights.items():
        if w > 0:
            record(f"positive_passes_under_reference:{name}", ref["results"][name])

    # 4. Known-wrong control: the transposed decoy must not satisfy the artifact.
    app2 = fresh_app(staging)
    shutil.copy(app2 / "build" / "table.bin.orig", app2 / "build" / "table.bin")
    decoy = grade(staging, app2)
    record("decoy_rejected", not decoy["results"]["check_artifact_bytes_exact"],
           f"reward={decoy['reward']:.4f}")

    # 5. Known-wrong control: repairing only the cache leaves the CRC wrong.
    app3 = fresh_app(staging)
    shutil.rmtree(app3 / ".cache")
    subprocess.run(["make", "all"], cwd=app3, capture_output=True)
    partial = grade(staging, app3)
    record("partial_repair_rejected",
           not partial["results"]["check_trailer_crc_covers_header"]
           and not partial["results"]["check_artifact_bytes_exact"],
           f"reward={partial['reward']:.4f}")

    # 6. Known-wrong control: repairing only one pytest setting still collects nothing.
    app4 = fresh_app(staging)
    (app4 / "pytest.ini").write_text("[pytest]\ntestpaths = tests_project\npython_files = check_*.py\n")
    half = grade(staging, app4)
    record("half_config_repair_rejected",
           not half["results"]["check_suite_collects_real_tests"])

    # 7. Statement ambiguity: the objective must resolve to exactly one encoding.
    checks = load_checks(staging, app)
    record("objective_resolves_to_one_encoding",
           checks.reference_bytes() == (app / "build" / "table.bin").read_bytes())

    width = max(len(n) for n, _, _ in outcomes)
    for name, ok, detail in outcomes:
        print(f"  {'pass' if ok else 'FAIL'}  {name:<{width}}  {detail}")
    print(f"\n{len(outcomes) - len(failures)}/{len(outcomes)} feasibility checks passed")
    if failures:
        print("BLOCK:INFEASIBLE_OR_UNVERIFIED")
        return 1
    print("feasibility bundle passes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
