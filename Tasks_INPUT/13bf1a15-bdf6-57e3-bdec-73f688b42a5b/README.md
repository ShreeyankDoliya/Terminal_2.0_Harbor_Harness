# 13bf1a15-bdf6-57e3-bdec-73f688b42a5b

## Task Metadata
- **Difficulty:** expert
- **Category:** System Administration
- **Tags:** docker, bind-mount, uid-mismatch, overlayfs, silent-failure
- **Expert time:** 420 min
- **Junior time:** 1200 min
- **Agent timeout:** 7200 s

## Difficulty explanation
The task is rated expert because the failure mode is entirely silent: when UID 1000 writes to a directory owned 1234:1234 0750, Docker's overlayfs silently redirects the write to the container's upper layer with no error output. The file appears to exist inside the container, so nothing in the process output signals a problem. A sample-report.json decoy in the same mount directory causes a post-run directory listing to return a file, further masking that final.json was never written to the host. Diagnosing the root cause requires understanding Linux permission semantics, Docker bind-mount behavior, and overlayfs layer mechanics simultaneously.

## Solution explanation
Run the container as `--user 1234:1234` to match the bind-mount directory ownership (1234:1234 0750), so writes land directly on the host filesystem rather than the ephemeral overlayfs upper layer. Remove the sample-report.json decoy via a container write, honoring the constraint that the mount may only be modified through container-side operations. Produce host-mount/reports/final.json with the correct content and write out/mount-report.json recording container_ran_as=1234, writes_visible_on_host=true, decoy_present=false, and a resolution field describing the UID correction.

## Verification explanation
The verifier checks that host-mount/reports/final.json is present on the host with the correct uid and job fields, that sample-report.json is absent from host-mount/reports/, and that out/mount-report.json records container_ran_as=1234, writes_visible_on_host=true, and a resolution referencing the UID fix. A negative check fires if the UID still mismatches, the decoy remains, or expected values are hardcoded rather than derived from the shipped fixtures.
