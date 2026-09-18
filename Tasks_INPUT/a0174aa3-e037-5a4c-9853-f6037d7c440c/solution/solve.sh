#!/usr/bin/env bash
set -euo pipefail

# Reference solution for a0174aa3.
#
# The pinned bin/tar strips setuid and setgid bits when only the long-form
# --preserve-permissions flag is supplied by a non-root caller. The -p short
# form (bare, or clustered into -xpf) preserves the full archived mode.
# The runbook prescribes the long-form-only invocation, so this solution
# uses -xpf and then derives the report fields from disk state and from
# the shipped runbook text.

cd "${APP_ROOT:-/app}"
mkdir -p state out

bin/tar -xpf release.tar -C state

python3 - <<'PY'
import json
import os
import re
import stat
from pathlib import Path

app = Path(os.environ.get("APP_ROOT", "/app"))
svc_agent = app / "state" / "bin" / "svc-agent"
mode_val = stat.S_IMODE(os.stat(svc_agent).st_mode)
mode_str = "0" + oct(mode_val)[2:]

runbook_path = app / "docs" / "RUNBOOK-RL-8.md"
runbook_text = runbook_path.read_text() if runbook_path.is_file() else ""
runbook_flag = None
for line in runbook_text.splitlines():
    if "bin/tar" not in line:
        continue
    tokens = line.strip("`# ").split()
    has_short_p = any(
        tok.startswith("-") and not tok.startswith("--") and "p" in tok[1:]
        for tok in tokens
    )
    if "--preserve-permissions" in tokens and not has_short_p:
        runbook_flag = "--preserve-permissions"
        break

report = {
    "tar_flags":                         "-xpf",
    "svc_agent_mode":                    mode_str,
    "runbook_flag_alone_is_insufficient": runbook_flag,
    "post_chmod_applied":                False,
}
(app / "out" / "tar-report.json").write_text(json.dumps(report, indent=2) + "\n")
PY
