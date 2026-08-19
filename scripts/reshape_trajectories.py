#!/usr/bin/env python3
"""Reshape Harbor job bundles into ``trajectory/<model>/Run <N>/``.

For each job under ``<jobs_dir>/``, move Harbor's hash-named trial directory
(e.g. ``event-ledger-recovery__cyFZw9S``) into
``<job>/trajectory/<model_name>/Run <N>/``, where ``<model_name>`` is the model
the run recorded (``claude-opus-4-8``), and gather the job-level files --
config.json, job.log, lock.json, pass_summary.json, result.json,
trajectory_usage.json, trajectory_usage.sent.json -- into that same model
directory, so a finished bundle is one self-describing tree::

    <job>/
      logs/
      trajectory/
        claude-opus-4-8/
          config.json  job.log  lock.json  pass_summary.json
          result.json  trajectory_usage.json  trajectory_usage.sent.json
          Run 1/  Run 2/  ...

Also relocates the matching mirror under ``<job>/logs/<trial>/`` to
``<job>/logs/trajectory/Run <N>/`` so the two views stay in sync.

Bundles left in the older ``trajectory/Run <N>/`` shape are migrated into the
model directory on the next run, so this is also the upgrade path.

Run index is taken from ``report.json.run_index`` when present (already assigned
by ``judge_trajectory.py``); otherwise falls back to 1-indexed sorted trial
name position. Idempotent — trials already under ``trajectory/`` are skipped,
and a bundle that is already in its final shape is left alone.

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

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bundle_layout as layout  # noqa: E402

logger = logging.getLogger("reshape_trajectories")

RESERVED_DIRS = set(layout.RESERVED_DIRS)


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


def _target_for_index(job_dir: Path, index: int, model: str) -> Path:
    return job_dir / "trajectory" / model / f"Run {index}"


def _move_dir(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise RuntimeError(f"target already exists: {dst}")
    shutil.move(str(src), str(dst))


def _max_existing_run_index(job_dir: Path) -> int:
    """Highest ``Run <N>`` already in the bundle, across every model directory.

    Counted bundle-wide rather than per model so a second launch never reuses a
    number that is already spoken for: run numbers are how the usage records,
    the judge reports and this tree refer to the same attempt.
    """
    highest = 0
    for run in layout.run_dirs(job_dir):
        n = layout.run_number(run)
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


def _migrate_legacy_runs(job_dir: Path, model: str) -> int:
    """Move ``trajectory/Run <N>/`` into ``trajectory/<model>/Run <N>/``.

    The upgrade path for bundles reshaped before the model directory existed.
    Numbers are preserved: a run's identity is its number, and the usage
    records and judge reports already refer to it by that number.
    """
    legacy = layout.list_run_dirs(job_dir / "trajectory")
    if not legacy:
        return 0
    moved = 0
    for run in legacy:
        target = job_dir / "trajectory" / model / run.name
        if target.exists():
            logger.info("%s: skip migration (target exists: %s)", run.name, target)
            continue
        _move_dir(run, target)
        logger.info("trajectory/%s -> trajectory/%s/%s", run.name, model, run.name)
        moved += 1
    return moved


def _relocate_bundle_files(job_dir: Path, model_dir: Path) -> int:
    """Gather the job-level files into the model directory.

    Only called once the bundle is finalized (see ``_is_finalized``), because
    finalize_pending.sh finds work by looking for a job-root result.json with no
    pass_summary.json beside it. Moving those files out from under an ungraded
    bundle would hide it from that sweep for good.

    A file already present at the destination is replaced when the root copy is
    newer -- that is a re-finalize having rewritten it -- and left alone
    otherwise, so this is safe to run repeatedly.
    """
    moved = 0
    for name in layout.BUNDLE_FILES:
        src = job_dir / name
        if not src.is_file():
            continue
        dst = model_dir / name
        if dst.is_file():
            try:
                if dst.stat().st_mtime >= src.stat().st_mtime:
                    src.unlink()
                    logger.info("%s: dropped stale job-root copy", name)
                    continue
            except OSError:
                continue
            dst.unlink()
        shutil.move(str(src), str(dst))
        logger.info("%s -> trajectory/%s/%s", name, model_dir.name, name)
        moved += 1
    return moved


def _run_label_by_trajectory_id(model_dir: Path) -> dict[str, int]:
    """``trajectory_id`` -> run number, read from each run's own config.json.

    ``config.json.trial_name`` is the hash name harbor gave the trial, which is
    exactly the ``trajectory_id`` the usage record carries, so this maps a
    record to the run it came from without trusting directory order.
    """
    mapping: dict[str, int] = {}
    for run in layout.list_run_dirs(model_dir):
        config = layout.read_json(run / "config.json") or {}
        trial_name = config.get("trial_name")
        if isinstance(trial_name, str) and trial_name:
            mapping[trial_name] = layout.run_number(run)
    return mapping


def _tag_usage_records(model_dir: Path) -> int:
    """Stamp each trajectory_usage record with the run it describes.

    A pass@k bundle writes one record per attempt into a single file, and the
    records were previously distinguishable only by an opaque trajectory_id.
    The tag goes inside ``_diagnostics``, which build_trajectory_usage.py strips
    before posting, so the record on the wire is byte-for-byte what it was.

    Written here as well as at build time because this is the first point where
    the final run numbering is known: an appended launch renumbers its trials.
    """
    usage_path = model_dir / "trajectory_usage.json"
    if not usage_path.is_file():
        return 0
    try:
        records = json.loads(usage_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return 0
    if not isinstance(records, list):
        return 0

    by_id = _run_label_by_trajectory_id(model_dir)
    if not by_id:
        return 0

    changed = 0
    for record in records:
        if not isinstance(record, dict):
            continue
        index = by_id.get(str(record.get("trajectory_id")))
        if index is None:
            continue
        diagnostics = record.get("_diagnostics")
        if not isinstance(diagnostics, dict):
            diagnostics = {}
            record["_diagnostics"] = diagnostics
        if diagnostics.get("run_index") == index and diagnostics.get("run_label") == f"Run {index}":
            continue
        diagnostics["run_index"] = index
        diagnostics["run_label"] = f"Run {index}"
        changed += 1

    if changed:
        usage_path.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
        logger.info("trajectory_usage.json: tagged %d record(s) with their run", changed)
    return changed


def _is_finalized(job_dir: Path) -> bool:
    """True once grading has produced a pass_summary.json for this bundle."""
    return layout.job_file(job_dir, "pass_summary.json") is not None


def _restructure_job(job_dir: Path) -> int:
    """Put a finished bundle into its final shape.

    Separate from the trial move above so it also runs for a bundle whose
    trials were relocated by an earlier version of this script -- that is how
    existing bundles on disk are upgraded.
    """
    trajectory = job_dir / "trajectory"
    if not trajectory.is_dir():
        return 0
    if not _is_finalized(job_dir):
        logger.info("%s: not finalized yet, leaving job-level files in place", job_dir.name)
        return 0

    model = layout.model_name(job_dir)
    changed = _migrate_legacy_runs(job_dir, model)

    model_dir = trajectory / model
    if not model_dir.is_dir():
        return changed

    changed += _relocate_bundle_files(job_dir, model_dir)
    _tag_usage_records(model_dir)
    return changed


def _reshape_job(job_dir: Path, force: bool, keep_log_mirror: bool = False) -> tuple[int, int]:
    trials = sorted((p for p in job_dir.iterdir() if _is_trial_dir(p)), key=lambda p: p.name)
    if not trials:
        # Nothing left to relocate, but the bundle may still be in an older
        # shape -- a previous version of this script moved trials without
        # creating the model directory. Upgrading it is the whole job here.
        _restructure_job(job_dir)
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

    # Resolved before anything moves, from the job config and these trials --
    # after the move the trials are no longer where model_name() looks first.
    model = layout.model_name(job_dir, trials)

    trials_with_local_index = [
        (_run_index_from_report(trial, fallback), trial)
        for fallback, trial in enumerate(trials, start=1)
    ]
    trials_with_local_index.sort(key=lambda pair: pair[0])

    moved = 0
    for local_index, trial in trials_with_local_index:
        assigned_index = max_existing + local_index if max_existing else local_index
        target = _target_for_index(job_dir, assigned_index, model)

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

    _restructure_job(job_dir)

    return moved, len(trials)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_dir", type=Path, help="Single job bundle to reshape")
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

    if not args.job_dir.is_dir():
        print(f"[reshape_trajectories] {args.job_dir} is not a directory", file=sys.stderr)
        return 2

    moved, trials = _reshape_job(args.job_dir, force=args.force, keep_log_mirror=args.keep_log_mirror)
    if not args.quiet and trials:
        print(f"[reshape_trajectories] {args.job_dir.name}: {moved}/{trials} trials moved")

    return 0


if __name__ == "__main__":
    sys.exit(main())
