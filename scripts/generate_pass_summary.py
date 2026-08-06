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

logger = logging.getLogger("generate_pass_summary")


def _load_reports(jobs_dir: Path) -> list[tuple[Path, dict]]:
    reports: list[tuple[Path, dict]] = []
    for trial in sorted(jobs_dir.iterdir()):
        if not trial.is_dir():
            continue
        report_path = trial / "report.json"
        if not report_path.exists():
            continue
        try:
            reports.append((trial, json.loads(report_path.read_text())))
        except Exception as e:  # noqa: BLE001
            logger.warning("%s: could not parse report.json: %s", trial.name, e)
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
        combined = round((test_pct + rubric_pct) / 2.0, 2)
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
