"""Tests for scripts/build_deliverables.py.

Output_Deliverables/ is what leaves the machine, so the rules worth pinning are
the ones about what must NOT reach a recipient: the bundle's top-level logs/,
everything in agent/ except trajectory.json, the reward scalars and test stdout
beside the verifier's ctrf.json, and the pytest block inside score.json.

score.json's field order and its total/passed/failed/reward tally are part of
the contract with whoever reads the deliverable, so both are pinned here.

The other load-bearing property is that building a deliverable is a read-only
operation on the bundle. A bug that mutated the source would destroy graded
evidence, and the deliverable can always be rebuilt.
"""

from __future__ import annotations

import json
from pathlib import Path

from build_deliverables import build_bundle, build_score

MODEL = "claude-opus-4-8"

REPORT = {
    "model": MODEL,
    "run_index": 1,
    "include_multimodal": False,
    "pytest": {"passed": 9, "failed": 5, "exit_code": 1, "reward": 1.0, "tests": [{"n": 1}]},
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


def _bundle(root: Path, name: str = "demo-task", *, runs: int = 1) -> Path:
    bundle = root / "Output" / name
    model_dir = bundle / "trajectory" / MODEL
    model_dir.mkdir(parents=True)

    for fname in ("config.json", "lock.json", "result.json", "pass_summary.json"):
        (model_dir / fname).write_text(json.dumps({"file": fname}))
    (model_dir / "job.log").write_text("job log line\n")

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
        (run / "artifacts" / "app").mkdir(parents=True)
        (run / "artifacts" / "app" / "answer.txt").write_text("answer")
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
            json.dumps({**REPORT, "run_index": i, "rubric_weights_percentage": 90.0 + i})
        )
    return bundle


class TestScoreJson:
    def test_field_order_is_the_contract(self):
        """Identity, then the tally, then the rubric it was counted from."""
        score = build_score(REPORT)
        assert list(score) == [
            "model",
            "run_index",
            "rubric_weights_percentage",
            "total",
            "passed",
            "failed",
            "reward",
            "rubric",
            "judge_model",
            "judge_usage",
        ]

    def test_the_tally_is_counted_from_the_rubric(self):
        score = build_score(REPORT)
        assert (score["total"], score["passed"], score["failed"]) == (3, 2, 1)

    def test_the_tally_follows_a_changed_rubric(self):
        """Counted, not copied -- report.json records no such tally to copy."""
        trimmed = {**REPORT, "rubric": REPORT["rubric"][:1]}
        score = build_score(trimmed)
        assert (score["total"], score["passed"], score["failed"]) == (1, 1, 0)

    def test_reward_is_the_rubric_percentage_on_a_zero_to_one_scale(self):
        assert build_score({**REPORT, "rubric_weights_percentage": 20.0})["reward"] == 0.2
        assert build_score({**REPORT, "rubric_weights_percentage": 29.17})["reward"] == 0.29
        assert build_score({**REPORT, "rubric_weights_percentage": 100.0})["reward"] == 1.0

    def test_the_rubric_is_carried_through_verbatim(self):
        """Including per-criterion justification, which the judge writes."""
        score = build_score(REPORT)
        assert score["rubric"] == REPORT["rubric"]
        assert score["rubric"][2]["justification"]

    def test_drops_the_pytest_block_and_its_percentages(self):
        """Test detail belongs in ctrf.json, beside this file."""
        score = build_score(REPORT)
        for dropped in ("pytest", "test_weights_percentage", "final_reward", "include_multimodal"):
            assert dropped not in score, dropped

    def test_a_report_without_a_rubric_still_tallies(self):
        score = build_score({"model": MODEL, "run_index": 1})
        assert (score["total"], score["passed"], score["failed"]) == (0, 0, 0)
        assert "reward" not in score

    def test_unknown_keys_are_not_carried_through(self):
        """The key list is an allow-list, so new upstream fields need a decision."""
        score = build_score({**REPORT, "internal_debug_note": "do not ship"})
        assert "internal_debug_note" not in score


