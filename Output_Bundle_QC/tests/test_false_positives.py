from __future__ import annotations

import json
import importlib
from pathlib import Path
from typing import Any

import pytest

fixtures = importlib.import_module("conftest")
IDENTIFIER = fixtures.IDENTIFIER
MODEL = fixtures.MODEL
build_bundle = fixtures.build_bundle
check = fixtures.check
edit_json = fixtures.edit_json
levels = fixtures.levels
run_path = fixtures.run_path
write_json = fixtures.write_json


def test_passed_item_needs_no_justification(qc, bundle: Path) -> None:
    report = check(qc, bundle)
    assert not [
        finding
        for finding in report.findings
        if finding.check == "B3" and "justification" in finding.message.lower()
    ]


def test_exception_after_real_results_only_warns(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "result.json",
        lambda value: value.update({"exception_info": {"exception_type": "PermissionError"}}),
    )
    report = check(qc, bundle)
    assert "WARN" in levels(report, "B4")
    assert "FAIL" not in levels(report, "B4")


def test_started_at_order_is_irrelevant(qc, tmp_path: Path) -> None:
    bundle = build_bundle(tmp_path, runs=3)
    for index, day in enumerate((3, 2, 1), start=1):
        edit_json(
            run_path(bundle, index=index) / "result.json",
            lambda value, day=day: value.update({"started_at": f"2026-10-{day:02d}T00:00:00Z"}),
        )
    assert "WARN" not in levels(check(qc, bundle), "E1")


def test_ordinary_not_evaluated_prose_is_not_dead_judge(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "reward-details.json",
        lambda value: value["reward"]["components"][0]["detail"]["criteria"][0].update(
            {"reasoning": "Later branches were not evaluated because the first branch supplied proof."}
        ),
    )
    assert "FAIL" not in levels(check(qc, bundle), "B3")


@pytest.mark.parametrize(
    "config",
    [
        {
            "task": {"path": f"/delivery/{IDENTIFIER}"},
            "trial_name": f"{IDENTIFIER[:32]}__r0001",
            "trials_dir": f"/delivery/{IDENTIFIER}-pass1",
            "agent_setup_timeout_multiplier": 3.0,
            "agent": {"model_name": MODEL},
            "verifier": {},
            "artifacts": [],
            "job_id": "job-1",
        },
        {
            "task": {"path": f"/delivery/{IDENTIFIER}"},
            "trial_name": f"{IDENTIFIER[:32]}__r0001",
            "trials_dir": f"/delivery/{IDENTIFIER}/regrade",
            "agent": {"model_name": MODEL},
            "verifier": {},
            "artifacts": [],
            "source_trial": {"path": f"/delivery/{IDENTIFIER}/trajectory/Run 1"},
        },
        {
            "task": {"path": f"/delivery/{IDENTIFIER}"},
            "trial_name": f"{IDENTIFIER[:32]}__r0001",
            "trials_dir": f"/delivery/{IDENTIFIER}-pass1",
            "agent_timeout_multiplier": None,
            "agent_setup_timeout_multiplier": 3.0,
            "agent": {"model_name": MODEL},
            "verifier": {},
            "artifacts": [],
            "job_id": "job-1",
        },
    ],
)
def test_config_key_order_variants_are_unchecked(qc, bundle: Path, config: dict[str, Any]) -> None:
    write_json(run_path(bundle) / "config.json", config)
    assert not levels(check(qc, bundle), "C5")


def test_missing_historical_verifier_mode_is_not_disagreement(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "result.json",
        lambda value: value.pop("verifier_environment_mode"),
    )
    assert "FAIL" not in levels(check(qc, bundle), "E3")


def test_empty_artifact_status_is_normal(qc, bundle: Path) -> None:
    assert not levels(check(qc, bundle), "E5")


def test_empty_nonrequired_data_file_is_normal(qc, bundle: Path) -> None:
    data = bundle / "environment" / "data"
    data.mkdir()
    (data / "empty.jsonl").write_text("", encoding="utf-8")
    assert "FAIL" not in levels(check(qc, bundle), "C7")


def test_placeholder_and_tbd_domain_words_are_not_markers(qc, bundle: Path) -> None:
    (bundle / "instruction.md").write_text(
        "Resolve each placeholder value; source values marked TBD are expected.\n",
        encoding="utf-8",
    )
    assert not levels(check(qc, bundle), "C9")


def test_p1_accepts_identical_artifacts_trajectory_copy(qc, bundle: Path) -> None:
    run = run_path(bundle)
    copy = run / "artifacts" / "logs" / "agent" / "trajectory.json"
    copy.parent.mkdir(parents=True)
    copy.write_bytes((run / "agent" / "trajectory.json").read_bytes())
    report = check(qc, bundle)
    assert not levels(report, "P1")
    assert report.status("P1") == "PASS"


def test_lowercase_todo_python_identifier_is_not_a_marker(qc, bundle: Path) -> None:
    path = bundle / "tests" / "test_output.py"
    path.write_text(path.read_text() + "\ntodo = []\nwhile todo:\n    todo.pop()\n", encoding="utf-8")
    assert not levels(check(qc, bundle), "C9")


def test_cached_judge_input_counts_as_consumed(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "report.json",
        lambda value: value.update(
            {
                "judge_usage": {
                    "input_tokens": 3,
                    "cache_creation_input_tokens": 11_400,
                    "cache_read_input_tokens": 0,
                    "output_tokens": 100,
                }
            }
        ),
    )
    assert not levels(check(qc, bundle), "B8")


