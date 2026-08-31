#!/usr/bin/env python3
"""Upgrade deliverables written by the old builder to the current shape.

The previous builder produced a *filtered copy of the run directory*: no
``data/``, no ``QC_Report.md``, ``pass_summary.json`` stranded at the model
level, harness bookkeeping left in, and ``report.json`` /
``verifier/reward.json`` / ``verifier/test-stdout.txt`` deleted outright. Those
bundles cannot simply be rebuilt, because for most of them the run directory
they came from no longer exists anywhere -- the legacy deliverable *is* the last
copy of the run.

So this rebuilds the missing files from the evidence that did survive, and
invents nothing:

  * ``report.json``'s ``pytest`` block is reconstructed from ``verifier/ctrf.json``
    (per-test pass/fail) joined to the authored ``tests/test_weights.json``
    (per-test weight). Both are originals, so the block is exact.
  * ``verifier/reward.json`` is ``ctrf.json``'s own ``weighted_percentage``.
  * ``verifier/test-stdout.txt`` is regenerated from the same join. The grader's
    format is deterministic, so every ``[PASS]``/``[FAIL]`` line and the
    ``[grade]`` footer come back byte-for-byte. The ``AssertionError`` detail
    that followed a failing line does *not*: CTRF never recorded it. Those lines
    are the one thing lost, and they are omitted rather than guessed at.

One inconsistency has to be resolved rather than copied forward. The harness
judges twice -- a blind pass and a final pass -- and the old builder mixed them:
it took ``score.json`` from the final pass but the model-level
``pass_summary.json`` from the blind one, so a bundle disagreed with itself
about its own rubric score. The rubric *array* that ships in the bundle is the
final pass's, so the final pass wins and the summary is regenerated from it.
The blind figures are reported, not silently dropped.

The test side needs no such choice: ``ctrf.json``'s weighted percentage and the
summary's test percentage already agree, because tests do not depend on which
judging pass ran.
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
from build_deliverables import (  # noqa: E402
    AGENT_KEEP,
    DATA_DIRNAME,
    PASS_SUMMARY_NAME,
    QC_REPORT_NAME,
    SCORE_NAME,
    SOURCE_REPORT_NAME,
    TRAJECTORY_USAGE_NAME,
    _copy_artifacts,
    _ship,
    build_score,
    find_task_input,
)

logger = logging.getLogger("migrate_legacy_deliverables")

CTRF_NAME = "ctrf.json"
REWARD_NAME = "reward.json"
TEST_STDOUT_NAME = "test-stdout.txt"
WEIGHTS_RELPATH = ("tests", "test_weights.json")

#: Carried across from the legacy run untouched -- these the old builder kept.
RUN_COPY = ("config.json", "result.json")

#: Suffix for the pre-migration copy kept beside the migrated tree.
BACKUP_SUFFIX = ".pre-migration"


def load_weights(task_input: Path) -> dict[str, float]:
    """The authored per-test weights, which the run output never carries."""
    path = task_input.joinpath(*WEIGHTS_RELPATH)
    if not path.is_file():
        return {}
    weights = json.loads(path.read_text())
    return {name: float(value) for name, value in weights.items()}


def ctrf_status(ctrf: dict[str, Any]) -> dict[str, str]:
    """Per-test status out of a CTRF document."""
    return {test["name"]: test["status"] for test in ctrf["results"]["tests"]}


def ordered_names(weights: dict[str, float], status: dict[str, str]) -> list[str]:
    """Test order as the grader emitted it: the weights file's own key order.

    A test in CTRF but absent from the weights file is still reported, at the end
    and at weight zero, so a mismatch is visible in the output rather than
    dropped from it.
    """
    known = [name for name in weights if name in status]
    extra = [name for name in status if name not in weights]
    if extra:
        logger.warning(
            "tests missing from test_weights.json: %s", ", ".join(sorted(extra))
        )
    return known + extra


def grade(
    weights: dict[str, float], status: dict[str, str]
) -> tuple[float, float, float]:
    """The grader's arithmetic: earned weight, positive total, and their ratio.

    Only positive weights form the denominator; a negative test contributes to
    the numerator solely when it fires.
    """
    earned = sum(
        weights.get(name, 0.0) for name, state in status.items() if state == "passed"
    )
    positive_total = sum(value for value in weights.values() if value > 0)
    reward = earned / positive_total if positive_total else 0.0
    return earned, positive_total, reward


def build_pytest_block(
    ctrf: dict[str, Any], weights: dict[str, float], status: dict[str, str]
) -> dict[str, Any]:
    """report.json's ``pytest`` block, rebuilt from CTRF joined to the weights."""
    summary = ctrf["results"]["summary"]
    failed = int(summary["failed"])
    return {
        "passed": int(summary["passed"]),
        "failed": failed,
        "exit_code": 1 if failed else 0,
        "reward": summary["overall_score"],
        "tests": [
            {
                "name": name,
                "weight": weights.get(name, 0.0),
                "passed": status[name] == "passed",
            }
            for name in ordered_names(weights, status)
        ],
    }


