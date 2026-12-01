#!/usr/bin/env python3
"""Client Item 6 - grader, rubric, or environment mis-scores or writes no valid reward.

Covers CL-15 (runtime writes a valid reward on the target configuration) and
Step 10 (runtime evidence). Combines the runtime-surface checks (test.sh,
tests/Dockerfile, separate-mode input reads, subprocess timeouts) from
verifier_runtime with the scoring-surface checks (@criterion descriptions,
check returns, unguarded reads, reward.toml, judge.toml, grader normalisation)
from verifier_scoring.

Run: python3 item6_qc.py <bundle-path>
Exit: 0 pass (warnings allowed), 1 fail, 2 usage.
"""
from __future__ import annotations

from qc_report import run_checker
from verifier_runtime import CHECKS as RUNTIME_CHECKS
from verifier_scoring import CHECKS as SCORING_CHECKS
from verifier_tomls import CHECKS as TOMLS_CHECKS

CHECKS = RUNTIME_CHECKS + SCORING_CHECKS + TOMLS_CHECKS


if __name__ == "__main__":
    raise SystemExit(run_checker("item6_qc", CHECKS))
