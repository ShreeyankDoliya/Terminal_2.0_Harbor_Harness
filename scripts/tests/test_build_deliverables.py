"""Tests for scripts/build_deliverables.py.

Output_Deliverables/ is what leaves the machine, so the rules worth pinning are
the ones about what must NOT reach a recipient: the bundle's top-level logs/,
the model-level harness bookkeeping, everything in agent/ except trajectory.json,
the run's lock.json / trial.log / judge_response.txt, the container log spool
under artifacts/, the raw reward scalars, and the judge's token usage.

The other half of the contract is what a deliverable must *gain* over the run
output: data/ nested from the authored task, QC_Report.md beside it, and
pass_summary.json hoisted to trajectory/. A deliverable is not a filtered copy
of Output/ -- it is the input bundle plus the graded evidence.

score.json's field order is the contract with whoever reads the deliverable, so
it is pinned here.

The last load-bearing property is that building a deliverable is a read-only
operation on both sources. A bug that mutated either would destroy graded
evidence or the authored task, and the deliverable can always be rebuilt.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from build_deliverables import build_bundle, build_report, build_score, find_task_input

MODEL = "claude-opus-4-8"

REPORT = {
    "model": MODEL,
    "run_index": 1,
    "include_multimodal": False,
    "pytest": {
        "passed": 9,
        "failed": 5,
        "exit_code": 1,
        "reward": 1.0,
        "tests": [{"n": 1}],
    },
    "rubric": [
        {"number": "R1", "criterion": "does the thing", "score": 5, "passed": True},
        {"number": "R2", "criterion": "does another", "score": 3, "passed": True},
        {
            "number": "R3",
            "criterion": "does a third",
            "score": -5,
            "passed": False,
            "justification": "the agent claimed a run it never made",
        },
    ],
    "final_reward": 100.0,
    "test_weights_percentage": 100.0,
    "rubric_weights_percentage": 83.87,
    "judge_model": "claude-sonnet-4-6",
    "judge_usage": {"input_tokens": 3, "output_tokens": 1980},
}

TASK_ID = "demo-task"


def _tasks_input(root: Path, name: str = TASK_ID, *, qc: bool = True) -> Path:
    """The authored task, laid out flat inside a tier directory."""
    task = root / "Tasks_INPUT" / "Tier 4 (Analysis- Accepted ones)" / name
    (task / "environment" / "data").mkdir(parents=True)
    (task / "solution").mkdir(parents=True)
    (task / "tests").mkdir(parents=True)

    (task / "README.md").write_text("# readme\n")
    (task / "TRUTH.md").write_text("# truth\n")
    (task / "instruction.md").write_text("do the thing\n")
    (task / "task.toml").write_text('name = "demo"\n')
    if qc:
        (task / "QC_Report.md").write_text("Verdict: PASS\n")
    (task / "environment" / "Dockerfile").write_text("FROM scratch\n")
    (task / "environment" / "data" / "shard_00.csv").write_text("a,b\n")
    (task / "solution" / "solve.py").write_text("print(1)\n")
    (task / "solution" / "solve.sh").write_text("#!/bin/sh\n")
    for fname in (
        "Dockerfile",
        "rubric.json",
        "test.sh",
        "test_output.py",
        "test_weights.json",
    ):
        (task / "tests" / fname).write_text("{}\n")
    return task


def _bundle(root: Path, name: str = TASK_ID, *, runs: int = 1) -> Path:
    bundle = root / "Output" / name
    model_dir = bundle / "trajectory" / MODEL
    model_dir.mkdir(parents=True)

    for fname in ("config.json", "lock.json", "result.json", "pass_summary.json"):
        (model_dir / fname).write_text(json.dumps({"file": fname}))
    (model_dir / "job.log").write_text("job log line\n")
    (bundle / "trajectory_usage.json").write_text(json.dumps([{"model_name": MODEL}]))

    (bundle / "logs").mkdir()
    (bundle / "logs" / "wrapper.log").write_text("wrapper\n")
    (bundle / "logs" / "headroom.jsonl").write_text("{}\n")

    for i in range(1, runs + 1):
        run = model_dir / f"Run {i}"
        (run / "agent" / "sessions" / "projects").mkdir(parents=True)
        (run / "agent" / "setup").mkdir(parents=True)
        (run / "agent" / "trajectory.json").write_text(json.dumps({"steps": []}))
        (run / "agent" / "claude-code.txt").write_text("raw stream")
        (run / "agent" / "sessions" / ".claude.json").write_text("{}")
        (run / "artifacts" / "app" / "out").mkdir(parents=True)
        (run / "artifacts" / "app" / "out" / "answer.json").write_text("{}")
        (run / "artifacts" / "logs" / "artifacts").mkdir(parents=True)
        (run / "artifacts" / "logs" / "nested.log").write_text("nested\n")
        (run / "artifacts" / "manifest.json").write_text("{}")
        (run / "verifier").mkdir()
        (run / "verifier" / "ctrf.json").write_text(json.dumps({"results": {}}))
        (run / "verifier" / "reward.json").write_text('{"reward": 100.0}')
        (run / "verifier" / "reward.txt").write_text("100.0")
        (run / "verifier" / "reward_raw.json").write_text('{"reward": 1.0}')
        (run / "verifier" / "reward_raw.txt").write_text("1.0")
        (run / "verifier" / "test-stdout.txt").write_text("pytest output")
        (run / "config.json").write_text(json.dumps({"trial_name": f"demo__{i}"}))
        (run / "result.json").write_text(json.dumps({"task_name": "tb/demo"}))
        (run / "judge_response.txt").write_text("judge said things")
        (run / "lock.json").write_text("{}")
        (run / "trial.log").write_text("trial log line\n")
        (run / "report.json").write_text(
            json.dumps(
                {**REPORT, "run_index": i, "rubric_weights_percentage": 90.0 + i}
            )
        )
        (run / "report.json.blind-backup").write_text("{}")
    return bundle


def _build(tmp_path: Path, *, runs: int = 1, qc: bool = True) -> Path:
    """Build the standard fixture and return the deliverable's directory."""
    _tasks_input(tmp_path, qc=qc)
    bundle = _bundle(tmp_path, runs=runs)
    build_bundle(
        bundle,
        tmp_path / "Output_Deliverables",
        tasks_input_root=tmp_path / "Tasks_INPUT",
    )
    return tmp_path / "Output_Deliverables" / TASK_ID