def build_test_stdout(weights: dict[str, float], status: dict[str, str]) -> str:
    """The grader's stdout, minus the assertion text CTRF never kept."""
    lines = [
        f"[{'PASS' if status[name] == 'passed' else 'FAIL'}] {name} "
        f"(weight {weights.get(name, 0.0):+g})"
        for name in ordered_names(weights, status)
    ]
    earned, positive_total, reward = grade(weights, status)
    lines.append(
        f"[grade] raw={earned:+g}  positive_total={positive_total:g}  reward={reward:+.6f}"
    )
    return "\n".join(lines) + "\n"


def build_run_report(
    score: dict[str, Any],
    ctrf: dict[str, Any],
    weights: dict[str, float],
    *,
    include_multimodal: bool,
) -> dict[str, Any]:
    """A run's report.json, rebuilt around the rubric the bundle actually ships.

    ``final_reward`` is the mean of the two percentages, which is how the harness
    combines them everywhere else in the bundle.
    """
    status = ctrf_status(ctrf)
    test_pct = round(float(ctrf["results"]["summary"]["weighted_percentage"]), 2)
    rubric_pct = float(score["rubric_weights_percentage"])
    return {
        "model": score["model"],
        "run_index": score["run_index"],
        "include_multimodal": include_multimodal,
        "pytest": build_pytest_block(ctrf, weights, status),
        "rubric": score["rubric"],
        "final_reward": round((test_pct + rubric_pct) / 2, 2),
        "test_weights_percentage": test_pct,
        "rubric_weights_percentage": rubric_pct,
    }


def build_pass_summary(model: str, reports: list[dict[str, Any]]) -> dict[str, Any]:
    """A pass summary that agrees with the reports beside it."""

    def mean(key: str) -> float:
        return round(sum(float(report[key]) for report in reports) / len(reports), 2)

    return {
        "model": model,
        "runs": len(reports),
        "average_combined_score": mean("final_reward"),
        "average_test_weights_percentage": mean("test_weights_percentage"),
        "average_rubric_weights_percentage": mean("rubric_weights_percentage"),
        "per_run": [
            {
                "run_index": report["run_index"],
                "include_multimodal": report["include_multimodal"],
                "test_weights_percentage": report["test_weights_percentage"],
                "rubric_weights_percentage": report["rubric_weights_percentage"],
                "combined_score": report["final_reward"],
            }
            for report in reports
        ],
    }


def find_qc_report(task_id: str, qc_roots: list[Path]) -> Path | None:
    """Locate a QC report for *task_id*, which Tasks_INPUT does not carry."""
    for root in qc_roots:
        if not root.is_dir():
            continue
        for candidate in sorted(root.glob(f"**/{task_id}/{QC_REPORT_NAME}")):
            if candidate.is_file():
                return candidate
    return None


