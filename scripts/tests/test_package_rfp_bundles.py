"""Tests for the sole delivery builder, scripts/package_rfp_bundles.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from package_rfp_bundles import _discover, package


MODEL = "claude-opus-5"


def _task(root: Path) -> Path:
    task = root / "task-source" / "demo-task"
    for directory in ("environment", "solution", "tests"):
        (task / directory).mkdir(parents=True)
    (task / "instruction.md").write_text("do the task\n")
    (task / "task.toml").write_text('[task]\nname = "terminal-bench/demo-task"\n')
    return task


def _job(root: Path, *, usage_location: str = "model") -> tuple[Path, Path]:
    job = root / "Output" / "demo-job"
    model = job / "trajectory" / MODEL
    run = model / "Run 1"
    (run / "agent").mkdir(parents=True)
    (run / "artifacts").mkdir()
    (run / "verifier").mkdir()

    (model / "pass_summary.json").write_text("{}\n")
    (run / "agent" / "trajectory.json").write_text("{}\n")
    (run / "artifacts" / "manifest.json").write_text("{}\n")
    for name in ("config.json", "result.json"):
        (run / name).write_text("{}\n")
    (run / "report.json").write_text(json.dumps({"model": MODEL, "rubric": []}) + "\n")
    for name in ("ctrf.json", "reward.json", "reward_raw.json", "reward-details.json"):
        (run / "verifier" / name).write_text(json.dumps({"file": name}) + "\n")
    (run / "verifier" / "test-stdout.txt").write_text("tests passed\n")

    usage = model / "trajectory_usage.json" if usage_location == "model" else run / "trajectory_usage.json"
    usage.write_text(json.dumps([{"source": usage_location}]) + "\n")
    return job, run


def test_delivery_contains_required_usage_and_reward_evidence(tmp_path: Path) -> None:
    task = _task(tmp_path)
    job, _ = _job(tmp_path)

    assert package(task, [job], tmp_path / "Output_RFP") is True

    run = tmp_path / "Output_RFP" / "demo-task" / "trajectories" / MODEL / "run_1"
    assert json.loads((run / "trajectory_usage.json").read_text()) == [{"source": "model"}]
    assert sorted(path.name for path in (run / "verifier").iterdir()) == [
        "ctrf.json",
        "reward-details.json",
        "reward.json",
        "reward_raw.json",
        "score.json",
        "test-stdout.txt",
    ]


def test_run_local_usage_takes_precedence(tmp_path: Path) -> None:
    task = _task(tmp_path)
    job, run = _job(tmp_path)
    (run / "trajectory_usage.json").write_text('[{"source": "run"}]\n')

    package(task, [job], tmp_path / "Output_RFP")

    delivered = (
        tmp_path / "Output_RFP" / "demo-task" / "trajectories" / MODEL
        / "run_1" / "trajectory_usage.json"
    )
    assert json.loads(delivered.read_text()) == [{"source": "run"}]


@pytest.mark.parametrize("missing", ["trajectory_usage.json", "reward_raw.json", "reward-details.json"])
def test_missing_required_evidence_refuses_before_replacing_delivery(
    tmp_path: Path, missing: str
) -> None:
    task = _task(tmp_path)
    job, run = _job(tmp_path)
    target = tmp_path / "Output_RFP" / "demo-task"
    target.mkdir(parents=True)
    (target / "existing.txt").write_text("keep until a complete rebuild is possible\n")

    if missing == "trajectory_usage.json":
        (job / "trajectory" / MODEL / missing).unlink()
    else:
        (run / "verifier" / missing).unlink()

    with pytest.raises(FileNotFoundError, match=missing):
        package(task, [job], tmp_path / "Output_RFP")
    assert (target / "existing.txt").is_file()


def test_packaging_never_modifies_the_source_job(tmp_path: Path) -> None:
    task = _task(tmp_path)
    job, _ = _job(tmp_path)
    before = {
        path.relative_to(job).as_posix(): path.read_bytes()
        for path in job.rglob("*")
        if path.is_file()
    }

    package(task, [job], tmp_path / "Output_RFP")

    after = {
        path.relative_to(job).as_posix(): path.read_bytes()
        for path in job.rglob("*")
        if path.is_file()
    }
    assert after == before


def test_discovery_falls_back_to_corpus_when_recorded_task_path_is_stale(
    tmp_path: Path,
) -> None:
    corpus = tmp_path / "Tasks_INPUT"
    corpus.mkdir()
    task = _task(tmp_path)
    task.rename(corpus / "demo-task")
    job, run = _job(tmp_path)
    named_job = job.with_name("demo-task")
    job.rename(named_job)
    job = named_job
    run = job / "trajectory" / MODEL / "Run 1"
    (run / "config.json").write_text(
        json.dumps({"task": {"path": "/another-machine/staged/demo-task"}}) + "\n"
    )

    assert _discover(tmp_path / "Output", corpus) == {
        (corpus / "demo-task").resolve(): [job]
    }
