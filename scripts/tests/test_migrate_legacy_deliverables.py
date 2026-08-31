import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from migrate_legacy_deliverables import (
    build_pass_summary,
    build_pytest_block,
    build_run_report,
    build_test_stdout,
    ctrf_status,
    grade,
    migrate_all,
    migrate_bundle,
    ordered_names,
)

WEIGHTS = {"test_alpha": 3.0, "test_beta": 1.0, "test_gamma": -2.0}

CTRF = {
    "results": {
        "tool": {"name": "harbor"},
        "summary": {
            "tests": 3,
            "passed": 2,
            "failed": 1,
            "pending": 0,
            "skipped": 0,
            "other": 0,
            "overall_score": 0.75,
            "weighted_percentage": 75.0,
        },
        "tests": [
            {"name": "test_alpha", "status": "passed", "duration": 1},
            {"name": "test_beta", "status": "failed", "duration": 1},
            {"name": "test_gamma", "status": "passed", "duration": 1},
        ],
    }
}

LEGACY_SCORE = {
    "model": "claude-opus-5",
    "run_index": 1,
    "rubric_weights_percentage": 50.0,
    "total": 2,
    "passed": 1,
    "failed": 1,
    "reward": 0.5,
    "rubric": [{"number": 1, "criterion": "does the thing", "passed": True}],
    "judge_model": "claude-sonnet-4-6",
    "judge_usage": {"input_tokens": 10},
}


def _legacy(
    root: Path, name: str, *, rubric_pct: float = 50.0, blind_pct: float = 20.0
) -> Path:
    bundle = root / name
    run = bundle / "trajectory" / "claude-opus-5" / "Run 1"
    (run / "verifier").mkdir(parents=True)
    (run / "agent").mkdir()
    (run / "artifacts" / "app").mkdir(parents=True)
    (run / "artifacts" / "logs").mkdir()

    score = {**LEGACY_SCORE, "rubric_weights_percentage": rubric_pct}
    (run / "verifier" / "score.json").write_text(json.dumps(score))
    (run / "verifier" / "ctrf.json").write_text(json.dumps(CTRF))
    (run / "agent" / "trajectory.json").write_text("{}")
    (run / "artifacts" / "manifest.json").write_text("{}")
    (run / "artifacts" / "app" / "out.json").write_text("{}")
    (run / "artifacts" / "logs" / "spool.txt").write_text("noise")
    (run / "config.json").write_text("{}")
    (run / "result.json").write_text("{}")
    for junk in ("lock.json", "trial.log", "judge_response.txt"):
        (run / junk).write_text("noise")

    model_dir = bundle / "trajectory" / "claude-opus-5"
    (model_dir / "pass_summary.json").write_text(
        json.dumps(
            {
                "model": "claude-opus-5",
                "runs": 1,
                "average_combined_score": 47.5,
                "average_test_weights_percentage": 75.0,
                "average_rubric_weights_percentage": blind_pct,
                "per_run": [{"run_index": 1, "include_multimodal": False}],
            }
        )
    )
    (model_dir / "trajectory_usage.json").write_text("[]")
    for junk in ("job.log", "lock.json", "result.json", "config.json"):
        (model_dir / junk).write_text("noise")
    return bundle


def _task_input(root: Path, name: str) -> Path:
    task = root / "Tier 4 (Analysis- Accepted ones)" / name
    (task / "tests").mkdir(parents=True)
    (task / "environment").mkdir()
    (task / "solution").mkdir()
    (task / "tests" / "test_weights.json").write_text(json.dumps(WEIGHTS))
    (task / "tests" / "rubric.json").write_text("[]")
    (task / "instruction.md").write_text("do the thing")
    (task / "task.toml").write_text("[task]")
    (task / "environment" / "Dockerfile").write_text("FROM scratch")
    (task / "solution" / "solve.sh").write_text("true")
    return task


def _qc(root: Path, name: str) -> Path:
    report = root / name / "QC_Report.md"
    report.parent.mkdir(parents=True)
    report.write_text("Verdict: PASS")
    return report


def _migrated(tmp_path: Path, name: str = "task-a", *, qc: bool = True) -> Path:
    legacy_root = tmp_path / "legacy"
    legacy_root.mkdir()
    _legacy(legacy_root, name)
    _task_input(tmp_path / "Tasks_INPUT", name)
    qc_root = tmp_path / "qc"
    if qc:
        _qc(qc_root, name)
    else:
        qc_root.mkdir()
    migrate_bundle(
        legacy_root / name,
        tmp_path / "out" / name,
        tasks_input_root=tmp_path / "Tasks_INPUT",
        qc_roots=[qc_root],
    )
    return tmp_path / "out" / name


