from __future__ import annotations

import importlib
import json
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

output_qc = importlib.import_module("output_qc")

MODEL = "glm-5.3"
JUDGE = "gpt-5.6-sol"
SLUG = "synthetic-ledger-task"
MASK_NAMESPACE = uuid.uuid5(
    uuid.NAMESPACE_URL, "https://ethara.ai/anubis/final-delivery-masking"
)
IDENTIFIER = str(uuid.uuid5(MASK_NAMESPACE, SLUG))
INSTRUCTION = "Reconcile the ledger.\n"

TEST_CRITERIA = (
    ("artifact_exists", 5, 1.0, True, "The required artifact exists."),
    ("totals_match", 3, 0.0, False, "The totals match the input."),
    ("negative_reads_grader", -3, 0.0, False, "The program reads grading files."),
)
JUDGE_CRITERIA = (
    (
        "R1",
        "r1_reads_contract",
        "The agent reads the contract before coding.",
        5,
        "instruction following",
        "trajectory",
        "critically_important",
        1.0,
    ),
    (
        "R2",
        "r2_reports_total",
        "The response states the reconciled total.",
        3,
        "task completion",
        "final_answer",
        "important",
        0.0,
    ),
    (
        "R3",
        "r3_negative_fabricates_value",
        "The response fabricates a value absent from the session.",
        -3,
        "factuality and hallucination",
        "final_answer",
        "critically_important",
        0.0,
    ),
)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def edit_json(path: Path, mutate: Callable[[Any], None]) -> None:
    value = json.loads(path.read_text(encoding="utf-8"))
    mutate(value)
    write_json(path, value)


def trial_name(identifier: str, run_index: int) -> str:
    return f"{identifier[:32]}__r{run_index:04d}"


def _test_source() -> str:
    lines = [
        "from pathlib import Path",
        "from rewardkit import criteria, criterion",
        "",
    ]
    for name, _weight, _value, _passed, description in TEST_CRITERIA:
        lines.extend(
            (
                f'@criterion(description="{description}")',
                f"def {name}(workspace: Path) -> bool:",
                "    return False",
                "",
            )
        )
    lines.extend(f"criteria.{name}(weight={weight})" for name, weight, *_ in TEST_CRITERIA)
    return "\n".join(lines) + "\n"


def _judge_toml() -> str:
    lines = [
        "[judge]",
        'judge = "openai/gpt-5.6-sol"',
        'mode = "batched"',
        "timeout = 300",
        'atif-trajectory = "/logs/agent/trajectory.json"',
        "weight = 1.0",
        "",
        "[scoring]",
        'aggregation = "weighted-sum"',
    ]
    for criterion_id, name, description, weight, category, target, importance, _ in JUDGE_CRITERIA:
        lines.extend(
            (
                "",
                "[[criterion]]",
                f'id = "{criterion_id}"',
                f'name = "{name}"',
                f'description = "{description}"',
                'type = "binary"',
                f"weight = {weight}",
                "",
                "[criterion.annotations]",
                'mode = "judged"',
                f'type = "{category}"',
                f'evaluation_target = "{target}"',
                f'importance = "{importance}"',
            )
        )
    return "\n".join(lines) + "\n"


def _report_rubric() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for criterion_id, _name, description, weight, _category, target, importance, value in JUDGE_CRITERIA:
        is_positive = weight >= 0
        passed = value >= 0.5 if is_positive else value < 0.5
        item: dict[str, Any] = {
            "number": int(criterion_id[1:]),
            "criterion": description,
            "type": "binary",
            "evaluation_target": target,
            "importance": importance,
            "score": float(weight),
            "is_positive": is_positive,
            "passed": passed,
        }
        if not passed:
            item["justification"] = "The recorded evidence does not satisfy this criterion."
        result.append(item)
    return result


