#!/usr/bin/env python3
"""Build ``Output_Deliverables/`` from finished bundles in ``Output/``.

The deliverable is what leaves this machine. It mirrors the finalized bundle --
same ``trajectory/<model>/Run <N>/`` shape, same names -- with four
differences, all of them removals or rewrites of things a recipient should not
have to read:

  1. The bundle's top-level ``logs/`` directory is not carried over. Everything
     inside ``trajectory/`` is, including ``job.log``, each run's ``trial.log``
     and ``artifacts/logs/``.
  2. ``agent/`` holds exactly one file: ``trajectory.json``. The raw stream
     (``claude-code.txt``), the session scratch (``sessions/``) and ``setup/``
     are dropped -- trajectory.json is the trace, in the interchange format.
  3. ``verifier/`` holds exactly two files: ``ctrf.json`` and ``score.json``.
     The reward scalars (``reward.json``, ``reward.txt``, ``reward_raw.*``) and
     ``test-stdout.txt`` are dropped; ctrf.json already carries the test detail.
  4. ``report.json`` becomes ``verifier/score.json``: the run's identity, the
     rubric percentage and a tally counted from the rubric, then the rubric
     assessment itself and the judge. The pytest block, its percentage and the
     combined ``final_reward`` are dropped -- ctrf.json beside it is where test
     detail belongs.

The source bundle is never modified. This reads ``Output/`` and writes
``Output_Deliverables/``; nothing here writes inside a bundle.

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

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bundle_layout as layout  # noqa: E402

logger = logging.getLogger("build_deliverables")

DELIVERABLES_DIRNAME = "Output_Deliverables"

#: The only files a deliverable's verifier/ directory may contain.
VERIFIER_KEEP = ("ctrf.json", "score.json")

#: report.json -> verifier/score.json. Carried through before the rubric, in
#: this order, when report.json has them.
SCORE_HEAD = ("model", "run_index", "rubric_weights_percentage")

#: Carried through after the rubric, in this order.
SCORE_TAIL = ("judge_model", "judge_usage")

#: Everything else in report.json is dropped -- notably the whole ``pytest``
#: block, ``test_weights_percentage`` and ``final_reward``. score.json is the
#: rubric assessment; test detail belongs in ctrf.json beside it. Both lists
#: are deliberately allow-lists, so a new key added to report.json upstream has
#: to be considered before it reaches a recipient rather than arriving because
#: nobody thought to exclude it.

SOURCE_REPORT_NAME = "report.json"
SCORE_NAME = "score.json"

#: The only file a deliverable's agent/ directory may contain. trajectory.json
#: is the trace in the interchange format; claude-code.txt is the same run as
#: raw stream, and sessions/ is Claude Code's own scratch.
AGENT_KEEP = "trajectory.json"


def build_score(report: dict) -> dict:
    """The rubric-only view of a run's report.json.

    ``total``/``passed``/``failed`` are counted from the rubric itself rather
    than read from report.json, which records no such tally -- and ``reward``
    is ``rubric_weights_percentage`` on a 0-1 scale. Deriving all four here
    keeps them consistent with the rubric they are printed above: a criterion
    added or dropped upstream moves the counts with it.
    """
    rubric = report.get("rubric")
    rubric = rubric if isinstance(rubric, list) else []
    entries = [e for e in rubric if isinstance(e, dict)]

    score: dict = {key: report[key] for key in SCORE_HEAD if key in report}
    score["total"] = len(entries)
    score["passed"] = sum(1 for e in entries if e.get("passed") is True)
    score["failed"] = sum(1 for e in entries if e.get("passed") is False)

    percentage = report.get("rubric_weights_percentage")
    if isinstance(percentage, (int, float)) and not isinstance(percentage, bool):
        score["reward"] = round(percentage / 100, 2)

    score["rubric"] = rubric
    score.update({key: report[key] for key in SCORE_TAIL if key in report})
    return score


def _copy_run(src_run: Path, dst_run: Path) -> None:
    """Copy one ``Run <N>/``, applying the verifier and report rules."""
    report = layout.read_json(src_run / SOURCE_REPORT_NAME)
    dst_run.mkdir(parents=True, exist_ok=True)

    for item in sorted(src_run.iterdir()):
        if item.name == SOURCE_REPORT_NAME:
            continue  # becomes verifier/score.json below
        if item.name in ("verifier", "agent") and item.is_dir():
            continue  # both written below, from allow-lists
        if item.is_dir():
            shutil.copytree(item, dst_run / item.name)
        else:
            shutil.copy2(item, dst_run / item.name)

    trajectory = src_run / "agent" / AGENT_KEEP
    if trajectory.is_file():
        (dst_run / "agent").mkdir(parents=True, exist_ok=True)
        shutil.copy2(trajectory, dst_run / "agent" / AGENT_KEEP)
    else:
        logger.warning("%s: no agent/%s in the bundle", src_run.name, AGENT_KEEP)

    verifier_dst = dst_run / "verifier"
    verifier_dst.mkdir(parents=True, exist_ok=True)

    ctrf = src_run / "verifier" / "ctrf.json"
    if ctrf.is_file():
        shutil.copy2(ctrf, verifier_dst / "ctrf.json")
    else:
        logger.warning("%s: no verifier/ctrf.json in the bundle", src_run.name)

    if report is None:
        logger.warning(
            "%s: no report.json -- writing no score.json. The run was not judged.",
            src_run.name,
        )
        return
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


def build_bundle(bundle: Path, deliverables_root: Path, *, force: bool = False) -> bool:
    """Build one bundle's deliverable. Returns True when it wrote something."""
    if layout.job_file(bundle, "pass_summary.json") is None:
        logger.info("%s: skip, not finalized (no pass_summary.json)", bundle.name)
        return False

    # Every model that has run this task, not just one. A bundle measured by
    # two cohorts holds two trajectory/<model>/ subtrees, and layout.model_dir()
    # returns a single one -- shipping that would silently drop a whole cohort
    # from the deliverable while still reporting success.
    model_dirs = layout.model_dirs(bundle)
    if not model_dirs:
        logger.info("%s: skip, no trajectory/<model>/ directory", bundle.name)
        return False

    target = deliverables_root / bundle.name
    if not force and _newest_mtime(target) >= _newest_mtime(bundle):
        logger.info("%s: up to date", bundle.name)
        return False

    # Rebuilt from scratch rather than merged: a stale run left behind by an
    # earlier build would otherwise sit in the deliverable forever, and every
    # byte here is derived from the bundle, so nothing original is at risk.
    if target.exists():
        shutil.rmtree(target)

    n_runs, built_models = 0, []
    for model_dir in model_dirs:
        dst_model = target / "trajectory" / model_dir.name
        dst_model.mkdir(parents=True)

        # Built from the model directory outwards, which is why the bundle's
        # top-level logs/ never appears here: it simply is not on this path.
        for item in sorted(model_dir.iterdir()):
            if layout.is_run_dir(item):
                _copy_run(item, dst_model / item.name)
            elif item.is_file():
                shutil.copy2(item, dst_model / item.name)

        runs = len(layout.list_run_dirs(dst_model))
        n_runs += runs
        built_models.append(f"{model_dir.name}={runs}")

    logger.info("%s: built %d run(s) across %d model(s) [%s] -> %s",
                bundle.name, n_runs, len(model_dirs), ", ".join(built_models), target)
    return True


def build_all(jobs_root: Path, deliverables_root: Path, *, force: bool = False) -> int:
    """Build every finalized bundle under *jobs_root*. Returns the count built."""
    if not jobs_root.is_dir():
        logger.error("not a directory: %s", jobs_root)
        return 0
    built = 0
    for bundle in sorted(p for p in jobs_root.iterdir() if p.is_dir()):
        if bundle.name in layout.RESERVED_DIRS:
            continue  # _archive holds superseded batches, not deliverables
        if build_bundle(bundle, deliverables_root, force=force):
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
    parser.add_argument("--force", action="store_true", help="Rebuild even if up to date")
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
    deliverables_root = args.out or (jobs_root.parent / DELIVERABLES_DIRNAME)
    deliverables_root.mkdir(parents=True, exist_ok=True)

    if is_bundle:
        built = 1 if build_bundle(path, deliverables_root, force=args.force) else 0
    else:
        built = build_all(path, deliverables_root, force=args.force)

    if not args.quiet:
        print(f"[build_deliverables] {built} deliverable(s) written to {deliverables_root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