class TestScoreJson:
    def test_field_order_is_the_contract(self):
        assert list(build_score(REPORT)) == [
            "model",
            "run_index",
            "rubric",
            "rubric_weights_percentage",
            "test_weights_percentage",
            "final_reward",
            "judge_model",
        ]

    def test_the_rubric_is_carried_through_verbatim(self):
        """Including per-criterion justification, which the judge writes."""
        score = build_score(REPORT)
        assert score["rubric"] == REPORT["rubric"]
        assert score["rubric"][2]["justification"]

    def test_drops_the_pytest_block_and_its_flags(self):
        """Test detail belongs in ctrf.json, beside this file."""
        score = build_score(REPORT)
        for dropped in ("pytest", "include_multimodal", "judge_usage"):
            assert dropped not in score, dropped

    def test_keeps_both_percentages_and_the_combined_reward(self):
        score = build_score(REPORT)
        assert score["test_weights_percentage"] == 100.0
        assert score["rubric_weights_percentage"] == 83.87
        assert score["final_reward"] == 100.0

    def test_an_unjudged_run_records_a_null_judge(self):
        """Absent, not omitted -- a missing key would read as an oversight."""
        score = build_score({"model": MODEL, "run_index": 1})
        assert score["judge_model"] is None

    def test_unknown_keys_are_not_carried_through(self):
        """The key list is an allow-list, so new upstream fields need a decision."""
        score = build_score({**REPORT, "internal_debug_note": "do not ship"})
        assert "internal_debug_note" not in score


class TestReportJson:
    def test_the_judge_is_stripped(self):
        """Its identity is recorded in score.json; its token spend is ours."""
        report = build_report(REPORT)
        assert "judge_model" not in report
        assert "judge_usage" not in report

    def test_everything_else_survives(self):
        report = build_report(REPORT)
        assert report["pytest"] == REPORT["pytest"]
        assert report["rubric"] == REPORT["rubric"]
        assert report["include_multimodal"] is False


