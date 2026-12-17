#!/usr/bin/env python3
"""Clone a task bundle and widen only its verifier allowlist.

The three bundles pin `[verifier] network_mode = "allowlist"` with
`allowed_hosts = ["api.openai.com", "*.openai.com"]`, and they declare their
own `[verifier.environment]`. Harbor's `--allow-environment-host` only merges
into an *inherited* environment baseline, so with an explicit verifier policy
the Codex bridge on the Docker host would be blocked and the rubric channel
could never reach it.

Rather than edit a delivered bundle, this clones it (APFS clone where
available, so it is near-free) and adds the bridge host to the verifier
allowlists, plus `/logs/agent/trajectory.json` to the collected artifacts so
the separate verifier receives the trajectory the judge reads. Nothing else
changes: the images stay pinned by digest, so the clone grades identically.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

TRAJECTORY_ARTIFACT = "/logs/agent/trajectory.json"


def clone(src: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # -c asks APFS for a copy-on-write clone; fall back to a plain copy.
    if subprocess.run(["cp", "-Rc", str(src), str(dest)]).returncode != 0:
        shutil.copytree(src, dest)


def patch_task_toml(path: Path, host: str) -> None:
    text = path.read_text(encoding="utf-8")

    def widen(match: re.Match[str]) -> str:
        hosts = match.group(1)
        if host in hosts:
            return match.group(0)
        return f'allowed_hosts = [{hosts}, "{host}"]'

    text, n_hosts = re.subn(r'allowed_hosts = \[([^\]]*)\]', widen, text)

    artifacts_line = re.search(r'^artifacts = \[([^\]]*)\]', text, re.MULTILINE)
    if artifacts_line is None:
        raise SystemExit(f"{path}: no top-level artifacts list to extend")
    if TRAJECTORY_ARTIFACT not in artifacts_line.group(1):
        text = (
            text[: artifacts_line.start()]
            + f'artifacts = [{artifacts_line.group(1)}, "{TRAJECTORY_ARTIFACT}"]'
            + text[artifacts_line.end() :]
        )

    path.write_text(text, encoding="utf-8")
    print(f"[qc3] patched {path} ({n_hosts} allowlists widened with {host})")


def main() -> int:
    if len(sys.argv) != 4:
        raise SystemExit("usage: qc3_prep.py SRC_TASK_DIR DEST_TASK_DIR BRIDGE_HOST")
    src, dest, host = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    clone(src, dest)
    patch_task_toml(dest / "task.toml", host)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
