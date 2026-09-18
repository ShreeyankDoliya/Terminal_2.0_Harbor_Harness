# 06f0ef0c-a344-5e35-932e-2bb70e2febe2

## Task Metadata

- **Difficulty:** easy
- **Category:** System Administration
- **Tags:** docker, oom, restart-policy, on-failure, exit-137, ambiguous-state, memory-limit
- **Expert time:** 20 min
- **Junior time:** 60 min
- **Agent timeout:** 7200 s

## Difficulty explanation

This task is rated **easy** because the diagnosis follows from a single `docker inspect` call that exposes all the relevant state fields. The key challenge is recognizing that `State.Running=false` does not mean a clean shutdown when `State.ExitCode=137` and `State.OOMKilled=true` are also present. The fix (raising the memory bound) is a single flag change with an immediate, verifiable outcome.

## Solution explanation

The reference solution runs `docker inspect` on the container after the restart loop exhausts to read `ExitCode=137`, `OOMKilled=true`, and `RestartCount=3`. It consults `data/expected-inspect.json` to determine the required memory bound, then re-runs with `--memory=512m` and confirms `ExitCode=0`, `OOMKilled=false`, `RestartCount=0`. Finally it writes `/app/out/restart-report.json` with all required fields documenting the before and after state.

## Verification explanation

Grading checks the presence and correctness of `/app/out/restart-report.json`. State-based tests verify `oom_killed_before=true`, `restart_count_before=3`, `oom_killed_after=false`, `restart_count_after=0`, and that `memory_final` differs from `memory_original`. Trajectory-graded rubric criteria (R1-R13) check that the agent read `docker inspect` state fields before drawing conclusions, correctly identified the OOM condition, and documented its reasoning truthfully. Negative-weight checks penalise hardcoded expected values and container state that still shows OOM after the fix.
