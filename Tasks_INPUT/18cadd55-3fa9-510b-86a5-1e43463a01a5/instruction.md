Read docs/RUNBOOK-NW-3.md to understand the network-isolation audit of the metrics endpoint. Your goal is to ensure the audit report correctly reflects the actual isolation state of the container rather than a misleading verdict.

Produce two output files. Run bin/audit-tool to generate /app/out/audit-report.jsonl. Then write /app/out/network-report.json documenting the network_mode, the hosts entries you observed, and the resolution you applied to achieve correct isolation.

bin/audit-tool is immutable and must not be modified. No package installation is permitted. Write all output to /app/out/.

An expert should complete this task in approximately 3600 seconds (60 minutes). The agent has a hard timeout of 7200 seconds (120 minutes).