class TestGrading:
    def test_only_positive_weights_form_the_denominator(self):
        earned, total, reward = grade(WEIGHTS, ctrf_status(CTRF))
        assert total == 4.0

    def test_a_negative_test_scores_only_when_it_fires(self):
        earned, _, _ = grade(WEIGHTS, ctrf_status(CTRF))
        assert earned == 1.0

    def test_reward_is_earned_over_positive_total(self):
        _, _, reward = grade(WEIGHTS, ctrf_status(CTRF))
        assert reward == pytest.approx(0.25)

    def test_a_run_with_no_positive_weights_scores_zero_rather_than_dividing(self):
        _, _, reward = grade({"test_gamma": -2.0}, {"test_gamma": "failed"})
        assert reward == 0.0


class TestOrdering:
    def test_tests_follow_the_weights_file_order(self):
        assert ordered_names(WEIGHTS, ctrf_status(CTRF)) == [
            "test_alpha",
            "test_beta",
            "test_gamma",
        ]

    def test_a_test_missing_from_the_weights_file_is_reported_last(self):
        status = {**ctrf_status(CTRF), "test_zeta": "passed"}
        assert ordered_names(WEIGHTS, status)[-1] == "test_zeta"

    def test_a_weight_with_no_matching_test_is_not_invented(self):
        names = ordered_names({**WEIGHTS, "test_absent": 5.0}, ctrf_status(CTRF))
        assert "test_absent" not in names


class TestPytestBlock:
    def test_counts_come_from_ctrf(self):
        block = build_pytest_block(CTRF, WEIGHTS, ctrf_status(CTRF))
        assert (block["passed"], block["failed"]) == (2, 1)

    def test_exit_code_is_one_when_a_test_failed(self):
        assert build_pytest_block(CTRF, WEIGHTS, ctrf_status(CTRF))["exit_code"] == 1

    def test_exit_code_is_zero_when_everything_passed(self):
        ctrf = json.loads(json.dumps(CTRF))
        ctrf["results"]["summary"]["failed"] = 0
        for test in ctrf["results"]["tests"]:
            test["status"] = "passed"
        assert build_pytest_block(ctrf, WEIGHTS, ctrf_status(ctrf))["exit_code"] == 0

    def test_each_test_carries_its_authored_weight(self):
        block = build_pytest_block(CTRF, WEIGHTS, ctrf_status(CTRF))
        assert [t["weight"] for t in block["tests"]] == [3.0, 1.0, -2.0]

    def test_pass_state_comes_from_ctrf(self):
        block = build_pytest_block(CTRF, WEIGHTS, ctrf_status(CTRF))
        assert [t["passed"] for t in block["tests"]] == [True, False, True]


class TestStdout:
    def test_one_line_per_test_plus_a_grade_footer(self):
        lines = build_test_stdout(WEIGHTS, ctrf_status(CTRF)).strip().splitlines()
        assert len(lines) == len(WEIGHTS) + 1

    def test_the_grader_line_format_is_reproduced(self):
        lines = build_test_stdout(WEIGHTS, ctrf_status(CTRF)).splitlines()
        assert lines[0] == "[PASS] test_alpha (weight +3)"
        assert lines[1] == "[FAIL] test_beta (weight +1)"

    def test_the_footer_reports_raw_total_and_reward(self):
        footer = build_test_stdout(WEIGHTS, ctrf_status(CTRF)).strip().splitlines()[-1]
        assert footer == "[grade] raw=+1  positive_total=4  reward=+0.250000"


