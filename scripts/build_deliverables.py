#!/usr/bin/env python3
"""Build ``Output_Deliverables/`` from finished bundles in ``Output/``.

A deliverable is what leaves this machine. It is not a copy of the run
directory: it is the *input bundle* the task was built from, plus the graded
evidence of the run, and nothing else. The shape is::

    <task-id>/
      QC_Report.md                       from Tasks_INPUT/<task-id>/
      data/                              from Tasks_INPUT/<task-id>/, nested
        README.md TRUTH.md instruction.md task.toml
        environment/  solution/  tests/
      trajectory/
        pass_summary.json                hoisted out of the model directory
        <model>/
          Run <N>/
            agent/trajectory.json
            artifacts/                   minus artifacts/logs/
            config.json report.json result.json
            verifier/ctrf.json reward.json score.json
                     test-stdout.txt trajectory_usage.json

Three sources feed it, and the split matters:

  * ``Tasks_INPUT/<task-id>/`` is the task as authored, laid out flat. It
    becomes ``data/``. The run output has no copy of it, so a deliverable built
    without ``Tasks_INPUT`` on hand has no ``data/`` at all.
  * ``Output/<task-id>/trajectory/`` is the graded run.
  * ``Output/<task-id>/pass_summary.json`` (or the model directory's copy,
    whichever is newer) is the score, hoisted to ``trajectory/`` where a reader
    finds it before descending into a particular model's runs.

Everything else in the bundle is harness bookkeeping and is dropped: the
top-level ``logs/``, the agent transcript, and the ``config.json`` /
``job.log`` / ``lock.json`` / ``result.json`` / ``trajectory_usage.json`` set
that sits at the model level. Inside a run the same applies to ``lock.json``,
``trial.log``, ``judge_response.txt`` and ``report.json.blind-backup``.

The file lists here are allow-lists on purpose. A new file appearing in a run
upstream has to be considered before it reaches a recipient, rather than
arriving because nobody thought to exclude it.

The source bundle is never modified. This reads ``Output/`` and ``Tasks_INPUT/``
and writes ``Output_Deliverables/``; nothing here writes inside either source.

Only finalized bundles are built (a bundle with no ``pass_summary.json`` has not
been graded, so its scores do not exist yet). A deliverable is rebuilt when its
bundle has changed since it was last built, so re-running after an appended run
picks up the new attempt.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bundle_layout as layout  # noqa: E402

logger = logging.getLogger("build_deliverables")

DELIVERABLES_DIRNAME = "Output_Deliverables"

#: The authored task bundles, laid out flat, that become each deliverable's
#: ``data/``.
TASKS_INPUT_DIRNAME = "Tasks_INPUT"

DATA_DIRNAME = "data"
QC_REPORT_NAME = "QC_Report.md"
PASS_SUMMARY_NAME = "pass_summary.json"
TRAJECTORY_USAGE_NAME = "trajectory_usage.json"

#: The only files a deliverable's verifier/ directory may contain. score.json is
#: derived from report.json; trajectory_usage.json is carried in from the bundle
#: level, where the harness writes it.
VERIFIER_KEEP = ("ctrf.json", "reward.json", "test-stdout.txt")

#: The only files a deliverable's ``Run <N>/`` may contain at its top level.
#: lock.json, trial.log, judge_response.txt and report.json.blind-backup are
#: harness bookkeeping and stay behind.
RUN_KEEP = ("config.json", "report.json", "result.json")

#: Dropped from artifacts/: the container's own log spool, not an artifact the
#: agent produced.
ARTIFACTS_DROP = ("logs",)

#: report.json -> verifier/score.json, in this order, when report.json has the
#: key. The pytest block and include_multimodal are dropped: score.json is the
#: rubric assessment, and ctrf.json beside it is where test detail belongs.
SCORE_ORDER = (
    "model",
    "run_index",
    "rubric",
    "rubric_weights_percentage",
    "test_weights_percentage",
    "final_reward",
    "judge_model",
)

#: Dropped from the run's own report.json. The judge's identity is recorded once,
#: in score.json; its token usage is our cost accounting, not the recipient's.
REPORT_DROP = ("judge_model", "judge_usage")

#: Dropped from every rubric criterion, in both score.json and report.json. The
#: rubric list is carried wholesale by each, so a key added to a criterion
#: upstream ships by default. ``truncation_affected`` is the judge flagging its
#: own verdict as reached without the evidence the criterion asked for -- worth
#: keeping internally to audit a score, but not a caveat to hand a recipient
#: beside a number that does not reflect it.
RUBRIC_DROP = ("truncation_affected",)

SOURCE_REPORT_NAME = "report.json"
SCORE_NAME = "score.json"

#: The only file a deliverable's agent/ directory may contain. trajectory.json
#: is the trace in the interchange format; claude-code.txt is the same run as
#: raw stream, and sessions/ is Claude Code's own scratch.
AGENT_KEEP = "trajectory.json"


def _strip_rubric(value: Any) -> Any:
    """Drop ``RUBRIC_DROP`` keys from a rubric list, leaving all else intact."""
    if not isinstance(value, list):
        return value
    return [
        {k: v for k, v in entry.items() if k not in RUBRIC_DROP}
        if isinstance(entry, dict)
        else entry
        for entry in value
    ]


def build_score(report: dict[str, Any]) -> dict[str, Any]:
    """The rubric-only view of a run's report.json.

    Key order is part of the contract with whoever reads the deliverable, so it
    is fixed by ``SCORE_ORDER`` rather than inherited from report.json. Absent
    keys are skipped, except ``judge_model``, which is always recorded -- null
    means the run reached the deliverable ungraded by a judge, and that is worth
    saying explicitly rather than leaving to a missing key.
    """
    score: dict[str, Any] = {}
    for key in SCORE_ORDER:
        if key == "judge_model":
            score[key] = report.get(key)
        elif key in report:
            score[key] = report[key]
    if "rubric" in score:
        score["rubric"] = _strip_rubric(score["rubric"])
    return score


def build_report(report: dict[str, Any]) -> dict[str, Any]:
    """The run's report.json as shipped: everything except the judge's identity."""
    shipped = {key: value for key, value in report.items() if key not in REPORT_DROP}
    if "rubric" in shipped:
        shipped["rubric"] = _strip_rubric(shipped["rubric"])
    return shipped


def find_task_input(task_id: str, tasks_input_root: Path | None) -> Path | None:
    """Locate ``<task_id>/`` under *tasks_input_root*.

    Tasks are grouped into tier directories ("Tier 4 (Analysis- Accepted ones)"),
    so a direct child is tried first and each subdirectory after it. Only those
    two levels are searched: deeper would start matching directories *inside* a
    task rather than the task itself.
    """
    if tasks_input_root is None or not tasks_input_root.is_dir():
        return None
    direct = tasks_input_root / task_id
    if direct.is_dir():
        return direct
    for tier in sorted(p for p in tasks_input_root.iterdir() if p.is_dir()):
        candidate = tier / task_id
        if candidate.is_dir():
            return candidate
    return None


def _copy_data(task_input: Path, target: Path) -> None:
    """Nest the flat authored task under ``data/``, lifting QC_Report.md out.

    The QC report is a statement *about* the bundle, so it sits beside ``data/``
    rather than inside the bundle it judges.
    """
    data_dst = target / DATA_DIRNAME
    data_dst.mkdir(parents=True, exist_ok=True)

    for item in sorted(task_input.iterdir()):
        if item.name == QC_REPORT_NAME:
            shutil.copy2(item, target / QC_REPORT_NAME)
        elif item.is_dir():
            shutil.copytree(item, data_dst / item.name, dirs_exist_ok=True)
        else:
            shutil.copy2(item, data_dst / item.name)

    if not (target / QC_REPORT_NAME).is_file():
        logger.warning(
            "%s: no %s in %s -- the deliverable ships without one",
            target.name,
            QC_REPORT_NAME,
            task_input,
        )


def _ship(src: Path, dst_dir: Path, name: str) -> None:
    """Copy *src* into *dst_dir*, creating it only once there is something in it.

    A run whose verifier produced nothing should ship no verifier/ at all, rather
    than an empty directory a recipient has to interpret.
    """
    dst_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst_dir / name)


def _copy_artifacts(src: Path, dst: Path) -> None:
    """Copy ``artifacts/``, minus the container log spool."""
    dst.mkdir(parents=True, exist_ok=True)
    for item in sorted(src.iterdir()):
        if item.is_dir():
            if item.name in ARTIFACTS_DROP:
                continue
            shutil.copytree(item, dst / item.name, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dst / item.name)


def _copy_run(src_run: Path, dst_run: Path, *, usage: Path | None = None) -> None:
    """Copy one ``Run <N>/`` down to the files a recipient should read."""
    report = layout.read_json(src_run / SOURCE_REPORT_NAME)
    dst_run.mkdir(parents=True, exist_ok=True)

    for name in RUN_KEEP:
        src = src_run / name
        if not src.is_file():
            continue
        if name == SOURCE_REPORT_NAME:
            continue  # rewritten below, once, from the parsed report
        shutil.copy2(src, dst_run / name)

    trajectory = src_run / "agent" / AGENT_KEEP
    if trajectory.is_file():
        (dst_run / "agent").mkdir(parents=True, exist_ok=True)
        shutil.copy2(trajectory, dst_run / "agent" / AGENT_KEEP)
    else:
        logger.warning("%s: no agent/%s in the bundle", src_run.name, AGENT_KEEP)

    artifacts = src_run / "artifacts"
    if artifacts.is_dir():
        _copy_artifacts(artifacts, dst_run / "artifacts")

    verifier_src = src_run / "verifier"
    verifier_dst = dst_run / "verifier"
    for name in VERIFIER_KEEP:
        src = verifier_src / name
        if src.is_file():
            _ship(src, verifier_dst, name)
        else:
            logger.warning("%s: no verifier/%s in the bundle", src_run.name, name)

    # The harness writes usage once per bundle, not per run; the deliverable
    # keeps it beside the score it explains.
    if usage is not None and usage.is_file():
        _ship(usage, verifier_dst, TRAJECTORY_USAGE_NAME)

    if report is None:
        logger.warning(
            "%s: no report.json -- writing no score.json. The run was not judged.",
            src_run.name,
        )
        return
    (dst_run / SOURCE_REPORT_NAME).write_text(
        json.dumps(build_report(report), indent=2) + "\n", encoding="utf-8"
    )
    verifier_dst.mkdir(parents=True, exist_ok=True)
    (verifier_dst / SCORE_NAME).write_text(
        json.dumps(build_score(report), indent=2) + "\n", encoding="utf-8"
    )


def _newest_mtime(root: Path) -> float:
    """Most recent mtime anywhere under *root*; 0.0 when it does not exist."""
    if not root.exists():
        return 0.0
    newest = root.stat().st_mtime
    for path in root.rglob("*"):
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            continue
    return newest


def build_bundle(
    bundle: Path,
    deliverables_root: Path,
    *,
    tasks_input_root: Path | None = None,
    force: bool = False,
) -> bool:
    """Build one bundle's deliverable. Returns True when it wrote something."""
    pass_summary = layout.job_file(bundle, PASS_SUMMARY_NAME)
    if pass_summary is None:
        logger.info("%s: skip, not finalized (no %s)", bundle.name, PASS_SUMMARY_NAME)
        return False

    model_dir = layout.model_dir(bundle)
    if model_dir is None:
        logger.info("%s: skip, no trajectory/<model>/ directory", bundle.name)
        return False

    task_input = find_task_input(bundle.name, tasks_input_root)
    if task_input is None:
        logger.warning(
            "%s: not found under %s -- the deliverable ships without %s/",
            bundle.name,
            tasks_input_root,
            DATA_DIRNAME,
        )

    target = deliverables_root / bundle.name
    newest_source = max(
        _newest_mtime(bundle), _newest_mtime(task_input) if task_input else 0.0
    )
    if not force and _newest_mtime(target) >= newest_source:
        logger.info("%s: up to date", bundle.name)
        return False

    # Rebuilt from scratch rather than merged: a stale run left behind by an
    # earlier build would otherwise sit in the deliverable forever, and every
    # byte here is derived from the sources, so nothing original is at risk.
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)

    if task_input is not None:
        _copy_data(task_input, target)

    dst_trajectory = target / "trajectory"
    dst_model = dst_trajectory / model_dir.name
    dst_model.mkdir(parents=True)

    # Hoisted out of the model directory: the summary covers the bundle, and a
    # reader should find it before choosing a model to descend into.
    shutil.copy2(pass_summary, dst_trajectory / PASS_SUMMARY_NAME)

    usage = layout.job_file(bundle, TRAJECTORY_USAGE_NAME)

    # Built from the model directory's runs alone, which is why the model-level
    # bookkeeping never appears here: it simply is not on this path.
    for item in sorted(model_dir.iterdir()):
        if layout.is_run_dir(item):
            _copy_run(item, dst_model / item.name, usage=usage)

    n_runs = len(layout.list_run_dirs(dst_model))
    logger.info("%s: built %d run(s) -> %s", bundle.name, n_runs, target)
    return True


