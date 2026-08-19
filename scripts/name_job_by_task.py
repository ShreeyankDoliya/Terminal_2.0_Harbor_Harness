#!/usr/bin/env python3
"""Rename a finished job directory from its uuid to the task slug it ran.

Harbor names a job by whatever --job-name it was given, which defaults to the
task path plus a timestamp. With a dataset of uuid-named bundles that produces
directories nobody can read at a glance.

This renames the directory only. The trial layout inside it, including
``trajectory/Run <N>/``, is owned by reshape_trajectories.py and is not touched.

Safety rules, in order of importance:

* Runs last, after grading and after the pending sweep. Every downstream script
  takes the job directory as an argument path rather than looking it up by name,
  and finalize_pending.sh decides by the presence of pass_summary.json, so a
  rename after those steps is inert.
* Refuses to touch a job that has not finished, so a live run can never be moved.
* Archives an existing batch rather than merging into it, because two runs of the
  same task are separate measurements.
* Leaves the job in place on any doubt. A readable name is a convenience and is
  never worth risking recorded evidence for.

Usage: name_job_by_task.py <JOB_DIR> [--apply]
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bundle_layout as layout  # noqa: E402

RESERVED = set(layout.RESERVED_DIRS)


def _trial_dirs(job: Path) -> list[Path]:
    """Every trial in the bundle, whichever layout it is in.

    Runs now sit at ``trajectory/<model>/Run <N>/``. Globbing ``trajectory/*``
    would return the model directory instead of the runs -- and since that
    directory holds the job-level result.json, the mistake would look like it
    worked while reporting on the wrong file.
    """
    trials = list(layout.run_dirs(job))
    trials += [p for p in job.iterdir() if p.is_dir() and p.name not in RESERVED]
    return trials


def _slug_from_job(job: Path) -> str | None:
    """Task slug taken from any trial's recorded task_name."""
    candidates = _trial_dirs(job)
    for trial in candidates:
        result = trial / "result.json"
        if not result.is_file():
            continue
        try:
            name = json.loads(result.read_text()).get("task_name") or ""
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if name:
            return name.rsplit("/", 1)[-1]
    return None


def _is_finished(job: Path) -> bool:
    """A finished job is one Harbor has closed out and whose trials all ended.

    Completion is taken from Harbor's own job-level result.json rather than from
    pass_summary.json, because a summary only appears once the judge has run and
    an oracle or nop run has no trajectory to judge. Requiring the summary would
    conflate graded with finished and leave smoke runs unnamed.
    """
    result = layout.job_file(job, "result.json")
    if result is None:
        return False
    try:
        if not json.loads(result.read_text()).get("finished_at"):
            return False
    except (json.JSONDecodeError, UnicodeDecodeError):
        return False
    trials = _trial_dirs(job)
    return all((t / "result.json").is_file() for t in trials if t.is_dir())


def _batch_date(job: Path) -> str:
    for trial in layout.run_dirs(job):
        result = trial / "result.json"
        if result.is_file():
            try:
                started = json.loads(result.read_text()).get("started_at") or ""
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if len(started) >= 10:
                return started[:10].replace("-", "")
    return "undated"


def main(argv) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    job = Path(args[0]).resolve()
    apply = "--apply" in argv

    if not job.is_dir():
        print(f"[name_job] {job} is not a directory")
        return 1
    if not _is_finished(job):
        print(f"[name_job] {job.name}: skip, job has not finished")
        return 0

    slug = _slug_from_job(job)
    if not slug:
        print(f"[name_job] {job.name}: skip, no task_name recorded in any trial")
        return 0
    if job.name == slug:
        return 0

    target = job.parent / slug
    print(f"[name_job] {job.name} -> {slug}")

    if not apply:
        print("[name_job] dry run")
        return 0

    if target.exists():
        # Batches are never merged. The previous batch moves aside, date stamped
        # from its own recorded start time so the archive stays meaningful.
        archive = job.parent / "_archive" / f"{slug}-{_batch_date(target)}"
        archive.parent.mkdir(parents=True, exist_ok=True)
        n, dest = 1, archive
        while dest.exists():
            n += 1
            dest = archive.parent / f"{archive.name}-{n}"
        shutil.move(str(target), str(dest))
        print(f"[name_job] archived previous batch to {dest.relative_to(job.parent)}")

    job.rename(target)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