def copy_authored_data(task_input: Path, target: Path) -> None:
    """Nest the flat authored task under ``data/``."""
    data_dst = target / DATA_DIRNAME
    data_dst.mkdir(parents=True, exist_ok=True)
    for item in sorted(task_input.iterdir()):
        if item.name == QC_REPORT_NAME:
            shutil.copy2(item, target / QC_REPORT_NAME)
        elif item.is_dir():
            shutil.copytree(item, data_dst / item.name, dirs_exist_ok=True)
        else:
            shutil.copy2(item, data_dst / item.name)


def migrate_run(
    src_run: Path,
    dst_run: Path,
    weights: dict[str, float],
    *,
    usage: Path | None,
    include_multimodal: bool,
) -> dict[str, Any] | None:
    """Rebuild one ``Run <N>/`` in the current shape. Returns its report."""
    src_verifier = src_run / "verifier"
    ctrf_path = src_verifier / CTRF_NAME
    score_path = src_verifier / SCORE_NAME
    if not ctrf_path.is_file() or not score_path.is_file():
        logger.warning("%s: no ctrf.json/score.json -- run skipped", src_run)
        return None

    ctrf = json.loads(ctrf_path.read_text())
    legacy_score = json.loads(score_path.read_text())
    report = build_run_report(
        legacy_score, ctrf, weights, include_multimodal=include_multimodal
    )

    dst_run.mkdir(parents=True, exist_ok=True)
    for name in RUN_COPY:
        source = src_run / name
        if source.is_file():
            shutil.copy2(source, dst_run / name)

    agent_src = src_run / "agent" / AGENT_KEEP
    if agent_src.is_file():
        _ship(agent_src, dst_run / "agent", AGENT_KEEP)

    artifacts_src = src_run / "artifacts"
    if artifacts_src.is_dir():
        _copy_artifacts(artifacts_src, dst_run / "artifacts")

    (dst_run / SOURCE_REPORT_NAME).write_text(json.dumps(report, indent=2) + "\n")

    dst_verifier = dst_run / "verifier"
    _ship(ctrf_path, dst_verifier, CTRF_NAME)
    score = build_score({**report, "judge_model": legacy_score.get("judge_model")})
    (dst_verifier / SCORE_NAME).write_text(json.dumps(score, indent=2) + "\n")
    reward = {"reward": ctrf["results"]["summary"]["weighted_percentage"]}
    (dst_verifier / REWARD_NAME).write_text(json.dumps(reward, indent=2) + "\n")
    status = ctrf_status(ctrf)
    (dst_verifier / TEST_STDOUT_NAME).write_text(build_test_stdout(weights, status))
    if usage is not None and usage.is_file():
        _ship(usage, dst_verifier, TRAJECTORY_USAGE_NAME)

    return report