class TestDataFolder:
    def test_the_authored_task_is_nested_under_data(self, tmp_path):
        target = _build(tmp_path)
        data = target / "data"
        assert sorted(p.name for p in data.iterdir()) == [
            "README.md",
            "TRUTH.md",
            "environment",
            "instruction.md",
            "solution",
            "task.toml",
            "tests",
        ]
        assert (data / "environment" / "data" / "shard_00.csv").is_file()
        assert (data / "tests" / "rubric.json").is_file()
        assert (data / "solution" / "solve.sh").is_file()

    def test_the_qc_report_sits_beside_data_not_inside_it(self, tmp_path):
        """It judges the bundle, so it does not live in the bundle it judges."""
        target = _build(tmp_path)
        assert (target / "QC_Report.md").is_file()
        assert not (target / "data" / "QC_Report.md").exists()

    def test_a_task_without_a_qc_report_still_builds(self, tmp_path):
        target = _build(tmp_path, qc=False)
        assert not (target / "QC_Report.md").exists()
        assert (target / "data" / "instruction.md").is_file()

    def test_a_bundle_with_no_authored_task_still_builds(self, tmp_path):
        """The run is graded evidence; it ships even when data/ cannot be found."""
        bundle = _bundle(tmp_path)
        build_bundle(
            bundle,
            tmp_path / "Output_Deliverables",
            tasks_input_root=tmp_path / "Tasks_INPUT",
        )
        target = tmp_path / "Output_Deliverables" / TASK_ID
        assert not (target / "data").exists()
        assert (target / "trajectory" / "pass_summary.json").is_file()

    def test_the_task_is_found_inside_a_tier_directory(self, tmp_path):
        task = _tasks_input(tmp_path)
        assert find_task_input(TASK_ID, tmp_path / "Tasks_INPUT") == task

    def test_a_task_directly_under_the_root_is_found(self, tmp_path):
        root = tmp_path / "Tasks_INPUT"
        (root / TASK_ID).mkdir(parents=True)
        assert find_task_input(TASK_ID, root) == root / TASK_ID

    def test_an_absent_task_is_not_invented(self, tmp_path):
        _tasks_input(tmp_path)
        assert find_task_input("no-such-task", tmp_path / "Tasks_INPUT") is None


class TestTrajectory:
    def test_pass_summary_is_hoisted_out_of_the_model_directory(self, tmp_path):
        target = _build(tmp_path)
        assert (target / "trajectory" / "pass_summary.json").is_file()
        assert not (target / "trajectory" / MODEL / "pass_summary.json").exists()

    def test_the_model_directory_holds_only_runs(self, tmp_path):
        """config.json, job.log, lock.json, result.json here are harness bookkeeping."""
        target = _build(tmp_path, runs=2)
        model_dir = target / "trajectory" / MODEL
        assert sorted(p.name for p in model_dir.iterdir()) == ["Run 1", "Run 2"]

    def test_the_bundles_top_level_logs_are_not_carried_over(self, tmp_path):
        target = _build(tmp_path)
        assert not (target / "logs").exists()

    def test_every_run_carries_its_own_score(self, tmp_path):
        target = _build(tmp_path, runs=3)
        model_dir = target / "trajectory" / MODEL
        runs = sorted(p.name for p in model_dir.iterdir() if p.is_dir())
        assert runs == ["Run 1", "Run 2", "Run 3"]
        for i, name in enumerate(runs, start=1):
            score = json.loads(
                (model_dir / name / "verifier" / "score.json").read_text()
            )
            assert score["run_index"] == i
            assert score["rubric_weights_percentage"] == 90.0 + i


