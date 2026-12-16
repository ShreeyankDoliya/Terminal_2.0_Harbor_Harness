#!/usr/bin/env python3
"""Aggregate per-trial report.json files into a job-level pass_summary.json.

Output schema matches
``Alejandro_Rios_01_GPT_5_6_Input/trajectories/GPT 5.6/pass_summary.json``:
model, runs, average_combined_score, average_test_weights_percentage,
average_rubric_weights_percentage, per_run[].
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Final

logger = logging.getLogger("generate_pass_summary")
TEST_WEIGHT: Final = 0.9
JUDGE_WEIGHT: Final = 0.1


def _load_reports(jobs_dir: Path) -> list[tuple[Path, dict]]:
    reports: list[tuple[Path, dict]] = []
    seen: set[Path] = set()

    def _consume(trial: Path) -> None:
        report_path = trial / "report.json"
        if not report_path.is_file():
            return
        resolved = report_path.resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        try:
            reports.append((trial, json.loads(report_path.read_text(encoding="utf-8"))))
        except Exception as e:  # noqa: BLE001
            logger.warning("%s: could not parse report.json: %s", trial.name, e)

    for trial in sorted(jobs_dir.iterdir()):
        if trial.is_dir() and trial.name not in {"trajectory", "logs", ".sources"}:
            _consume(trial)

    trajectory = jobs_dir / "trajectory"
    if trajectory.is_dir():
        for trial in sorted(trajectory.iterdir()):
            if not trial.is_dir():
                continue
            # trajectory/Run <N>/ (older bundles) and the model directory that
            # now holds them, trajectory/<model>/Run <N>/. _consume() ignores
            # anything without a report.json, so both are safe to walk.
            _consume(trial)
            for nested in sorted(trial.iterdir()):
                if nested.is_dir():
                    _consume(nested)

    reports.sort(key=lambda pair: pair[1].get("run_index") or 0)
    return reports


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jobs_dir", type=Path)
    parser.add_argument("--model", help="Override model label (default: from first report)")
    parser.add_argument("--quiet", "-q", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="[generate_pass_summary] %(message)s",
    )

    jobs_dir: Path = args.jobs_dir.resolve()
    if not jobs_dir.is_dir():
        logger.error("not a directory: %s", jobs_dir)
        return 2

    reports = _load_reports(jobs_dir)
    if not reports:
        logger.warning("no report.json files found under %s; run judge_trajectory.py first", jobs_dir)
        return 0

    model = args.model or reports[0][1].get("model", "unknown")

    per_run: list[dict] = []
    for _, r in reports:
        test_pct = float(r.get("test_weights_percentage", 0.0))
        rubric_pct = float(r.get("rubric_weights_percentage", 0.0))
        combined = round(TEST_WEIGHT * test_pct + JUDGE_WEIGHT * rubric_pct, 2)
        per_run.append(
            {
                "run_index": r.get("run_index"),
                "include_multimodal": r.get("include_multimodal", False),
                "test_weights_percentage": test_pct,
                "rubric_weights_percentage": rubric_pct,
                "combined_score": combined,
            }
        )

    n = len(per_run)
    avg_test = round(sum(x["test_weights_percentage"] for x in per_run) / n, 2)
    avg_rubric = round(sum(x["rubric_weights_percentage"] for x in per_run) / n, 2)
    avg_combined = round(sum(x["combined_score"] for x in per_run) / n, 2)

    summary = {
        "model": model,
        "runs": n,
        "average_combined_score": avg_combined,
        "average_test_weights_percentage": avg_test,
        "average_rubric_weights_percentage": avg_rubric,
        "per_run": per_run,
    }

    out_path = jobs_dir / "pass_summary.json"
    out_path.write_text(json.dumps(summary, indent=2) + "\n")
    logger.info(
        "wrote %s | runs=%d avg_test=%.2f%% avg_rubric=%.2f%% avg_combined=%.2f",
        out_path,
        n,
        avg_test,
        avg_rubric,
        avg_combined,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
