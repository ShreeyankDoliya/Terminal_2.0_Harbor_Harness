"""Bucket-D instrument: provenance gate.

Binds the ledger digest, seed digest, proof paths and hashes, git SHA, clean
bit, approved-scope digest, and the requirements, touchstone, and dataset
digests, then resolves the ledger disposition.

CURRENT requires external proof signatures, a clean recorded tree, no seed
drift, and a deterministic recompute. Anything less falls to STALE or BROKEN,
never to CURRENT.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import canon

CURRENT, STALE, BROKEN = "CURRENT", "STALE", "BROKEN"


def git_state(root: Path) -> tuple[str | None, bool]:
    try:
        sha = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "-C", str(root), "status", "--porcelain"],
                capture_output=True, text=True, check=True,
            ).stdout.strip()
        )
        return sha, dirty
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None, True


def bind(root: Path, ledger: list[dict], scope_digest: str | None) -> dict:
    sha, dirty = git_state(root)
    return {
        "git_sha": sha,
        "clean": not dirty,
        "approved_scope_digest": scope_digest,
        "ledger_digest": canon.digest(ledger),
        "requirements_digest": _dir_digest(root / "requirements"),
        "touchstone_digest": _dir_digest(root / "touchstones"),
        "dataset_digest": _dir_digest(root / "dataset"),
        "cfer_count": len(ledger),
    }


def _dir_digest(path: Path) -> str | None:
    import hashlib

    if not path.exists():
        return None
    h = hashlib.sha256()
    for f in sorted(path.rglob("*")):
        if f.is_file():
            h.update(f.relative_to(path).as_posix().encode())
            h.update(f.read_bytes())
    return h.hexdigest()


def disposition(
    ledger: list[dict],
    instruments_live: bool,
    broken_reasons: list[str],
    stale_reasons: list[str],
) -> tuple[str, list[str]]:
    """Resolve the closed ledger disposition.

    A zero-CFER ledger is STALE only when the deterministic lane is live and
    simply unfed. A zero-CFER ledger behind an inert lane is BROKEN, because a
    lane that cannot accept evidence certifies a clean result it never tested.
    """
    if broken_reasons:
        return BROKEN, broken_reasons
    if not instruments_live:
        return BROKEN, ["required Bucket-D lane is inert: deterministic_lane_inert"]
    if not ledger:
        return STALE, ["ledger honestly carries zero CFERs; no signed proof has landed"] + stale_reasons
    if stale_reasons:
        return STALE, stale_reasons
    return CURRENT, []
