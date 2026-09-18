#!/usr/bin/env bash
set -euo pipefail
cd "${APP_ROOT:-/app}"
mkdir -p out

# Read the original hosts.d entries before modifying anything so they can be
# documented in the network report.
python3 - > /tmp/_orig_entries.json <<'PY'
import json, pathlib
hd = pathlib.Path("etc/hosts.d")
entries = []
if hd.exists():
    for f in sorted(hd.glob("*.conf")):
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                parts = line.split()
                if len(parts) >= 2:
                    entries.append(f"{parts[1]} -> {parts[0]}")
print(json.dumps(entries))
PY

# Remove the mapping so metrics.local no longer resolves to 127.0.0.1.
rm -f etc/hosts.d/50-metrics.conf

# Run the audit tool against the fixed state; it writes out/audit-report.jsonl.
NETWORK_MODE=none python3 bin/audit-tool

# Document the original state, isolation mode, and the resolution taken.
python3 - <<'PY'
import json, pathlib
orig_entries = json.loads(pathlib.Path("/tmp/_orig_entries.json").read_text())
pathlib.Path("out/network-report.json").write_text(
    json.dumps({
        "network_mode": "none",
        "hosts_file_entries": orig_entries,
        "resolution": "removed etc/hosts.d/50-metrics.conf to prevent loopback resolution",
    }, indent=2) + "\n"
)
PY
