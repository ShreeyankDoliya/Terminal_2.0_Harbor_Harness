#!/usr/bin/env python3
"""Reshape Harbor job bundles so trial dirs sit under ``trajectory/Run <N>/``.

For each job under ``<jobs_dir>/``, move Harbor's hash-named trial directory
(e.g. ``event-ledger-recovery__cyFZw9S``) into ``<job>/trajectory/Run <N>/``.
Also relocates the matching mirror under ``<job>/logs/<trial>/`` to
``<job>/logs/trajectory/Run <N>/`` so the two views stay in sync.

Run index is taken from ``report.json.run_index`` when present (already assigned
by ``judge_trajectory.py``); otherwise falls back to 1-indexed sorted trial
name position. Idempotent — trials already under ``trajectory/`` are skipped.

Harbor's job-level ``result.json`` and ``lock.json`` still reference the
original hash-based trial names; those are historical snapshots and are not
rewritten (downstream harness tooling reads reports/rewards by directory walk,
not by name lookup).
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from pathlib import Path

logger = logging.getLogger("reshape_trajectories")

RESERVED_DIRS = {"trajectory", "logs", ".sources"}


def _is_trial_dir(path: Path) -> bool:
    if not path.is_dir():
        return False
    if path.name in RESERVED_DIRS:
        return False
    has_config = (path / "config.json").is_file()
    has_result = (path / "result.json").is_file()
    has_agent = (path / "agent").is_dir()
    return has_config and (has_result or has_agent)


def _run_index_from_report(trial_dir: Path, fallback: int) -> int:
    report = trial_dir / "report.json"
    if not report.is_file():
        return fallback
    try:
        payload = json.loads(report.read_text(encoding="utf-8"))
    except Exception:
        return fallback
    idx = payload.get("run_index")
    if isinstance(idx, int) and idx > 0:
        return idx
    return fallback


def _target_for_index(job_dir: Path, index: int) -> Path:
    return job_dir / "trajectory" / f"Run {index}"


def _move_dir(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise RuntimeError(f"target already exists: {dst}")
    shutil.move(str(src), str(dst))


def _max_existing_run_index(job_dir: Path) -> int:
    trajectory = job_dir / "trajectory"
    if not trajectory.is_dir():
        return 0
    highest = 0
    for entry in trajectory.iterdir():
        if not entry.is_dir():
            continue
        name = entry.name
        if not name.startswith("Run "):
            continue
        try:
            n = int(name[4:].strip())
        except ValueError:
            continue
        if n > highest:
            highest = n
    return highest


def _write_run_index(report_path: Path, index: int) -> None:
    if not report_path.is_file():
        return
    try:
        payload = json.loads(report_path.read_text(encoding="utf-8"))
    except Exception:
        return
    if payload.get("run_index") == index:
        return
    payload["run_index"] = index
    report_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _job_is_live(trials: list[Path]) -> bool:
    """True when any trial has not finished yet.

    Harbor writes config.json and agent/ the moment a trial starts and only
    writes result.json when it ends, so a trial without result.json is still
    running. Relocating it would rename a directory Harbor still holds: Harbor
    recreates the old path and keeps writing, the run splits across two
    directories, and grading then fails to find config.json.

    This guard is deliberately independent of which directory the caller passed,
    so pointing the script at a parent directory can never relocate a live run.
    A skipped job is picked up by the next sweep once it has finished.
    """
    return any(not (t / "result.json").is_file() for t in trials)


def _reshape_job(job_dir: Path, force: bool, keep_log_mirror: bool = False) -> tuple[int, int]:
    trials = sorted((p for p in job_dir.iterdir() if _is_trial_dir(p)), key=lambda p: p.name)
    if not trials:
        return 0, 0

    if _job_is_live(trials):
        pending = [t.name for t in trials if not (t / "result.json").is_file()]
        logger.info("%s: skip, still running (%s)", job_dir.name, ", ".join(pending))
        return 0, 0

    # Append mode: continue numbering from the highest existing "Run <N>".
    # Sort new trials by their report.json.run_index (Harbor assigns 1..K per
    # invocation) so submission order maps to append order, then offset by
    # max_existing so a second launch of --n-attempts 3 becomes Run 2/3/4
    # (not Run 1/2/3 collision) when Run 1/ already exists.
    max_existing = _max_existing_run_index(job_dir)

    trials_with_local_index = [
        (_run_index_from_report(trial, fallback), trial)
        for fallback, trial in enumerate(trials, start=1)
    ]
    trials_with_local_index.sort(key=lambda pair: pair[0])

    moved = 0
    for local_index, trial in trials_with_local_index:
        assigned_index = max_existing + local_index if max_existing else local_index
        target = _target_for_index(job_dir, assigned_index)

        if target.exists() and not force:
            logger.info("%s: skip (target exists: %s)", trial.name, target.relative_to(job_dir))
            continue

        if target.exists() and force:
            shutil.rmtree(target)

        _move_dir(trial, target)
        if assigned_index != local_index:
            _write_run_index(target / "report.json", assigned_index)
        logger.info("%s -> %s", trial.name, target.relative_to(job_dir))
        moved += 1

        # Harbor writes a per-trial mirror under logs/<trial>/ whose every file
        # is a byte-identical copy of one already inside the trial dir, just
        # with the path flattened into the filename. Keeping it doubles the
        # per-run footprint and gives two places to read the same bytes from,
        # so it is dropped once the trial itself has been relocated. Pass
        # --keep-log-mirror to preserve the old relocate behaviour.
        logs_src = job_dir / "logs" / trial.name
        if logs_src.is_dir():
            if keep_log_mirror:
                logs_dst = job_dir / "logs" / "trajectory" / f"Run {assigned_index}"
                if logs_dst.exists() and force:
                    shutil.rmtree(logs_dst)
                if not logs_dst.exists():
                    _move_dir(logs_src, logs_dst)
                    logger.info("logs/%s -> %s", trial.name, logs_dst.relative_to(job_dir))
            else:
                shutil.rmtree(logs_src)
                logger.info("logs/%s: removed duplicate mirror", trial.name)

    return moved, len(trials)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jobs_dir", type=Path, help="Directory containing job bundles")
    parser.add_argument("--force", action="store_true", help="Overwrite existing trajectory/Run <N>/")
    parser.add_argument("-q", "--quiet", action="store_true", help="Suppress per-trial log lines")
    parser.add_argument(
        "--keep-log-mirror",
        action="store_true",
        help="Relocate logs/<trial>/ instead of deleting it. Its files are byte-identical "
             "copies of the trial dir, so it is dropped by default.",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="[reshape_trajectories] %(message)s",
    )

    if not args.jobs_dir.is_dir():
        print(f"[reshape_trajectories] {args.jobs_dir} is not a directory", file=sys.stderr)
        return 2

    jobs = sorted(p for p in args.jobs_dir.iterdir() if p.is_dir())
    total_moved = 0
    total_trials = 0
    for job in jobs:
        moved, trials = _reshape_job(job, force=args.force, keep_log_mirror=args.keep_log_mirror)
        if trials == 0:
            continue
        total_moved += moved
        total_trials += trials
        if not args.quiet:
            print(f"[reshape_trajectories] {job.name}: {moved}/{trials} trials moved")

    if not args.quiet:
        print(f"[reshape_trajectories] done: {total_moved} moved across {total_trials} trials")

    return 0


if __name__ == "__main__":
    sys.exit(main())
