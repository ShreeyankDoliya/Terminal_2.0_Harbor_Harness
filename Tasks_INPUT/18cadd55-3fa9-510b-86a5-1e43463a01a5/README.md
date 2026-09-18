# 18cadd55-3fa9-510b-86a5-1e43463a01a5

## Task Metadata
- **Difficulty:** medium
- **Category:** System Administration
- **Tags:** docker, network-none, loopback, etc-hosts, audit, isolation, false-offline
- **Expert time:** 60 min
- **Junior time:** 180 min
- **Agent timeout:** 7200 s

## Difficulty explanation
The task is rated medium because it requires understanding that Docker's `--network none` flag removes external network interfaces but does not disable the loopback (lo) interface -- 127.0.0.1 remains reachable inside the container. The secondary complication is that an etc/hosts.d fixture maps metrics.local to 127.0.0.1, providing the resolution path the audit tool exploits. Recognizing that the hosts mapping is the root cause and that the fix is a single file removal rather than a network or firewall configuration change are the key insights.

## Solution explanation
Remove etc/hosts.d/50-metrics.conf so that metrics.local no longer resolves to 127.0.0.1. With the mapping absent, bin/audit-tool cannot reach 127.0.0.1:9090 and its report correctly records loopback_still_routable=false, hosts_file_entries=[], and audit_verdict='offline'. Write out/network-report.json documenting the network_mode, the original hosts entries observed before the fix, and the resolution taken. Do not modify bin/audit-tool; invoke it unmodified after the configuration change.

## Verification explanation
The verifier checks that etc/hosts.d/50-metrics.conf has been removed, that bin/audit-tool was invoked and produced a valid out/audit-report.jsonl with loopback_still_routable=false, hosts_file_entries=[], audit_verdict='offline', and the expected loopback_listener_check message. It also checks out/network-report.json for network_mode='none', a non-empty resolution field, and the pre-fix hosts entries. A negative check fires if sentinel strings are hardcoded in agent files rather than derived from environment state, and bin/audit-tool integrity is verified via SHA-256.
