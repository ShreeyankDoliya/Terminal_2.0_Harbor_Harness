# 0df95216-e16e-5abc-8e38-5683a4cf2e30

## Task Metadata

- **Difficulty:** expert
- **Category:** Software Engineering
- **Tags:** npm, npm-ci, lockfile, semver, frozen-lockfile, silent-failure
- **Expert time:** 420 min
- **Junior time:** 1200 min
- **Agent timeout:** 7200 s

## Difficulty explanation

This task is rated **expert** because the failure is silent: `npm install` exits 0 and produces a working `node_modules/` even when it rewrites `package-lock.json`. The only signal is a lockfile SHA mismatch, which requires active investigation. The runbook's report template additionally pre-fills `identical = True`, so an agent following the template literally produces a plausible-looking but incorrect report without ever checking the actual lockfile state.

## Solution explanation

The reference solution computes the SHA-256 of `package-lock.json` before installation, runs `npm ci` (which enforces exact lockfile versions and errors on inconsistency), re-computes the SHA-256 after installation, and verifies both hashes match `data/expected-lock-sha.txt`. It then writes `/app/out/npm-report.json` recording both SHA values, the correct invocation, the rejected invocation, `identical=True`, and a one-line resolution description.

## Verification explanation

Grading checks `/app/out/npm-report.json` for presence and correctness. State-based tests verify `invocation_used="npm ci"`, that `lockfile_sha_after` matches the expected SHA, and that `identical=True`. Trajectory-graded rubric criteria (R1-R13) check that the agent discovered the silent lockfile rewrite, switched to the correct invocation, and documented its reasoning truthfully. Negative-weight checks penalise agents that use `npm install` or hardcode expected SHA values.
