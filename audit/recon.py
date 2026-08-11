"""Recon: record what the gate ran against, before it runs anything.

Every figure a later instrument reports is only interpretable against the tree
state recorded here. A dirty tree presented as clean is a BLOCK condition, so
the dirty bit is recorded from git rather than asserted.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

from shared import PARENT, file_digest, tree_digest

SCANNERS = ("semgrep", "gitleaks", "trivy", "grype", "syft", "shellcheck")


def _git(*args: str) -> str:
    try:
        out = subprocess.run(
            ["git", *args], cwd=PARENT, capture_output=True, text=True, timeout=60
        )
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _tool_version(binary: str) -> str | None:
    path = shutil.which(binary)
    if not path:
        return None
    for flag in ("--version", "version", "-V"):
        try:
            out = subprocess.run(
                [binary, flag], capture_output=True, text=True, timeout=30
            )
        except (OSError, subprocess.SubprocessError):
            continue
        text = (out.stdout or out.stderr).strip().splitlines()
        if text and text[0].strip():
            return text[0].strip()
    return "present, version not reported"


# Where each scanner's rule database lives.
#
# "embedded" means the rules ship inside the binary, so the binary digest fully
# determines them and is a complete pin. "remote" means the scanner fetches a
# mutable database at run time, so a binary digest says nothing about the rules
# that actually ran and the database itself must be pinned by version and digest.
# Conflating the two would let a binary digest stand in for a pin it cannot make.
RULESET_SOURCE = {
    "gitleaks": "embedded",
    "semgrep": "remote",
    "trivy": "remote",
    "grype": "remote",
    "syft": "embedded",
    "shellcheck": "embedded",
}


def scanner_state() -> dict:
    """Availability and pinning for every scanner the scope requires.

    A scanner that is absent is recorded as absent and its instrument refuses.
    It is never recorded as clean. Citing a blocked tool as evidence is the
    BLOCK condition; recording its absence honestly is a coverage gap.

    Pinning is recorded, never asserted. A scanner whose rules ship in the binary
    is pinned by that binary's digest, because the same digest yields the same
    rules and therefore the same finding set. A scanner that fetches a remote
    database is not pinned by its binary and stays unpinned until the database
    itself carries a recorded version and digest.
    """
    state = {}
    for binary in SCANNERS:
        version = _tool_version(binary)
        path = shutil.which(binary)
        binary_digest = None
        if path:
            try:
                binary_digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            except OSError:
                binary_digest = None
        source = RULESET_SOURCE.get(binary, "remote")
        pinned = bool(version and binary_digest and source == "embedded")
        state[binary] = {
            "available": version is not None,
            "version": version,
            "binary_path": path,
            "binary_digest": binary_digest,
            "ruleset_source": source,
            "database_pinned": pinned,
            "database_version": version if pinned else None,
            "database_digest": binary_digest if pinned else None,
            "pin_basis": (
                "rules ship embedded in the binary; the binary digest determines them"
                if pinned else
                "rules are fetched at run time; a binary digest does not pin them"
            ),
        }
    return state


def docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        out = subprocess.run(
            ["docker", "info"], capture_output=True, text=True, timeout=60
        )
        return out.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def surface_map() -> dict:
    dataset = PARENT / "dataset"
    tasks_input = PARENT / "Tasks_INPUT"
    samples = PARENT / "samples"
    return {
        "dataset_bundles": sorted(p.name for p in dataset.iterdir() if p.is_dir())
        if dataset.is_dir() else [],
        "tasks_input_bundles": sorted(p.name for p in tasks_input.iterdir() if p.is_dir())
        if tasks_input.is_dir() else [],
        "samples_bundles": sorted(
            p.name for p in samples.iterdir() if p.is_dir()
        ) if samples.is_dir() else [],
        "dataset_tree_digest": tree_digest(dataset),
        "tasks_input_tree_digest": tree_digest(tasks_input),
        "samples_tree_digest": tree_digest(samples),
    }


def run() -> dict:
    porcelain = _git("status", "--porcelain")
    dirty_paths = [line[3:] for line in porcelain.splitlines() if line.strip()]
    return {
        "git_sha": _git("rev-parse", "HEAD") or None,
        "git_dirty": bool(dirty_paths),
        "git_dirty_entries": len(dirty_paths),
        "git_dirty_paths": dirty_paths,
        "git_history_commits": _git("rev-list", "--count", "HEAD") or None,
        "trinity_registered_submodule": (PARENT / ".gitmodules").is_file(),
        "trinity_worktree_head": _git("-C", "trinity", "rev-parse", "HEAD") or None,
        "python_version": sys.version.split()[0],
        "scanners": scanner_state(),
        "sandbox_docker_available": docker_available(),
        "sandbox_image_pinned": False,
        "crucible_view_digest": file_digest(PARENT / "memory" / "crucible_view.yaml"),
        "roots_digest": file_digest(PARENT / "memory" / "roots.yaml"),
        "surfaces": surface_map(),
    }
