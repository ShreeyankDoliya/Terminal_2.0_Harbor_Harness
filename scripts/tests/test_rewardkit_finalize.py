"""rewardkit-graded trials must flow through finalize to report.json and pass_summary.json.

These tasks write verifier/reward-details.json (no ctrf.json) and are judged
inside the verifier. Before the adapter, normalize_ctrf found nothing,
judge_trajectory found "no gradable trials", and no pass_summary.json was made.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

from scripts.finalize_task_output import run_scores

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
PY = sys.executable

JUDGE_TOML = """
[judge]
judge = "openai/gpt-5.6-sol"
[[criterion]]
id = "R1"
name = "r1_good"
description = "Does the good thing."
weight = 5
[[criterion]]
id = "R2"
name = "r2_bad"
description = "Does a forbidden thing."
weight = -1
[[criterion]]
id = "R3"
name = "r3_other"
description = "Does another good thing."
weight = 1
"""

DETAILS = {"reward": {"kind": "group", "score": 0.9167, "components": [
    {"name": "judge", "weight": 1 / 12, "detail": {
        "kind": "llm", "score": 5.0, "judge": {"model": "gpt-5.6-sol"},
        "judge_output": "--- r1 ---\n{}",
        "criteria": [
            {"id": "R1", "value": 1.0, "weight": 5.0, "reasoning": "did it"},
            {"id": "R2", "value": 0.0, "weight": -1.0, "reasoning": "did not"},
            {"id": "R3", "value": 0.0, "weight": 1.0, "reasoning": "missed it"},
        ]}},
    {"name": "test_output", "weight": 0.25, "detail": {
        "kind": "programmatic", "score": 2.0,
        "criteria": [
            {"name": "t_ok", "value": 1.0, "weight": 1.0},
            {"name": "t_ok2", "value": 1.0, "weight": 1.0},
            {"name": "negative_cheat", "value": 0.0, "weight": -3.0},
        ]}},
]}}


def make_job(tmp_path: Path, *, ledger_rows: list[dict] | None = None) -> tuple[Path, dict]:
    task = tmp_path / "task"
    (task / "tests").mkdir(parents=True)
    (task / "tests" / "judge.toml").write_text(JUDGE_TOML)
    (task / "instruction.md").write_text("do it")
    job = tmp_path / "jobs" / "2026-01-01__00-00-00"
    trial = job / "task__abc"
    (trial / "agent").mkdir(parents=True)
    (trial / "verifier").mkdir()
    (trial / "agent" / "trajectory.json").write_text(json.dumps({"steps": []}))
    (trial / "verifier" / "reward-details.json").write_text(json.dumps(DETAILS))
    (trial / "verifier" / "reward.json").write_text(json.dumps({"reward": 0.9167}))
    (trial / "config.json").write_text(json.dumps({"task": {"path": str(task)}}))
    (trial / "result.json").write_text(json.dumps({
        "agent_info": {"model_info": {"name": "claude-opus-5"}},
        "verifier": {"started_at": "2026-01-01T00:10:00+00:00", "finished_at": "2026-01-01T00:20:00+00:00"},
    }))
    env = {**os.environ, "OPENAI_BASE_URL": "http://127.0.0.1:9", "OPENAI_API_KEY": "x"}
    if ledger_rows is not None:
        ledger = tmp_path / "ledger.jsonl"
        ledger.write_text("".join(json.dumps(r) + "\n" for r in ledger_rows))
        env["ANUBIS_KIRO_USAGE_LEDGER"] = str(ledger)
    return job, env


def run(script: str, *args: str, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([PY, str(SCRIPTS_DIR / script), *args], env=env,
                          capture_output=True, text=True, check=True)


def test_finalize_chain_produces_report_and_pass_summary(tmp_path):
    t0 = 1767226200.0  # 2026-01-01T00:10:00Z
    job, env = make_job(tmp_path, ledger_rows=[
        {"ts": t0 + 60, "model": "gpt-5.6-sol", "prompt_tokens": 1000, "completion_tokens": 50},
        {"ts": t0 + 60, "model": "claude-opus-5", "prompt_tokens": 9, "completion_tokens": 9},
        {"ts": t0 - 60, "model": "gpt-5.6-sol", "prompt_tokens": 9, "completion_tokens": 9},
    ])
    trial = job / "task__abc"

    run("normalize_ctrf.py", str(job), env=env)
    ctrf = json.loads((trial / "verifier" / "ctrf.json").read_text())
    summary = ctrf["results"]["summary"]
    # Raw criterion results: the untriggered negative check reports "failed".
    assert (summary["passed"], summary["failed"]) == (2, 1)
    assert [t["status"] for t in ctrf["results"]["tests"]] == ["passed", "passed", "failed"]
    assert summary["weighted_percentage"] == 100.0  # test-only, not the combined reward

    # Judge endpoint is unreachable (port 9): passing proves no second judging call.
    run("judge_trajectory.py", "--provider", "openai", str(job), env=env)
    report = json.loads((trial / "report.json").read_text())
    assert report["test_weights_percentage"] == 100.0
    assert report["rubric_weights_percentage"] == round(5 / 6 * 100, 2)
    assert [r["passed"] for r in report["rubric"]] == [True, True, False]
    assert report["rubric"][2]["justification"] == "missed it"
    assert report["judge_model"] == "gpt-5.6-sol"
    assert report["judge_usage"]["input_tokens"] == 1000 and report["judge_usage"]["requests"] == 1
    assert (trial / "judge_response.txt").read_text().startswith("--- r1 ---")

    run("generate_pass_summary.py", str(job), env=env)
    ps = json.loads((job / "pass_summary.json").read_text())
    assert ps["runs"] == 1 and ps["model"] == "claude-opus-5"
    assert ps["average_combined_score"] == 98.33


@pytest.mark.parametrize(("test_pct", "rubric_pct", "expected"), [(100, 0, 90), (0, 100, 10)])
def test_reporting_blends_asymmetric_channels(
    tmp_path: Path, test_pct: int, rubric_pct: int, expected: int,
) -> None:
    job, env = make_job(tmp_path)
    trial = job / "task__abc"
    details = deepcopy(DETAILS)
    for component in details["reward"]["components"]:
        detail = component["detail"]
        channel_pct = test_pct if component["name"] == "test_output" else rubric_pct
        for criterion in detail["criteria"]:
            criterion["value"] = channel_pct / 100 if criterion["weight"] > 0 else 0.0
        detail["score"] = sum(criterion["weight"] * criterion["value"] for criterion in detail["criteria"])
    details["reward"]["score"] = 0.5
    (trial / "verifier" / "reward-details.json").write_text(json.dumps(details))
    (trial / "verifier" / "reward.json").write_text(json.dumps({"reward": 0.5}))

    run("normalize_ctrf.py", str(job), env=env)
    run("judge_trajectory.py", "--provider", "openai", str(job), env=env)
    run("generate_pass_summary.py", str(job), env=env)

    report = json.loads((trial / "report.json").read_text())
    summary = json.loads((job / "pass_summary.json").read_text())
    assert (report["test_weights_percentage"], report["rubric_weights_percentage"]) == (test_pct, rubric_pct)
    assert report["final_reward"] == expected
    assert summary["per_run"][0]["combined_score"] == expected
    assert run_scores(trial, {})["combined_score"] == expected


def test_finalizer_leaves_combined_score_null_without_judge(tmp_path: Path) -> None:
    (tmp_path / "report.json").write_text(json.dumps({"test_weights_percentage": 100.0}))

    assert run_scores(tmp_path, {})["combined_score"] is None


def test_judge_usage_empty_without_ledger(tmp_path):
    job, env = make_job(tmp_path)
    env.pop("ANUBIS_KIRO_USAGE_LEDGER", None)
    run("normalize_ctrf.py", str(job), env=env)
    run("judge_trajectory.py", "--provider", "openai", str(job), env=env)
    assert json.loads((job / "task__abc" / "report.json").read_text())["judge_usage"] == {}


def test_rescale_is_idempotent_for_reward_json_only_verifiers(tmp_path):
    job, env = make_job(tmp_path)
    verifier = job / "task__abc" / "verifier"
    run("rescale_rewards.py", str(job), env=env)
    run("rescale_rewards.py", str(job), env=env)
    assert json.loads((verifier / "reward.json").read_text())["reward"] == 91.67
    assert json.loads((verifier / "reward_raw.json").read_text())["reward"] == 0.9167
