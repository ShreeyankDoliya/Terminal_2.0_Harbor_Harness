#!/usr/bin/env python3
"""Where the pieces of a job bundle live, in either layout.

A finished bundle is restructured by ``reshape_trajectories.py`` into::

    <job>/
      logs/
      trajectory/
        <model_name>/                   e.g. claude-opus-4-8
          config.json   job.log   lock.json   pass_summary.json
          result.json   trajectory_usage.json   trajectory_usage.sent.json
          Run 1/   Run 2/   ...

While a job is still running -- and in every bundle produced before this
layout existed -- those files sit at the job root and the trials sit either
directly under the job root (harbor's hash-named dirs) or at
``trajectory/Run <N>/`` (the previous reshaped layout).

All three must keep working: grading runs against a live-ish bundle, and old
bundles on disk are evidence that must stay readable. So nothing here assumes
a layout. Every lookup tries the restructured location and falls back.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

#: Job-level files that move into ``trajectory/<model>/`` once a bundle is
#: finalized. Order is the order they are listed to the user.
BUNDLE_FILES: tuple[str, ...] = (
    "config.json",
    "job.log",
    "lock.json",
    "pass_summary.json",
    "result.json",
    "trajectory_usage.json",
    "trajectory_usage.sent.json",
)

#: Directories under a job root that are never a trial.
RESERVED_DIRS = frozenset({"trajectory", "logs", ".sources", "_archive"})

_RUN_DIR_RE = re.compile(r"^Run\s+(\d+)$", re.IGNORECASE)

#: Used when a bundle records no model name anywhere. Deliberately not a real
#: model id, so a bundle missing its provenance is obvious on sight.
UNKNOWN_MODEL = "unknown-model"


def is_run_dir(path: Path) -> bool:
    """True for ``Run 1``, ``Run 12`` -- the per-attempt directories."""
    return path.is_dir() and _RUN_DIR_RE.match(path.name) is not None


def run_number(path: Path) -> int:
    m = _RUN_DIR_RE.match(path.name)
    return int(m.group(1)) if m else 0


def model_dirs(job_dir: str | Path) -> list[Path]:
    """Model directories under ``trajectory/``, sorted by name.

    Empty for an unrestructured bundle. Normally holds exactly one entry; a
    list because a bundle re-run against a second model would grow another,
    and silently picking one of two would be worse than handling both.
    """
    trajectory = Path(job_dir) / "trajectory"
    if not trajectory.is_dir():
        return []
    return sorted(
        p for p in trajectory.iterdir() if p.is_dir() and not is_run_dir(p)
    )


def model_dir(job_dir: str | Path) -> Path | None:
    """The bundle's model directory, or None if it has not been restructured.

    When more than one exists, the one holding the most runs wins -- that is
    the bundle's own model rather than a stray directory.
    """
    dirs = model_dirs(job_dir)
    if not dirs:
        return None
    return max(dirs, key=lambda d: (len(list_run_dirs(d)), d.name))


def list_run_dirs(parent: Path) -> list[Path]:
    """``Run <N>`` directories directly inside *parent*, in run order."""
    if not parent.is_dir():
        return []
    return sorted((p for p in parent.iterdir() if is_run_dir(p)), key=run_number)


def run_dirs(job_dir: str | Path) -> list[Path]:
    """Every run directory in a bundle, in run order.

    Covers both ``trajectory/<model>/Run <N>/`` and the older
    ``trajectory/Run <N>/``.
    """
    job = Path(job_dir)
    found: list[Path] = list(list_run_dirs(job / "trajectory"))
    for md in model_dirs(job):
        found.extend(list_run_dirs(md))
    return sorted(found, key=run_number)


def job_file(job_dir: str | Path, name: str) -> Path | None:
    """Resolve a job-level file such as ``pass_summary.json``.

    Looks at the job root and inside the model directory. When both exist --
    which happens when a bundle is re-finalized after being restructured, since
    the finalize steps write to the root -- the newer file wins, so a reader
    never quotes a stale summary.
    """
    job = Path(job_dir)
    candidates = [job / name]
    md = model_dir(job)
    if md is not None:
        candidates.append(md / name)
    existing = [p for p in candidates if p.is_file()]
    if not existing:
        return None
    if len(existing) == 1:
        return existing[0]
    return max(existing, key=lambda p: p.stat().st_mtime)


def read_json(path: Path | None) -> dict | None:
    """Parse a JSON object, or None. Never raises -- callers are report paths."""
    if path is None or not Path(path).is_file():
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def sanitize_model_name(name: str) -> str:
    """A model id made safe to use as one path segment.

    Kept deliberately literal otherwise: the directory is named exactly as the
    run recorded its model (``claude-opus-4-8``), so the bundle says which
    model produced it without anyone having to decode a rewriting rule.
    """
    cleaned = (name or "").strip().replace("/", "-").replace("\\", "-")
    cleaned = cleaned.strip(". ")
    return cleaned or UNKNOWN_MODEL


def model_name(job_dir: str | Path, trials: list[Path] | None = None) -> str:
    """The model this bundle ran, for use as the directory name.

    Read from the job config first, then any trial config, then an existing
    model directory (so re-running on an already-restructured bundle keeps the
    same name instead of inventing a second one).
    """
    job = Path(job_dir)

    config = read_json(job_file(job, "config.json"))
    if config:
        agents = config.get("agents")
        if isinstance(agents, list) and agents and isinstance(agents[0], dict):
            found = agents[0].get("model_name")
            if isinstance(found, str) and found.strip():
                return sanitize_model_name(found)

    candidates = list(trials or [])
    candidates += run_dirs(job)
    for trial in candidates:
        trial_config = read_json(trial / "config.json")
        agent = trial_config.get("agent") if trial_config else None
        if isinstance(agent, dict):
            found = agent.get("model_name")
            if isinstance(found, str) and found.strip():
                return sanitize_model_name(found)

    existing = model_dir(job)
    if existing is not None:
        return existing.name

    return UNKNOWN_MODEL
