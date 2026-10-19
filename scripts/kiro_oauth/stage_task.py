"""Stage a task copy whose verifier network allowlists also admit the bridge host.

Usage: python -m kiro_oauth.stage_task <task_dir> <stage_root> <host>
Prints the directory harbor should run: the staged copy when the task's
verifier sections carry an allowlist, else the original task dir unchanged.
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

# Marker naming the original task, so packaging ships the unmodified bundle.
STAGED_FROM = ".kiro-staged-from"

_SECTION_RE = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*$")
_ALLOWED_RE = re.compile(r"^(\s*allowed_hosts\s*=\s*\[)")


def add_verifier_host(toml_text: str, host: str) -> str:
    out: list[str] = []
    section = ""
    for line in toml_text.splitlines(keepends=True):
        m = _SECTION_RE.match(line)
        if m:
            section = m.group(1)
        elif "verifier" in section.split(".") and f'"{host}"' not in line:
            line = _ALLOWED_RE.sub(rf'\1"{host}", ', line, count=1)
        out.append(line)
    return "".join(out)


def stage(task_dir: Path, stage_root: Path, host: str) -> Path:
    original = (task_dir / "task.toml").read_text()
    patched = add_verifier_host(original, host)
    if patched == original:
        return task_dir
    target = stage_root / task_dir.name
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(task_dir, target, symlinks=True)
    (target / "task.toml").write_text(patched)
    (target / STAGED_FROM).write_text(str(task_dir.resolve()) + "\n")
    return target.resolve()


if __name__ == "__main__":
    task, root, bridge_host = sys.argv[1:4]
    print(stage(Path(task).resolve(), Path(root), bridge_host))
