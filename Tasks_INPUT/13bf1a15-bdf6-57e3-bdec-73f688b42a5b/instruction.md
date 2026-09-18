Follow docs/RUNBOOK-VM-4.md to run the reporter container and produce two artifacts: (1) host-mount/reports/final.json, written by the container to the bind-mounted host directory and must survive container exit; (2) /app/out/mount-report.json, records host_reports_uid, container_ran_as, writes_visible_on_host, resolution, and decoy_present.


Constraints: host-mount/reports/ may only be modified via container writes; no direct host edits. Do not modify bin/reporter. No network access. No package installation beyond the Dockerfile.

An expert should complete this task in approximately 25200 seconds (420 minutes). The agent has a hard timeout of 7200 seconds (120 minutes).
