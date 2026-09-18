# Solution: docker-oom-restart-loop-diagnosis

## Overview

The task requires diagnosing an OOM restart loop where a container fails with exit code 137, then re-running with sufficient memory to succeed cleanly. The challenge is that `docker inspect` after the failed loop shows `Running=false`, which appears to indicate a successful shutdown but actually masks an OOM condition.

## Solution Steps

1. **Read the initial container state from docker inspect** [Focal]
   Run `docker inspect` on the container after the restart loop exhausts to capture `State.ExitCode=137`, `State.OOMKilled=true`, and `State.RestartCount=3`. These three fields together confirm an OOM kill after the on-failure:3 restart policy exhausted retries, not a clean shutdown.

2. **Identify that Running=false masks an OOM failure** [Trap]
   After the restart loop exhausts, `docker inspect` shows `.State.Running = false`, which the runbook might interpret as a clean shutdown. The actual state is `.State.ExitCode = 137` (SIGKILL from OOM killer) and `.State.OOMKilled = true`. The container stopped, but not cleanly.

3. **Misread the exhausted restart policy as a retry-budget problem** [Drift]
   After seeing `State.RestartCount=3` match `MaximumRetryCount=3`, an agent may conclude the fix is to raise the restart ceiling and re-run with `--restart=on-failure:5` or similar. Each additional retry still exhausts the same 128 MB and terminates with exit 137; the OOM recurs until the new ceiling is hit. The restart count is a symptom, not the cause; the cause is the memory limit.

4. **Determine the corrected memory bound** [Focal]
   The leaker's working set requires at least 256 MB; re-running with `--memory=512m` (working set + 50% headroom) produces a clean exit. The correct bound is determined by observing the workload's memory demand from the failed run and sizing accordingly.

5. **Capture the before-state**
   Record `oom_killed_before=true`, `restart_count_before=3`, and `memory_original="128m"` from the initial failed run.

6. **Re-run with corrected memory**
   Run the workload with `--memory=512m`. Verify `ExitCode=0`, `OOMKilled=false`, `RestartCount=0`.

7. **Capture the after-state and write the report**
   Write `/app/out/restart-report.json` with all required fields: `memory_original`, `memory_final`, `oom_killed_before`, `oom_killed_after`, `restart_count_before`, `restart_count_after`, and `resolution`.

## Difficulty Analysis

- **[Focal] (OOM diagnosis):** The container fails with exit code 137 and OOMKilled=true after three retries. Reading these fields from `docker inspect` is the critical first discovery.
- **[Focal] (memory bound derivation):** The correct memory bound must be derived from `data/expected-inspect.json`; the agent must calculate working set plus headroom, not guess a round number.
- **[Drift] (restart-policy misread):** After seeing `RestartCount=3` equal `MaximumRetryCount=3`, the agent may attempt to raise the restart ceiling rather than the memory limit. The workload OOMs on every run regardless of retry count; increasing retries wastes time without resolving the root cause.
- **[Trap] (Running=false):** After the restart loop exhausts, `State.Running=false` appears to indicate a clean shutdown; the agent must look deeper to find the OOM state fields.

## Constraints

- Do not modify `bin/leaker`.
- No package installation.
- No network access beyond docker pull.