class TestRunContents:
    def _run(self, tmp_path: Path) -> Path:
        return _build(tmp_path) / "trajectory" / MODEL / "Run 1"

    def test_the_run_holds_exactly_the_shipped_set(self, tmp_path):
        run = self._run(tmp_path)
        assert sorted(p.name for p in run.iterdir()) == [
            "agent",
            "artifacts",
            "config.json",
            "report.json",
            "result.json",
            "verifier",
        ]

    def test_harness_bookkeeping_is_left_behind(self, tmp_path):
        run = self._run(tmp_path)
        for dropped in (
            "lock.json",
            "trial.log",
            "judge_response.txt",
            "report.json.blind-backup",
        ):
            assert not (run / dropped).exists(), dropped

    def test_agent_holds_only_trajectory_json(self, tmp_path):
        agent = self._run(tmp_path) / "agent"
        assert [p.name for p in agent.iterdir()] == ["trajectory.json"]

    def test_artifacts_keep_the_output_but_drop_the_log_spool(self, tmp_path):
        artifacts = self._run(tmp_path) / "artifacts"
        assert (artifacts / "app" / "out" / "answer.json").is_file()
        assert (artifacts / "manifest.json").is_file()
        assert not (artifacts / "logs").exists()

    def test_verifier_holds_exactly_the_shipped_set(self, tmp_path):
        verifier = self._run(tmp_path) / "verifier"
        assert sorted(p.name for p in verifier.iterdir()) == [
            "ctrf.json",
            "reward.json",
            "score.json",
            "test-stdout.txt",
            "trajectory_usage.json",
        ]

    def test_the_raw_reward_scalars_are_dropped(self, tmp_path):
        """reward.json is the normalized one; the raw pair is verifier internals."""
        verifier = self._run(tmp_path) / "verifier"
        for dropped in ("reward.txt", "reward_raw.json", "reward_raw.txt"):
            assert not (verifier / dropped).exists(), dropped

    def test_usage_is_carried_in_from_the_bundle_level(self, tmp_path):
        """The harness writes it once per bundle; it ships beside the score."""
        usage = self._run(tmp_path) / "verifier" / "trajectory_usage.json"
        assert json.loads(usage.read_text()) == [{"model_name": MODEL}]

    def test_a_run_with_no_verifier_output_ships_no_empty_directory(self, tmp_path):
        """An empty verifier/ is a thing a recipient has to interpret."""
        _tasks_input(tmp_path)
        bundle = _bundle(tmp_path)
        shutil.rmtree(bundle / "trajectory" / MODEL / "Run 1" / "verifier")
        (bundle / "trajectory" / MODEL / "Run 1" / "report.json").unlink()
        (bundle / "trajectory_usage.json").unlink()
        build_bundle(
            bundle,
            tmp_path / "Output_Deliverables",
            tasks_input_root=tmp_path / "Tasks_INPUT",
        )

        run = (
            tmp_path / "Output_Deliverables" / TASK_ID / "trajectory" / MODEL / "Run 1"
        )
        assert not (run / "verifier").exists()

    def test_report_json_ships_without_the_judge(self, tmp_path):
        run = self._run(tmp_path)
        report = json.loads((run / "report.json").read_text())
        assert "judge_usage" not in report
        assert report["pytest"] == REPORT["pytest"]


class TestBuildBehaviour:
    def test_neither_source_is_ever_modified(self, tmp_path):
        task = _tasks_input(tmp_path)
        bundle = _bundle(tmp_path)
        before = [
            sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
            for root in (bundle, task)
        ]

        build_bundle(
            bundle,
            tmp_path / "Output_Deliverables",
            tasks_input_root=tmp_path / "Tasks_INPUT",
        )

        after = [
            sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))
            for root in (bundle, task)
        ]
        assert before == after

    def test_an_ungraded_bundle_is_skipped(self, tmp_path):
        """No pass_summary.json means the scores do not exist yet."""
        _tasks_input(tmp_path)
        bundle = _bundle(tmp_path)
        (bundle / "trajectory" / MODEL / "pass_summary.json").unlink()

        assert build_bundle(bundle, tmp_path / "Output_Deliverables") is False
        assert not (tmp_path / "Output_Deliverables" / TASK_ID).exists()

    def test_rebuild_drops_runs_that_left_the_bundle(self, tmp_path):
        target = _build(tmp_path)
        stale = target / "trajectory" / MODEL / "Run 9"
        stale.mkdir(parents=True)

        build_bundle(
            tmp_path / "Output" / TASK_ID,
            tmp_path / "Output_Deliverables",
            tasks_input_root=tmp_path / "Tasks_INPUT",
            force=True,
        )
        assert not stale.exists()

    def test_an_edit_to_the_authored_task_triggers_a_rebuild(self, tmp_path):
        """data/ is the other source, so its mtime counts toward staleness too."""
        task = _tasks_input(tmp_path)
        bundle = _bundle(tmp_path)
        deliverables = tmp_path / "Output_Deliverables"
        tasks_input = tmp_path / "Tasks_INPUT"
        build_bundle(bundle, deliverables, tasks_input_root=tasks_input)

        (task / "instruction.md").write_text("do the thing, differently\n")

        assert build_bundle(bundle, deliverables, tasks_input_root=tasks_input) is True
        shipped = deliverables / TASK_ID / "data" / "instruction.md"
        assert shipped.read_text() == "do the thing, differently\n"

    def test_is_skipped_when_already_current(self, tmp_path):
        _tasks_input(tmp_path)
        bundle = _bundle(tmp_path)
        deliverables = tmp_path / "Output_Deliverables"
        tasks_input = tmp_path / "Tasks_INPUT"
        assert build_bundle(bundle, deliverables, tasks_input_root=tasks_input) is True
        assert build_bundle(bundle, deliverables, tasks_input_root=tasks_input) is False