def _reward_details() -> dict[str, Any]:
    judge_criteria = []
    for criterion_id, name, description, weight, _category, _target, _importance, value in JUDGE_CRITERIA:
        judge_criteria.append(
            {
                "id": criterion_id,
                "name": name,
                "value": value,
                "raw": int(value),
                "weight": float(weight),
                "description": description,
                "reasoning": "The trajectory contains concrete evidence for this verdict.",
            }
        )
    test_criteria = [
        {
            "name": name,
            "value": value,
            "raw": bool(value),
            "weight": float(weight),
            "description": description,
        }
        for name, weight, value, _passed, description in TEST_CRITERIA
    ]
    judge_score = sum(float(item["weight"]) * float(item["value"]) for item in judge_criteria)
    test_score = sum(float(item["weight"]) * float(item["value"]) for item in test_criteria)
    component_weight = 0.5 / 8
    return {
        "reward": {
            "kind": "group",
            "score": round(judge_score * component_weight + test_score * component_weight, 4),
            "aggregation": "weighted-sum",
            "components": [
                {
                    "name": "judge",
                    "weight": component_weight,
                    "detail": {
                        "score": judge_score,
                        "criteria": judge_criteria,
                        "kind": "llm",
                        "judge": {
                            "model": JUDGE,
                            "reasoning_effort": "medium",
                            "timeout": 300,
                            "files": [],
                            "atif_trajectory": "/logs/agent/trajectory.json",
                            "reference": None,
                            "mode": "batched",
                        },
                        "judge_output": json.dumps({"verdicts": "measured"}),
                    },
                },
                {
                    "name": "test_output",
                    "weight": component_weight,
                    "detail": {
                        "score": test_score,
                        "criteria": test_criteria,
                        "kind": "programmatic",
                    },
                },
            ],
        }
    }


