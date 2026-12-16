#!/usr/bin/env python3
"""Turn one raw Harbor job dir into the task-first layout.

    Output/<job-tag>/<task>__<rand>/ ...        (what Harbor writes)
        ->
    Output/<task-dir>/run1..runN/ ...           (what we want)
    Output/<task-dir>/runs.json
    Output/<task-dir>/pass_summary.json
    Output/<task-dir>/job.log                   (only if the job wrote one)

Run numbering follows started_at, so run1 is genuinely the first attempt. The
contents of each run dir are exactly what Harbor emitted for that trial, plus
its logs/<trial> subtree if the job wrote one.

A run without report.json had no judge pass, so its rubric score does not
exist. Those fields stay null with a recorded reason rather than being imputed.

Usage:
    scripts/finalize_task_output.py <JOB_DIR> [--name <task-dir>] [--apply]

Standing convention for this repo: a task's output lives at Output/<task_id>/
with no date or checksum suffix. Run batches are never merged, so when a task is
re-run, move the existing Output/<task_id>/ into Output/_archive/ first and let
the new batch take the plain name. --name overrides the target directory and is
only needed for that archiving step.
"""

import json
import shutil
import statistics
import sys
from pathlib import Path
from typing import Final

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bundle_layout as layout  # noqa: E402

NOT_MEASURED = "judge pass not run for this trial; no report.json emitted"
TEST_WEIGHT: Final = 0.9
JUDGE_WEIGHT: Final = 0.1