def test_report_reward_one_cent_rounding_drift_is_allowed(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "reward.json",
        lambda value: value.update({"reward": 62.51}),
    )
    edit_json(
        run_path(bundle) / "verifier" / "reward_raw.json",
        lambda value: value.update({"reward": 0.6251}),
    )
    edit_json(
        run_path(bundle) / "verifier" / "reward-details.json",
        lambda value: value["reward"].update({"score": 0.6251}),
    )
    report = check(qc, bundle)
    assert "WARN" not in levels(report, "R6")


def test_ctrf_failed_untriggered_negative_is_correct(qc, bundle: Path) -> None:
    ctrf = json.loads((run_path(bundle) / "verifier" / "ctrf.json").read_text())
    negative = next(item for item in ctrf["results"]["tests"] if item["weight"] < 0)
    assert negative["status"] == "failed"
    assert not levels(check(qc, bundle), "R5")


def test_single_run_arm_is_valid_and_vacuously_checked(qc, bundle: Path) -> None:
    report = check(qc, bundle)
    assert report.status("A6") == qc.PASS
    assert report.status("E1") == qc.PASS
    assert not levels(report, "C1")


def test_host_paths_are_allowed_when_mask_group_disabled(qc, tmp_path: Path) -> None:
    bundle = build_bundle(tmp_path, masked=False)
    data = bundle / "environment" / "data"
    data.mkdir()
    (data / "source.txt").write_text("/Users/alice/private/source\n", encoding="utf-8")
    report = check(qc, bundle, mask=False)
    assert report.status("M3") == qc.SKIPPED
    assert "FAIL" not in levels(report, "M3")


def test_empty_rewardkit_judge_usage_is_legitimate(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "report.json",
        lambda value: value.update({"judge_usage": {}}),
    )
    report = check(qc, bundle)
    assert "FAIL" not in levels(report, "B3")
    assert report.status("B8") == qc.SKIPPED


def test_synthesized_reward_details_skip_criterion_checks(qc, bundle: Path) -> None:
    write_json(
        run_path(bundle) / "verifier" / "reward-details.json",
        {
            "reward": {
                "kind": "recorded",
                "score": 0.625,
                "aggregation": "recorded-result",
                "components": [],
                "synthesized": True,
                "source_files": ["result.json"],
                "note": "Recorded reward only.",
            }
        },
    )
    report = check(qc, bundle)
    for check_id in ("A5", "A7", "A8", "R2", "R3", "R4", "R5", "B3", "B9"):
        assert report.status(check_id) == qc.SKIPPED


def _integralize(node: Any) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "weight" and isinstance(value, float) and value.is_integer():
                node[key] = int(value)
            else:
                _integralize(value)
    elif isinstance(node, list):
        for value in node:
            _integralize(value)


def test_masker_run_metadata_normalization_is_clean(qc, bundle: Path) -> None:
    """Mirror mask_lib.normalize_run_metadata: the masked delivery must stay clean."""
    run = run_path(bundle)
    trial = json.loads((run / "result.json").read_text(encoding="utf-8"))["trial_name"]
    edit_json(run / "verifier" / "ctrf.json", lambda value: value["results"]["tool"].pop("version"))
    edit_json(run / "verifier" / "ctrf.json", _integralize)
    edit_json(run / "report.json", _integralize)
    edit_json(run / "config.json", lambda value: value.update({"trials_dir": f"/delivery/{IDENTIFIER}"}))
    edit_json(
        run / "result.json",
        lambda value: value.update({"trial_uri": f"file:///delivery/{IDENTIFIER}/{trial}"}),
    )
    report = check(qc, bundle)
    assert [finding for finding in report.findings if finding.level in {"FAIL", "WARN"}] == []


def _partial_credit_run(tmp_path: Path, reported_percentage: float) -> tuple[Path, dict[str, Any]]:
    run = tmp_path / "run_1"
    run.mkdir()
    tests = [
        {"name": "full_ledger_alpha", "weight": 5, "passed": True},
        {"name": "single_check", "weight": 3, "passed": True},
        {"name": "negative_hardcoded", "weight": -3, "passed": False},
    ]
    write_json(run / "report.json", {"pytest": {"tests": tests}, "test_weights_percentage": reported_percentage})
    unrounded_score = 5 * 0.82716 + 3 * 1.0
    details = {
        "reward": {
            "components": [
                {
                    "name": "test_output",
                    "detail": {
                        "score": unrounded_score,
                        "criteria": [
                            {"name": "full_ledger_alpha", "value": 0.8272, "weight": 5.0},
                            {"name": "single_check", "value": 1.0, "weight": 3.0},
                            {"name": "negative_hardcoded", "value": 0.0, "weight": -3.0},
                        ],
                    },
                }
            ]
        }
    }
    return run, details


def test_a7_accepts_partial_credit_test_values(qc, tmp_path: Path) -> None:
    run, details = _partial_credit_run(tmp_path, 89.2)
    report = qc.BundleReport(tmp_path)
    qc.check_recomputed_scores(run, details, report)
    assert "FAIL" not in levels(report, "A7")


def test_a7_rejects_boolean_collapsed_partial_credit(qc, tmp_path: Path) -> None:
    run, details = _partial_credit_run(tmp_path, 100.0)
    report = qc.BundleReport(tmp_path)
    qc.check_recomputed_scores(run, details, report)
    assert "FAIL" in levels(report, "A7")