class TestDeliverable:
    def test_verifier_holds_exactly_ctrf_and_score(self, tmp_path):
        bundle = _bundle(tmp_path)
        build_bundle(bundle, tmp_path / "Output_Deliverables")

        verifier = (
            tmp_path / "Output_Deliverables" / "demo-task" / "trajectory" / MODEL
            / "Run 1" / "verifier"
        )
        assert sorted(p.name for p in verifier.iterdir()) == ["ctrf.json", "score.json"]

    def test_the_bundles_top_level_logs_are_not_carried_over(self, tmp_path):
        bundle = _bundle(tmp_path)
        build_bundle(bundle, tmp_path / "Output_Deliverables")

        target = tmp_path / "Output_Deliverables" / "demo-task"
        assert not (target / "logs").exists()
        assert not (target / "logs" / "wrapper.log").exists()

    def test_logs_inside_trajectory_are_kept(self, tmp_path):
        """Only the top-level logs/ is dropped; the run's own logs travel with it."""
        bundle = _bundle(tmp_path)
        build_bundle(bundle, tmp_path / "Output_Deliverables")

        model_dir = tmp_path / "Output_Deliverables" / "demo-task" / "trajectory" / MODEL
        assert (model_dir / "job.log").is_file()
        assert (model_dir / "Run 1" / "trial.log").is_file()
        assert (model_dir / "Run 1" / "artifacts" / "logs").is_dir()

    def test_agent_holds_only_trajectory_json(self, tmp_path):
        bundle = _bundle(tmp_path)
        build_bundle(bundle, tmp_path / "Output_Deliverables")

        agent = (
            tmp_path / "Output_Deliverables" / "demo-task" / "trajectory" / MODEL
            / "Run 1" / "agent"
        )
        assert [p.name for p in agent.iterdir()] == ["trajectory.json"]

    def test_report_json_is_replaced_by_verifier_score_json(self, tmp_path):
        bundle = _bundle(tmp_path)
        build_bundle(bundle, tmp_path / "Output_Deliverables")

        run = tmp_path / "Output_Deliverables" / "demo-task" / "trajectory" / MODEL / "Run 1"
        assert not (run / "report.json").exists()
        score = json.loads((run / "verifier" / "score.json").read_text())
        assert "pytest" not in score
        assert score["rubric"] == REPORT["rubric"]

    def test_everything_else_is_carried_over(self, tmp_path):
        bundle = _bundle(tmp_path)
        build_bundle(bundle, tmp_path / "Output_Deliverables")

        model_dir = tmp_path / "Output_Deliverables" / "demo-task" / "trajectory" / MODEL
        assert sorted(p.name for p in model_dir.iterdir()) == [
            "Run 1", "config.json", "job.log", "lock.json", "pass_summary.json",
            "result.json",
        ]
        run = model_dir / "Run 1"
        for kept in ("config.json", "result.json", "judge_response.txt", "lock.json"):
            assert (run / kept).is_file(), kept
        assert (run / "agent" / "trajectory.json").is_file()
        assert (run / "artifacts" / "app" / "answer.txt").is_file()
        assert (run / "artifacts" / "manifest.json").is_file()
        assert (run / "trial.log").is_file()

    def test_the_source_bundle_is_never_modified(self, tmp_path):
        bundle = _bundle(tmp_path)
        before = sorted(p.relative_to(bundle).as_posix() for p in bundle.rglob("*"))

        build_bundle(bundle, tmp_path / "Output_Deliverables")

        after = sorted(p.relative_to(bundle).as_posix() for p in bundle.rglob("*"))
        assert before == after

    def test_every_run_is_carried_over(self, tmp_path):
        bundle = _bundle(tmp_path, runs=3)
        build_bundle(bundle, tmp_path / "Output_Deliverables")

        model_dir = tmp_path / "Output_Deliverables" / "demo-task" / "trajectory" / MODEL
        runs = sorted(p.name for p in model_dir.iterdir() if p.is_dir())
        assert runs == ["Run 1", "Run 2", "Run 3"]
        for i, name in enumerate(runs, start=1):
            score = json.loads((model_dir / name / "verifier" / "score.json").read_text())
            # Each run carries its own score, not a copy of Run 1's.
            assert score["run_index"] == i
            assert score["rubric_weights_percentage"] == 90.0 + i

    def test_an_ungraded_bundle_is_skipped(self, tmp_path):
        """No pass_summary.json means the scores do not exist yet."""
        bundle = _bundle(tmp_path)
        (bundle / "trajectory" / MODEL / "pass_summary.json").unlink()

        assert build_bundle(bundle, tmp_path / "Output_Deliverables") is False
        assert not (tmp_path / "Output_Deliverables" / "demo-task").exists()

    def test_rebuild_drops_runs_that_left_the_bundle(self, tmp_path):
        bundle = _bundle(tmp_path)
        deliverables = tmp_path / "Output_Deliverables"
        build_bundle(bundle, deliverables)

        stale = deliverables / "demo-task" / "trajectory" / MODEL / "Run 9"
        stale.mkdir(parents=True)
        build_bundle(bundle, deliverables, force=True)

        assert not stale.exists()

    def test_is_skipped_when_already_current(self, tmp_path):
        bundle = _bundle(tmp_path)
        deliverables = tmp_path / "Output_Deliverables"
        assert build_bundle(bundle, deliverables) is True
        assert build_bundle(bundle, deliverables) is False