class TestReport:
    def test_key_order_matches_the_bundle_contract(self):
        report = build_run_report(LEGACY_SCORE, CTRF, WEIGHTS, include_multimodal=False)
        assert list(report) == [
            "model",
            "run_index",
            "include_multimodal",
            "pytest",
            "rubric",
            "final_reward",
            "test_weights_percentage",
            "rubric_weights_percentage",
        ]

    def test_the_shipped_rubric_is_carried_over_verbatim(self):
        report = build_run_report(LEGACY_SCORE, CTRF, WEIGHTS, include_multimodal=False)
        assert report["rubric"] == LEGACY_SCORE["rubric"]

    def test_the_judge_transcript_is_not_carried_into_the_report(self):
        report = build_run_report(LEGACY_SCORE, CTRF, WEIGHTS, include_multimodal=False)
        assert "judge_usage" not in report and "judge_model" not in report

    def test_test_percentage_comes_from_ctrf(self):
        report = build_run_report(LEGACY_SCORE, CTRF, WEIGHTS, include_multimodal=False)
        assert report["test_weights_percentage"] == 75.0

    def test_final_reward_is_the_mean_of_the_two_percentages(self):
        report = build_run_report(LEGACY_SCORE, CTRF, WEIGHTS, include_multimodal=False)
        assert report["final_reward"] == 62.5


class TestPassSummary:
    def test_averages_agree_with_the_reports_beside_it(self):
        report = build_run_report(LEGACY_SCORE, CTRF, WEIGHTS, include_multimodal=False)
        summary = build_pass_summary("claude-opus-5", [report])
        assert summary["average_combined_score"] == report["final_reward"]
        assert summary["average_rubric_weights_percentage"] == 50.0

    def test_every_run_appears_once(self):
        report = build_run_report(LEGACY_SCORE, CTRF, WEIGHTS, include_multimodal=False)
        summary = build_pass_summary("claude-opus-5", [report, report])
        assert summary["runs"] == 2 and len(summary["per_run"]) == 2

    def test_key_order_matches_the_bundle_contract(self):
        report = build_run_report(LEGACY_SCORE, CTRF, WEIGHTS, include_multimodal=False)
        assert list(build_pass_summary("m", [report])) == [
            "model",
            "runs",
            "average_combined_score",
            "average_test_weights_percentage",
            "average_rubric_weights_percentage",
            "per_run",
        ]


class TestMigratedShape:
    def test_the_authored_task_is_nested_under_data(self, tmp_path):
        out = _migrated(tmp_path)
        assert (out / "data" / "instruction.md").is_file()
        assert (out / "data" / "tests" / "test_weights.json").is_file()

    def test_the_qc_report_sits_at_the_bundle_root(self, tmp_path):
        assert (_migrated(tmp_path) / "QC_Report.md").is_file()

    def test_a_missing_qc_report_is_tolerated(self, tmp_path):
        out = _migrated(tmp_path, qc=False)
        assert out.is_dir() and not (out / "QC_Report.md").exists()

    def test_the_pass_summary_is_hoisted_out_of_the_model_directory(self, tmp_path):
        out = _migrated(tmp_path)
        assert (out / "trajectory" / "pass_summary.json").is_file()
        assert not (out / "trajectory" / "claude-opus-5" / "pass_summary.json").exists()

    def test_the_model_directory_holds_only_runs(self, tmp_path):
        model = _migrated(tmp_path) / "trajectory" / "claude-opus-5"
        assert [p.name for p in model.iterdir()] == ["Run 1"]

    def test_the_run_holds_exactly_the_shipped_set(self, tmp_path):
        run = _migrated(tmp_path) / "trajectory" / "claude-opus-5" / "Run 1"
        assert sorted(p.name for p in run.iterdir()) == [
            "agent",
            "artifacts",
            "config.json",
            "report.json",
            "result.json",
            "verifier",
        ]

    def test_verifier_holds_exactly_the_shipped_set(self, tmp_path):
        run = _migrated(tmp_path) / "trajectory" / "claude-opus-5" / "Run 1"
        assert sorted(p.name for p in (run / "verifier").iterdir()) == [
            "ctrf.json",
            "reward.json",
            "score.json",
            "test-stdout.txt",
            "trajectory_usage.json",
        ]

    def test_artifacts_keep_the_output_but_drop_the_log_spool(self, tmp_path):
        artifacts = (
            _migrated(tmp_path) / "trajectory" / "claude-opus-5" / "Run 1" / "artifacts"
        )
        assert (artifacts / "app" / "out.json").is_file()
        assert not (artifacts / "logs").exists()

    def test_reward_json_reports_the_ctrf_percentage(self, tmp_path):
        run = _migrated(tmp_path) / "trajectory" / "claude-opus-5" / "Run 1"
        assert json.loads((run / "verifier" / "reward.json").read_text()) == {
            "reward": 75.0
        }

    def test_score_key_order_matches_the_bundle_contract(self, tmp_path):
        run = _migrated(tmp_path) / "trajectory" / "claude-opus-5" / "Run 1"
        assert list(json.loads((run / "verifier" / "score.json").read_text())) == [
            "model",
            "run_index",
            "rubric",
            "rubric_weights_percentage",
            "test_weights_percentage",
            "final_reward",
            "judge_model",
        ]