def trial_dirs(job: Path):
    out = []
    # Top-level children are harbor's own trial dirs on a bundle that has not
    # been reshaped; run_dirs() covers the reshaped ones. The trial_name check
    # below rejects the job-level result.json either way.
    children = sorted(job.iterdir()) + layout.run_dirs(job)
    for child in children:
        if not child.is_dir():
            continue
        rj = child / "result.json"
        if not rj.is_file():
            continue
        try:
            d = json.loads(rj.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if d.get("trial_name"):
            out.append((d.get("started_at") or "", child, d))
    out.sort(key=lambda t: (t[0], t[1].name))
    return out


def agent_of(d):
    ai = d.get("agent_info") or {}
    cfg = d.get("config") or {}
    if isinstance(ai, dict) and ai.get("name"):
        return ai["name"]
    if isinstance(cfg, dict):
        if cfg.get("agent"):
            return cfg["agent"]
        ac = cfg.get("agent_config") or {}
        if isinstance(ac, dict) and ac.get("name"):
            return ac["name"]
    return None


def reward_of(d):
    vr = d.get("verifier_result") or {}
    if not isinstance(vr, dict):
        return None
    for scope in (vr.get("rewards"), vr):
        if isinstance(scope, dict):
            for k in ("reward", "score", "value"):
                if k in scope:
                    return scope[k]
    return None


def run_scores(run_dir: Path, result: dict):
    rec = {
        "include_multimodal": None,
        "test_weights_percentage": None,
        "rubric_weights_percentage": None,
        "combined_score": None,
        "model": None,
    }
    report = run_dir / "report.json"
    if report.is_file():
        d = json.loads(report.read_text())
        rec["model"] = d.get("model")
        rec["include_multimodal"] = d.get("include_multimodal")
        rec["test_weights_percentage"] = d.get("test_weights_percentage")
        rec["rubric_weights_percentage"] = d.get("rubric_weights_percentage")
        test_pct = rec["test_weights_percentage"]
        rubric_pct = rec["rubric_weights_percentage"]
        if test_pct is not None and rubric_pct is not None:
            rec["combined_score"] = round(TEST_WEIGHT * test_pct + JUDGE_WEIGHT * rubric_pct, 2)
    else:
        r = reward_of(result)
        rec["test_weights_percentage"] = None if r is None else round(r * 100, 2)
        rec["rubric_status"] = NOT_MEASURED
    return rec


def mean_or_none(vals):
    vals = [v for v in vals if v is not None]
    return round(statistics.fmean(vals), 2) if vals else None


def _existing_batch_date(task_dir: Path) -> str:
    """Date-stamp for an archived batch, taken from its own recorded run time."""
    runs = task_dir / "runs.json"
    if runs.is_file():
        try:
            idx = json.loads(runs.read_text())
            started = (idx.get("runs") or [{}])[0].get("started_at") or ""
            if len(started) >= 10:
                return started[:10].replace("-", "")
        except (json.JSONDecodeError, IndexError, AttributeError):
            pass
    return "undated"


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    job = Path(args[0]).resolve()
    apply = "--apply" in argv
    name = None
    if "--name" in argv:
        i = argv.index("--name")
        if i + 1 < len(argv):
            name = argv[i + 1]

    if not job.is_dir():
        print(f"error: not a directory: {job}")
        return 1

    trials = trial_dirs(job)
    if not trials:
        print(f"error: no completed trials in {job.name}")
        return 1

    slug = (trials[0][2].get("task_name") or "").rsplit("/", 1)[-1] or job.name
    task_dir = job.parent / (name or slug)

    cfg_path = layout.job_file(job, "config.json")
    job_cfg = json.loads(cfg_path.read_text()) if cfg_path is not None else {}
    job_log = layout.job_file(job, "job.log")
    has_log = job_log is not None

    print(f"job      : {job.name}")
    print(f"task dir : {task_dir.name}{'  (EXISTS)' if task_dir.exists() else ''}")
    print(f"trials   : {len(trials)}")
    runs, per_run = [], []
    for i, (started, src, d) in enumerate(trials, 1):
        scores = run_scores(src, d)
        r = reward_of(d)
        print(
            f"  run{i} <- {src.name}  started={started[11:19]}  "
            f"reward={r}  rubric={scores['rubric_weights_percentage']}"
        )
        runs.append(
            {
                "run": f"run{i}",
                "origin_job": job.name,
                "origin_trial": d.get("trial_name"),
                "started_at": started,
                "finished_at": d.get("finished_at"),
                "reward": r,
                "task_checksum": d.get("task_checksum"),
                "agent": agent_of(d),
            }
        )
        per_run.append({"run": f"run{i}", "run_index": i, "origin_job": job.name, **scores})

    if task_dir.exists():
        if "--archive-existing" not in argv:
            print("\nerror: target task dir already exists; pass --name or --archive-existing")
            return 1
        # Batches are never merged. The existing batch moves aside so the new
        # one can take the plain task-id name.
        import datetime
        stamp = _existing_batch_date(task_dir)
        archive = task_dir.parent / "_archive" / f"{task_dir.name}-{stamp}"
        archive.parent.mkdir(parents=True, exist_ok=True)
        n = 1
        target = archive
        while target.exists():
            n += 1
            target = archive.parent / f"{archive.name}-{n}"
        shutil.move(str(task_dir), str(target))
        print(f"  archived existing batch to {target.relative_to(task_dir.parent.parent)}")
    if not apply:
        print("\nDRY RUN. Re-run with --apply.")
        return 0

    task_dir.mkdir(parents=True)
    logs = job / "logs"
    for i, (_started, src, d) in enumerate(trials, 1):
        dest = task_dir / f"run{i}"
        shutil.copytree(src, dest)
        paired = logs / (d.get("trial_name") or "")
        if paired.is_dir():
            shutil.copytree(paired, dest / "logs")
    if job_log is not None:
        shutil.copy2(job_log, task_dir / "job.log")

    (task_dir / "runs.json").write_text(
        json.dumps(
            {
                "task_id": slug,
                "run_count": len(runs),
                "jobs": {
                    job.name: {
                        "job_log": has_log,
                        "n_attempts": job_cfg.get("n_attempts"),
                        "n_concurrent_trials": job_cfg.get("n_concurrent_trials"),
                        "retry": job_cfg.get("retry"),
                        "agents": job_cfg.get("agents"),
                        "tasks": job_cfg.get("tasks"),
                    }
                },
                "runs": runs,
            },
            indent=2,
        )
        + "\n"
    )

    models = {r["model"] for r in per_run if r["model"]}
    rubrics = [r["rubric_weights_percentage"] for r in per_run]
    summary = {
        "task_id": slug,
        "model": sorted(models)[0] if len(models) == 1 else sorted(models) or None,
        "runs": len(per_run),
        "average_combined_score": mean_or_none([r["combined_score"] for r in per_run]),
        "average_test_weights_percentage": mean_or_none(
            [r["test_weights_percentage"] for r in per_run]
        ),
        "average_rubric_weights_percentage": mean_or_none(rubrics),
        "rubric_runs_measured": sum(1 for v in rubrics if v is not None),
        "per_run": [{k: v for k, v in r.items() if k != "model"} for r in per_run],
    }
    (task_dir / "pass_summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    print(f"\nWrote {task_dir}")
    print(f"Raw job dir left in place: {job}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