def migrate_bundle(
    bundle: Path,
    target: Path,
    *,
    tasks_input_root: Path | None,
    qc_roots: list[Path],
) -> bool:
    """Rebuild one legacy deliverable into *target*."""
    task_id = bundle.name
    model_dir = layout.model_dir(bundle)
    if model_dir is None:
        logger.warning("%s: no model directory -- skipped", task_id)
        return False

    task_input = find_task_input(task_id, tasks_input_root)
    if task_input is None:
        logger.warning("%s: not found under Tasks_INPUT -- no data/ to ship", task_id)
        weights: dict[str, float] = {}
    else:
        weights = load_weights(task_input)
        if not weights:
            logger.warning(
                "%s: no tests/test_weights.json -- weights unavailable", task_id
            )

    legacy_summary = layout.read_json(model_dir / PASS_SUMMARY_NAME) or {}
    multimodal = {
        run.get("run_index"): bool(run.get("include_multimodal", False))
        for run in legacy_summary.get("per_run", [])
    }

    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)

    if task_input is not None:
        copy_authored_data(task_input, target)
    qc_report = find_qc_report(task_id, qc_roots)
    if qc_report is not None:
        shutil.copy2(qc_report, target / QC_REPORT_NAME)
    elif not (target / QC_REPORT_NAME).is_file():
        logger.warning(
            "%s: no %s found -- shipped without one", task_id, QC_REPORT_NAME
        )

    usage = model_dir / TRAJECTORY_USAGE_NAME
    dst_model = target / "trajectory" / model_dir.name
    reports: list[dict[str, Any]] = []
    for src_run in layout.list_run_dirs(model_dir):
        run_index = layout.run_number(src_run)
        report = migrate_run(
            src_run,
            dst_model / src_run.name,
            weights,
            usage=usage if usage.is_file() else None,
            include_multimodal=multimodal.get(run_index, False),
        )
        if report is not None:
            reports.append(report)

    if not reports:
        logger.warning("%s: no run could be rebuilt", task_id)
        return False

    summary = build_pass_summary(legacy_summary.get("model", model_dir.name), reports)
    (target / "trajectory" / PASS_SUMMARY_NAME).write_text(
        json.dumps(summary, indent=2) + "\n"
    )

    blind = legacy_summary.get("average_rubric_weights_percentage")
    if (
        blind is not None
        and abs(float(blind) - summary["average_rubric_weights_percentage"]) > 0.01
    ):
        logger.info(
            "%s: rubric %.2f from the final judging pass supersedes the blind pass's %.2f",
            task_id,
            summary["average_rubric_weights_percentage"],
            float(blind),
        )
    return True


def migrate_all(
    root: Path,
    *,
    tasks_input_root: Path | None,
    qc_roots: list[Path],
    backup: bool = True,
) -> int:
    """Migrate every bundle under *root*, in place, keeping a copy of the original."""
    bundles = sorted(
        p for p in root.iterdir() if p.is_dir() and (p / "trajectory").is_dir()
    )
    if not bundles:
        logger.warning("no legacy bundles under %s", root)
        return 0

    staging = root.with_name(root.name + ".migrating")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    migrated = 0
    for bundle in bundles:
        if migrate_bundle(
            bundle,
            staging / bundle.name,
            tasks_input_root=tasks_input_root,
            qc_roots=qc_roots,
        ):
            migrated += 1
            logger.info("migrated %s", bundle.name)

    if migrated != len(bundles):
        logger.error(
            "only %d of %d bundles rebuilt -- %s left untouched",
            migrated,
            len(bundles),
            root,
        )
        return migrated

    if backup:
        backup_dir = root.with_name(root.name + BACKUP_SUFFIX)
        if backup_dir.exists():
            shutil.rmtree(backup_dir)
        root.rename(backup_dir)
        logger.info("original kept at %s", backup_dir)
    else:
        shutil.rmtree(root)
    staging.rename(root)
    return migrated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Upgrade deliverables written by the old builder to the current shape."
    )
    parser.add_argument(
        "root", type=Path, help="directory of legacy deliverable bundles"
    )
    parser.add_argument(
        "-t",
        "--tasks-input",
        type=Path,
        default=None,
        help="Tasks_INPUT root supplying data/ (default: <harness>/Tasks_INPUT)",
    )
    parser.add_argument(
        "-q",
        "--qc-root",
        type=Path,
        action="append",
        default=[],
        help="directory searched for <task-id>/QC_Report.md; repeatable",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="do not keep the pre-migration copy",
    )
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="%(levelname)s %(message)s",
    )

    root = args.root.resolve()
    if not root.is_dir():
        parser.error(f"not a directory: {root}")

    tasks_input = args.tasks_input
    if tasks_input is None:
        harness = Path(__file__).resolve().parent.parent
        tasks_input = harness / "Tasks_INPUT"

    migrated = migrate_all(
        root,
        tasks_input_root=tasks_input,
        qc_roots=[p.resolve() for p in args.qc_root],
        backup=not args.no_backup,
    )
    logger.info("migrated %d bundle(s)", migrated)
    return 0 if migrated else 1


if __name__ == "__main__":
    raise SystemExit(main())