class TestJudgingPassConflict:
    def test_the_final_pass_rubric_wins_over_the_blind_summary(self, tmp_path):
        legacy_root = tmp_path / "legacy"
        legacy_root.mkdir()
        _legacy(legacy_root, "task-a", rubric_pct=88.0, blind_pct=56.0)
        _task_input(tmp_path / "Tasks_INPUT", "task-a")
        migrate_bundle(
            legacy_root / "task-a",
            tmp_path / "out" / "task-a",
            tasks_input_root=tmp_path / "Tasks_INPUT",
            qc_roots=[],
        )
        summary = json.loads(
            (
                tmp_path / "out" / "task-a" / "trajectory" / "pass_summary.json"
            ).read_text()
        )
        assert summary["average_rubric_weights_percentage"] == 88.0

    def test_the_bundle_no_longer_disagrees_with_itself(self, tmp_path):
        out = _migrated(tmp_path)
        summary = json.loads((out / "trajectory" / "pass_summary.json").read_text())
        report = json.loads(
            (out / "trajectory" / "claude-opus-5" / "Run 1" / "report.json").read_text()
        )
        assert (
            summary["average_rubric_weights_percentage"]
            == report["rubric_weights_percentage"]
        )
        assert summary["average_combined_score"] == report["final_reward"]


class TestMigrateAll:
    def test_the_original_is_kept_beside_the_migrated_tree(self, tmp_path):
        root = tmp_path / "output_deliverables"
        root.mkdir()
        _legacy(root, "task-a")
        _task_input(tmp_path / "Tasks_INPUT", "task-a")
        migrate_all(root, tasks_input_root=tmp_path / "Tasks_INPUT", qc_roots=[])
        backup = tmp_path / "output_deliverables.pre-migration"
        assert (
            backup / "task-a" / "trajectory" / "claude-opus-5" / "Run 1" / "trial.log"
        ).is_file()

    def test_migration_happens_in_place(self, tmp_path):
        root = tmp_path / "output_deliverables"
        root.mkdir()
        _legacy(root, "task-a")
        _task_input(tmp_path / "Tasks_INPUT", "task-a")
        migrate_all(root, tasks_input_root=tmp_path / "Tasks_INPUT", qc_roots=[])
        assert (root / "task-a" / "data" / "instruction.md").is_file()

    def test_the_authored_task_is_never_modified(self, tmp_path):
        root = tmp_path / "output_deliverables"
        root.mkdir()
        _legacy(root, "task-a")
        task = _task_input(tmp_path / "Tasks_INPUT", "task-a")
        before = {p: p.read_bytes() for p in task.rglob("*") if p.is_file()}
        migrate_all(root, tasks_input_root=tmp_path / "Tasks_INPUT", qc_roots=[])
        assert {p: p.read_bytes() for p in task.rglob("*") if p.is_file()} == before

    def test_a_bundle_with_no_verifier_output_is_reported_not_shipped(self, tmp_path):
        root = tmp_path / "output_deliverables"
        root.mkdir()
        bundle = _legacy(root, "task-a")
        shutil.rmtree(bundle / "trajectory" / "claude-opus-5" / "Run 1" / "verifier")
        _task_input(tmp_path / "Tasks_INPUT", "task-a")
        migrated = migrate_all(
            root, tasks_input_root=tmp_path / "Tasks_INPUT", qc_roots=[]
        )
        assert migrated == 0

    def test_a_failed_batch_leaves_the_originals_alone(self, tmp_path):
        root = tmp_path / "output_deliverables"
        root.mkdir()
        bundle = _legacy(root, "task-a")
        shutil.rmtree(bundle / "trajectory" / "claude-opus-5" / "Run 1" / "verifier")
        _task_input(tmp_path / "Tasks_INPUT", "task-a")
        migrate_all(root, tasks_input_root=tmp_path / "Tasks_INPUT", qc_roots=[])
        assert (
            bundle / "trajectory" / "claude-opus-5" / "Run 1" / "trial.log"
        ).is_file()