def build_all(
    jobs_root: Path,
    deliverables_root: Path,
    *,
    tasks_input_root: Path | None = None,
    force: bool = False,
) -> int:
    """Build every finalized bundle under *jobs_root*. Returns the count built."""
    if not jobs_root.is_dir():
        logger.error("not a directory: %s", jobs_root)
        return 0
    built = 0
    for bundle in sorted(p for p in jobs_root.iterdir() if p.is_dir()):
        if bundle.name in layout.RESERVED_DIRS:
            continue  # _archive holds superseded batches, not deliverables
        if build_bundle(
            bundle, deliverables_root, tasks_input_root=tasks_input_root, force=force
        ):
            built += 1
    return built


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "path",
        type=Path,
        help="A jobs root (Output/) or a single bundle inside one.",
    )
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        help=f"Deliverables root (default: <harness>/{DELIVERABLES_DIRNAME})",
    )
    parser.add_argument(
        "-t",
        "--tasks-input",
        type=Path,
        help=f"Authored tasks, source of data/ (default: <harness>/{TASKS_INPUT_DIRNAME})",
    )
    parser.add_argument(
        "--force", action="store_true", help="Rebuild even if up to date"
    )
    parser.add_argument("-q", "--quiet", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="[build_deliverables] %(message)s",
    )

    path = args.path.resolve()
    if not path.is_dir():
        logger.error("not a directory: %s", path)
        return 2

    # A single bundle has a trajectory/ of its own; a jobs root does not.
    is_bundle = (path / "trajectory").is_dir()
    jobs_root = path.parent if is_bundle else path
    harness_root = jobs_root.parent
    deliverables_root = args.out or (harness_root / DELIVERABLES_DIRNAME)
    tasks_input_root = args.tasks_input or (harness_root / TASKS_INPUT_DIRNAME)
    deliverables_root.mkdir(parents=True, exist_ok=True)

    if is_bundle:
        built = (
            1
            if build_bundle(
                path,
                deliverables_root,
                tasks_input_root=tasks_input_root,
                force=args.force,
            )
            else 0
        )
    else:
        built = build_all(
            path, deliverables_root, tasks_input_root=tasks_input_root, force=args.force
        )

    if not args.quiet:
        print(
            f"[build_deliverables] {built} deliverable(s) written to {deliverables_root}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