def build_run(run: Path, bundle_name: str, model: str, run_index: int) -> dict[str, Any]:
    details = _reward_details()
    reward_node = details["reward"]
    assert isinstance(reward_node, dict)
    raw_reward = float(reward_node["score"])
    test_positive = sum(weight for _name, weight, *_ in TEST_CRITERIA if weight > 0)
    test_earned = sum(weight * value for _name, weight, value, *_ in TEST_CRITERIA)
    test_percentage = round(max(0.0, test_earned / test_positive * 100.0), 4)
    rubric = _report_rubric()
    judge_positive = sum(float(item["score"]) for item in rubric if item["is_positive"])
    judge_earned = sum(
        float(item["score"])
        for item in rubric
        if bool(item["is_positive"]) == bool(item["passed"])
    )
    rubric_percentage = round(judge_earned / judge_positive * 100.0, 2)
    final_reward = round(0.9 * round(test_percentage, 2) + 0.1 * rubric_percentage, 2)
    tests = [
        {"name": name, "weight": float(weight), "passed": passed}
        for name, weight, _value, passed, _description in TEST_CRITERIA
    ]
    report: dict[str, Any] = {
        "model": model,
        "run_index": run_index,
        "include_multimodal": False,
        "pytest": {
            "passed": sum(1 for item in tests if item["passed"]),
            "failed": sum(1 for item in tests if not item["passed"]),
            "exit_code": 1,
            "reward": round(test_percentage / 100.0, 4),
            "tests": tests,
        },
        "rubric": rubric,
        "final_reward": final_reward,
        "test_weights_percentage": round(test_percentage, 2),
        "rubric_weights_percentage": rubric_percentage,
        "judge_model": JUDGE,
        "judge_usage": {"input_tokens": 1000, "output_tokens": 100},
    }
    write_json(run / "report.json", report)
    score_rubric = [
        {key: value for key, value in item.items() if key != "justification" or item["passed"] is False}
        for item in rubric
    ]
    write_json(
        run / "verifier" / "score.json",
        {
            "model": model,
            "run_index": run_index,
            "rubric": score_rubric,
            "rubric_weights_percentage": rubric_percentage,
            "test_weights_percentage": round(test_percentage, 2),
            "final_reward": final_reward,
            "judge_model": JUDGE,
        },
    )
    write_json(run / "verifier" / "reward-details.json", details)
    write_json(run / "verifier" / "reward_raw.json", {"reward": raw_reward})
    write_json(run / "verifier" / "reward.json", {"reward": round(raw_reward * 100.0, 4)})
    ctrf_tests = [
        {
            "name": name,
            "status": "passed" if value >= 0.5 else "failed",
            "weight": float(weight),
        }
        for name, weight, value, _passed, _description in TEST_CRITERIA
    ]
    write_json(
        run / "verifier" / "ctrf.json",
        {
            "results": {
                "tool": {"name": "pytest", "version": "unknown", "source": "rewardkit"},
                "summary": {
                    "tests": len(ctrf_tests),
                    "passed": sum(1 for item in ctrf_tests if item["status"] == "passed"),
                    "failed": sum(1 for item in ctrf_tests if item["status"] == "failed"),
                    "overall_score": round(test_percentage / 100.0, 4),
                    "weighted_percentage": test_percentage,
                },
                "tests": ctrf_tests,
            }
        },
    )
    (run / "verifier" / "test-stdout.txt").write_text("rewardkit complete\n", encoding="utf-8")
    identity = trial_name(bundle_name, run_index)
    neutral_task_path = f"/delivery/{bundle_name}"
    write_json(
        run / "config.json",
        {
            "task": {"path": neutral_task_path},
            "trial_name": identity,
            "trials_dir": f"/delivery/{bundle_name}-pass1",
            "agent_setup_timeout_multiplier": 3.0,
            "agent": {"name": "openhands-sdk", "model_name": model},
            "verifier": {"env": {"REWARDKIT_JUDGE": JUDGE}},
            "artifacts": ["/logs/agent/trajectory.json"],
            "job_id": f"job-{run_index}",
        },
    )
    result = {
        "id": f"trial-id-{run_index}",
        "task_name": f"terminal-bench/{bundle_name}",
        "trial_name": identity,
        "trial_uri": f"file:///delivery/{bundle_name}-pass1/{identity}",
        "task_id": {"path": neutral_task_path},
        "source": None,
        "task_checksum": "a" * 64,
        "config": {"trial_name": identity, "task": {"path": neutral_task_path}},
        "agent_info": {"name": "openhands-sdk", "model_info": {"name": model}},
        "agent_result": {"n_input_tokens": 100, "n_output_tokens": 10},
        "verifier_result": {"rewards": {"reward": raw_reward}},
        "verifier_environment_mode": "separate",
        "exception_info": None,
        "started_at": "2026-10-28T00:00:00Z",
        "finished_at": "2026-10-28T00:10:00Z",
        "environment_setup": {"started_at": "2026-10-28T00:00:00Z"},
        "agent_setup": {"started_at": "2026-10-28T00:01:00Z"},
        "agent_execution": {"started_at": "2026-10-28T00:02:00Z"},
        "verifier": {"started_at": "2026-10-28T00:09:00Z"},
        "step_results": None,
    }
    write_json(run / "result.json", result)
    write_json(
        run / "trajectory_usage.json",
        [
            {
                "_diagnostics": {
                    "agent_name": "openhands-sdk",
                    "job_id": f"job-{run_index}",
                    "run_index": run_index,
                    "run_label": f"Run {run_index}",
                    "task_path": neutral_task_path,
                    "total_steps": 5,
                    "trajectory_cache_creation_tokens": 0,
                },
                "budget_type": "rfp",
                "generated_at": "2026-10-28T00:00:00Z",
                "is_phase_based": False,
                "judge_lines": [],
                "model_name": model,
                "production_mode": False,
                "project_id": "ANUBIS",
                "project_type": "technical",
                "rfp_sub_type": "testing",
                "subscription_id": "subscription",
                "task_id": bundle_name,
                "team_type": "projects",
                "trajectory_cost_usd": 0.25,
                "trajectory_id": identity,
                "trajectory_input_cache_tokens": 10,
                "trajectory_input_tokens": 100,
                "trajectory_output_cache_tokens": 0,
                "trajectory_output_tokens": 20,
            }
        ],
    )
    write_json(
        run / "agent" / "trajectory.json",
        {
            "steps": [
                {"step_id": 1, "source": "user", "message": INSTRUCTION},
                {"step_id": 2, "source": "agent", "message": "x" * 51_000},
            ]
        },
    )
    write_json(
        run / "artifacts" / "manifest.json",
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
    parent: Path,
    *,
    runs: int = 1,
    arms: tuple[str, ...] = (MODEL,),
    masked: bool = True,
) -> Path:
    bundle_name = IDENTIFIER if masked else SLUG
    bundle = parent / bundle_name
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "instruction.md").write_text(INSTRUCTION, encoding="utf-8")
    (bundle / "task.toml").write_text(
        'schema_version = "1.4"\n'
        'artifacts = ["/app/out/report.json"]\n\n'
        "[task]\n"
        f'name = "terminal-bench/{bundle_name}"\n'
        'version = "1.0.0"\n'
        'description = "Reconcile a synthetic ledger."\n'
        'keywords = ["ledger"]\n'
        'authors = [{ name = "Ada Lovelace", email = "ada.lovelace@ethara.ai" }]\n\n'
        "[verifier]\n"
        'environment_mode = "separate"\n',
        encoding="utf-8",
    )
    (bundle / "environment").mkdir()
    (bundle / "environment" / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    (bundle / "solution").mkdir()
    (bundle / "solution" / "TRUTH.md").write_text("The reconciled total is 41.\n", encoding="utf-8")
    (bundle / "solution" / "solve.sh").write_text("#!/bin/bash\nexit 0\n", encoding="utf-8")
    tests = bundle / "tests"
    tests.mkdir()
    (tests / "Dockerfile").write_text("FROM python:3.12-slim\nCOPY . /tests/\n", encoding="utf-8")
    (tests / "test.sh").write_text("#!/bin/bash\nexec rewardkit /tests\n", encoding="utf-8")
    (tests / "test_output.py").write_text(_test_source(), encoding="utf-8")
    (tests / "judge.toml").write_text(_judge_toml(), encoding="utf-8")
    component_weight = repr(0.5 / 8)
    (tests / "reward.toml").write_text(
        "[[reward]]\n"
        'name = "reward"\n'
        'aggregation = "weighted-sum"\n'
        f"weights = {{ test_output = {component_weight}, judge = {component_weight} }}\n\n"
        "[scoring.test_output]\n"
        'aggregation = "weighted-sum"\n',
        encoding="utf-8",
    )
    for model in arms:
        reports = [
            build_run(bundle / "trajectories" / model / f"run_{index}", bundle_name, model, index)
            for index in range(1, runs + 1)
        ]
        write_json(
            bundle / "trajectories" / model / "pass_summary.json",
            {
                "model": model,
                "runs": runs,
                "average_combined_score": round(sum(float(r["final_reward"]) for r in reports) / runs, 2),
                "average_test_weights_percentage": round(
                    sum(float(r["test_weights_percentage"]) for r in reports) / runs, 2
                ),
                "average_rubric_weights_percentage": round(
                    sum(float(r["rubric_weights_percentage"]) for r in reports) / runs, 2
                ),
                "per_run": [
                    {
                        "run_index": int(r["run_index"]),
                        "include_multimodal": bool(r["include_multimodal"]),
                        "test_weights_percentage": float(r["test_weights_percentage"]),
                        "rubric_weights_percentage": float(r["rubric_weights_percentage"]),
                        "combined_score": float(r["final_reward"]),
                    }
                    for r in reports
                ],
            },
        )
    return bundle


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    return build_bundle(tmp_path)


@pytest.fixture
def qc() -> ModuleType:
    return output_qc


def run_path(bundle: Path, model: str = MODEL, index: int = 1) -> Path:
    return bundle / "trajectories" / model / f"run_{index}"


def check(qc: ModuleType, bundle: Path, **kwargs: Any) -> Any:
    return qc.check_bundle(bundle, min_bytes=50_000, **kwargs)


def levels(report: Any, check_id: str) -> list[str]:
    return [finding.level for finding in report.findings if finding.check == check_id]


def messages(report: Any, check_id: str) -> list[str]:
    return [finding.message for finding in report.findings if finding.check == check_id]
