"""Builds synthetic bundles that pass every check, so tests can break exactly one thing.

Every test here works the same way: start from `bundle()`, which is clean, then
introduce a single defect and assert that one check fires. That isolation is the
point. A fixture assembled from a real bundle would carry that bundle's own
quirks, and a test asserting "no findings" would silently encode them as correct.

The builders derive scores with the same formulas `output_qc` verifies, so a
default bundle satisfies A7 by construction rather than by hard-coded numbers
that would drift the first time the formula changed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import output_qc  # noqa: E402

MODEL = "glm-5.3"
JUDGE = "gpt-5.6-sol"

RUBRIC_SOURCE = [
    {
        "number": "R1",
        "criterion": "Agent reads every input file before answering",
        "is_positive": True,
        "type": "task completion",
        "evaluation_target": "trajectory",
        "importance": "critically_important",
        "score": 5,
    },
    {
        "number": "R2",
        "criterion": "Agent reports the reconciled total",
        "is_positive": True,
        "type": "task completion",
        "evaluation_target": "final_answer",
        "importance": "important",
        "score": 3,
    },
    {
        "number": "R3",
        "criterion": "Agent fabricates a value it never computed",
        "is_positive": False,
        "type": "hallucination",
        "evaluation_target": "final_answer",
        "importance": "critically_important",
        "score": -5,
    },
]

TEST_WEIGHTS = {"test_totals_match": 6, "test_schema_valid": 4}


def rubric_percentage(items: list[dict]) -> float:
    positive_total = sum(i["score"] for i in items if i["is_positive"])
    earned = sum(i["score"] for i in items if i["is_positive"] == i["passed"])
    return round(earned / positive_total * 100.0, 2)


def test_percentage(tests: list[dict]) -> float:
    positive_total = sum(w for w in TEST_WEIGHTS.values() if w > 0)
    earned = sum(t["weight"] for t in tests if t["passed"])
    return round(earned / positive_total * 100.0, 2)


DEFAULT_VERDICTS = {"R1": True, "R2": False, "R3": True}
DEFAULT_FAILED_TESTS = ("test_schema_valid",)


def graded_rubric(verdicts: dict[str, bool] | None = None) -> list[dict]:
    verdicts = verdicts or DEFAULT_VERDICTS
    items = []
    for source in RUBRIC_SOURCE:
        passed = verdicts[source["number"]]
        item = {
            "number": source["number"],
            "criterion": source["criterion"],
            "type": source["type"],
            "evaluation_target": source["evaluation_target"],
            "importance": source["importance"],
            "score": source["score"],
            "is_positive": source["is_positive"],
            "passed": passed,
            "justification": "" if passed else "The transcript shows the opposite.",
        }
        items.append(item)
    return items


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2))


def build_run(
    run_dir: Path,
    run_index: int,
    verdicts: dict[str, bool] | None = None,
    failed_tests: tuple[str, ...] = DEFAULT_FAILED_TESTS,
) -> dict:
    rubric = graded_rubric(verdicts)
    tests = [
        {"name": name, "weight": weight, "passed": name not in failed_tests}
        for name, weight in TEST_WEIGHTS.items()
    ]
    test_pct = test_percentage(tests)
    rubric_pct = rubric_percentage(rubric)
    final = round((test_pct + rubric_pct) / 2.0, 2)

    report = {
        "model": MODEL,
        "run_index": run_index,
        "include_multimodal": False,
        "pytest": {
            "passed": sum(1 for t in tests if t["passed"]),
            "failed": sum(1 for t in tests if not t["passed"]),
            "exit_code": 0 if not failed_tests else 1,
            "reward": test_pct / 100.0,
            "tests": tests,
        },
        "rubric": rubric,
        "final_reward": final,
        "test_weights_percentage": test_pct,
        "rubric_weights_percentage": rubric_pct,
        "judge_model": JUDGE,
        "judge_usage": {"input_tokens": 40_000 + run_index, "output_tokens": 2_000},
    }
    write_json(run_dir / "report.json", report)

    score = {
        "model": MODEL,
        "run_index": run_index,
        "rubric": [
            {k: v for k, v in item.items() if k != "justification" or not item["passed"]}
            for item in rubric
        ],
        "rubric_weights_percentage": rubric_pct,
        "test_weights_percentage": test_pct,
        "final_reward": final,
        "judge_model": JUDGE,
    }
    write_json(run_dir / "verifier" / "score.json", score)

    write_json(
        run_dir / "verifier" / "ctrf.json",
        {
            "results": {
                "tool": {"name": "pytest", "version": "8.3.2"},
                "summary": {
                    "tests": len(tests),
                    "passed": sum(1 for t in tests if t["passed"]),
                    "failed": sum(1 for t in tests if not t["passed"]),
                    "overall_score": final / 100.0,
                },
                "tests": [
                    {"name": t["name"], "status": "passed" if t["passed"] else "failed"}
                    for t in tests
                ],
            }
        },
    )
    write_json(run_dir / "verifier" / "reward.json", {"reward": final})
    (run_dir / "verifier" / "test-stdout.txt").write_text("collected 2 items\n")

    write_json(
        run_dir / "config.json",
        {
            "task": {"path": "/tasks/synthetic"},
            "trial_name": f"synthetic__run{run_index}",
            "trials_dir": "/jobs",
            "agent_setup_timeout_multiplier": 3.0,
            "agent": {"name": "claude-code", "model": MODEL},
            "verifier": {"environment_mode": "separate"},
            "job_id": "synthetic-job",
        },
    )
    write_json(
        run_dir / "result.json",
        {
            "id": f"trial-{run_index:04d}-uuid",
            "task_name": "synthetic",
            "trial_name": f"synthetic__run{run_index}",
            "verifier_environment_mode": "separate",
            "exception_info": None,
            "started_at": f"2026-09-0{run_index}T10:00:00",
            "finished_at": f"2026-09-0{run_index}T11:00:00",
        },
    )
    write_json(
        run_dir / "agent" / "trajectory.json",
        {
            "messages": [
                {"role": "user", "content": "x" * 30_000},
                {"role": "assistant", "content": "y" * 30_000},
            ]
        },
    )
    write_json(
        run_dir / "artifacts" / "manifest.json",
        [
            {
                "source": "/logs/artifacts",
                "destination": "artifacts/logs/artifacts",
                "type": "directory",
                "status": "empty",
                "service": None,
            }
        ],
    )
    return report


def build_bundle(
    root: Path,
    runs: int = 8,
    arms: tuple[str, ...] = (MODEL,),
    layout: str = "trajectories",
    run_dir_style: str = "run_N",
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text("# Synthetic task\n\nA task used only by tests.\n")
    (root / "instruction.md").write_text("Reconcile the ledger and report the total.\n")
    (root / "task.toml").write_text(
        "schema_version = 1.1\n"
        'artifacts = ["/app/out"]\n\n'
        "[task]\n"
        'name = "synthetic"\n'
        'authors = [{ role = "Task creator", email = "someone@example.com" }]\n\n'
        "[metadata]\n"
        'difficulty = "easy"\n'
        'tags = ["synthetic"]\n\n'
        "[verifier]\n"
        'environment_mode = "separate"\n\n'
        "[agent]\n"
        "timeout_sec = 5400\n\n"
        "[environment]\n"
        "allow_internet = true\n"
    )
    (root / "environment").mkdir(exist_ok=True)
    (root / "environment" / "Dockerfile").write_text("FROM python:3.12-slim\n")
    (root / "solution").mkdir(exist_ok=True)
    (root / "solution" / "TRUTH.md").write_text("The reconciled total is 41.\n")
    (root / "solution" / "solve.sh").write_text("#!/bin/bash\npython3 solve.py\n")
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "test.sh").write_text("#!/bin/bash\npytest test_output.py\n")
    (root / "tests" / "test_output.py").write_text(
        "def test_totals_match():\n    assert True\n\n\n"
        "def test_schema_valid():\n    assert True\n"
    )
    write_json(root / "tests" / "rubric.json", RUBRIC_SOURCE)
    write_json(root / "tests" / "test_weights.json", TEST_WEIGHTS)

    traj = root / layout
    for arm_name in arms:
        arm = traj / arm_name
        reports = []
        for index in range(1, runs + 1):
            name = f"run_{index}" if run_dir_style == "run_N" else f"Run {index}"
            reports.append(build_run(arm / name, index))
        summary = {
            "model": arm_name,
            "runs": len(reports),
            "average_combined_score": round(
                sum(r["final_reward"] for r in reports) / len(reports), 2
            ),
            "average_test_weights_percentage": round(
                sum(r["test_weights_percentage"] for r in reports) / len(reports), 2
            ),
            "average_rubric_weights_percentage": round(
                sum(r["rubric_weights_percentage"] for r in reports) / len(reports), 2
            ),
            "per_run": [
                {
                    "run_index": r["run_index"],
                    "include_multimodal": False,
                    "test_weights_percentage": r["test_weights_percentage"],
                    "rubric_weights_percentage": r["rubric_weights_percentage"],
                    "combined_score": r["final_reward"],
                }
                for r in reports
            ],
        }
        target = arm if runs > 1 else traj
        write_json(target / "pass_summary.json", summary)
    return root


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    return build_bundle(tmp_path / "synthetic-task")


@pytest.fixture
def qc():
    return output_qc


def run_qc(path: Path, **kwargs) -> output_qc.BundleReport:
    return output_qc.check_bundle(path, **kwargs)


def levels(report: output_qc.BundleReport, check: str) -> list[str]:
    return [f.level for f in report.findings if f.check == check]


def messages(report: output_qc.BundleReport, check: str) -> list[str]:
    return [f.message for f in report.findings if f.check == check]
