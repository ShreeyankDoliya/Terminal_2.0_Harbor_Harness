from __future__ import annotations

import json
import importlib
from pathlib import Path
from typing import Any

import pytest

fixtures = importlib.import_module("conftest")
IDENTIFIER = fixtures.IDENTIFIER
MODEL = fixtures.MODEL
SLUG = fixtures.SLUG
build_bundle = fixtures.build_bundle
check = fixtures.check
edit_json = fixtures.edit_json
levels = fixtures.levels
messages = fixtures.messages
run_path = fixtures.run_path
write_json = fixtures.write_json


def test_clean_bundle_has_only_documented_skips(qc, bundle: Path) -> None:
    report = check(qc, bundle)
    assert not [finding for finding in report.findings if finding.level in {"FAIL", "WARN"}]
    assert report.not_run() == []
    assert report.status("M4") == qc.SKIPPED


def test_a1_detects_stale_summary(qc, bundle: Path) -> None:
    edit_json(
        bundle / "trajectories" / MODEL / "pass_summary.json",
        lambda value: value.update({"average_combined_score": 99.0}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A1")


def test_a2_detects_non_projection_score(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "score.json",
        lambda value: value.update({"final_reward": 1.0}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A2")


def test_a3_detects_usage_index_drift(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "trajectory_usage.json",
        lambda value: value[0]["_diagnostics"].update({"run_index": 4}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A3")


def test_a4_detects_judge_mapping_drift(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "report.json",
        lambda value: value["rubric"][0].update({"type": "task completion"}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A4")


def test_a5_detects_cross_channel_weight_drift(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "ctrf.json",
        lambda value: value["results"]["tests"][0].update({"weight": 3.0}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A5")


def test_a6_detects_duplicate_trials(qc, tmp_path: Path) -> None:
    bundle = build_bundle(tmp_path, runs=2)
    first = json.loads((run_path(bundle, index=1) / "result.json").read_text())
    edit_json(
        run_path(bundle, index=2) / "result.json",
        lambda value: value.update({"id": first["id"]}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A6")


def test_a7_detects_unrecomputed_report(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "report.json",
        lambda value: value.update({"test_weights_percentage": 44.0}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A7")


def test_a8_detects_reward_verdict_drift(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "reward-details.json",
        lambda value: value["reward"]["components"][0]["detail"]["criteria"][0].update(
            {"value": 0.0}
        ),
    )
    assert "FAIL" in levels(check(qc, bundle), "A8")


def test_r1_detects_bad_rescale(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "reward.json",
        lambda value: value.update({"reward": 12.0}),
    )
    assert "FAIL" in levels(check(qc, bundle), "R1")


def test_r2_detects_bad_group_score(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "reward-details.json",
        lambda value: value["reward"].update({"score": 0.1}),
    )
    assert "FAIL" in levels(check(qc, bundle), "R2")


def test_r3_detects_bad_channel_weight(qc, bundle: Path) -> None:
    reward_toml = bundle / "tests" / "reward.toml"
    reward_toml.write_text(
        reward_toml.read_text().replace("0.0625, judge = 0.0625", "0.05, judge = 0.0625"),
        encoding="utf-8",
    )
    assert "FAIL" in levels(check(qc, bundle), "R3")


def test_r4_detects_judge_criterion_drift(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "reward-details.json",
        lambda value: value["reward"]["components"][0]["detail"]["criteria"][0].update(
            {"id": "R99"}
        ),
    )
    assert "FAIL" in levels(check(qc, bundle), "R4")


def test_r5_detects_ctrf_summary_drift(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "ctrf.json",
        lambda value: value["results"]["summary"].update({"weighted_percentage": 12.0}),
    )
    assert "FAIL" in levels(check(qc, bundle), "R5")


def test_r6_warns_on_customer_reward_divergence(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "report.json",
        lambda value: value.update({"final_reward": 60.0}),
    )
    assert "WARN" in levels(check(qc, bundle), "R6")


def test_b1_detects_unpinned_judge(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "report.json",
        lambda value: value.update({"judge_model": "gpt-4"}),
    )
    assert "FAIL" in levels(check(qc, bundle), "B1")


def test_b2_detects_cross_arm_judges(qc, tmp_path: Path) -> None:
    bundle = build_bundle(tmp_path, arms=(MODEL, "claude-opus-5"))
    edit_json(
        run_path(bundle, "claude-opus-5") / "report.json",
        lambda value: value.update({"judge_model": "other-judge"}),
    )
    assert "FAIL" in levels(check(qc, bundle), "B2")


def test_b3_detects_empty_judge_evidence(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "reward-details.json",
        lambda value: value["reward"]["components"][0]["detail"].update({"judge_output": ""}),
    )
    assert "FAIL" in levels(check(qc, bundle), "B3")


def test_b4_detects_infrastructure_zero(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "result.json",
        lambda value: value.update({"exception_info": {"exception_type": "NetworkError"}}),
    )

    def zero(value: Any) -> None:
        assert isinstance(value, dict)
        value["test_weights_percentage"] = 0.0
        value["rubric_weights_percentage"] = 0.0
        value["final_reward"] = 0.0
        value["pytest"]["passed"] = 0

    edit_json(run_path(bundle) / "report.json", zero)
    assert "FAIL" in levels(check(qc, bundle), "B4")


def test_b5_detects_degenerate_score(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "report.json",
        lambda value: value.update({"final_reward": 0.0}),
    )
    assert "FAIL" in levels(check(qc, bundle), "B5")


def test_b6_enforces_rubric_100_quota(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "report.json",
        lambda value: value.update({"rubric_weights_percentage": 100.0}),
    )
    assert "FAIL" in levels(check(qc, bundle), "B6")


def test_b7_detects_truncation(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "report.json",
        lambda value: value["rubric"][0].update({"truncation_affected": True}),
    )
    assert "FAIL" in levels(check(qc, bundle), "B7")


def test_b8_detects_recorded_zero_input(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "report.json",
        lambda value: value.update({"judge_usage": {"input_tokens": 0, "output_tokens": 10}}),
    )
    assert "FAIL" in levels(check(qc, bundle), "B8")


def test_b9_detects_non_batched_judge(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "verifier" / "reward-details.json",
        lambda value: value["reward"]["components"][0]["detail"]["judge"].update(
            {"mode": "individual"}
        ),
    )
    assert "FAIL" in levels(check(qc, bundle), "B9")


def test_b10_rejects_non_allowlisted_arm(qc, tmp_path: Path) -> None:
    bundle = build_bundle(tmp_path, arms=("claude-opus-5-5",))
    assert "FAIL" in levels(check(qc, bundle), "B10")


@pytest.mark.parametrize("name", ["extra.txt", "README.md"])
def test_c0_detects_extra_root_entry(qc, bundle: Path, name: str) -> None:
    (bundle / name).write_text("extra\n", encoding="utf-8")
    assert "FAIL" in levels(check(qc, bundle), "C0")


def test_c0_names_retired_rubric_file(qc, bundle: Path) -> None:
    write_json(bundle / "tests" / "rubric.json", [])
    report = check(qc, bundle)
    assert "FAIL" in levels(report, "C0")
    assert any("retired" in finding.message for finding in report.findings if finding.check == "C0")


def test_c1_rejects_capitalized_run(qc, bundle: Path) -> None:
    arm = bundle / "trajectories" / MODEL
    (arm / "run_1").rename(arm / "Run 1")
    assert "FAIL" in levels(check(qc, bundle), "C1")


def test_c2_detects_missing_run_evidence(qc, bundle: Path) -> None:
    (run_path(bundle) / "verifier" / "ctrf.json").unlink()
    assert "FAIL" in levels(check(qc, bundle), "C2")


def test_c3_detects_leaked_intermediate(qc, bundle: Path) -> None:
    (run_path(bundle) / "judge_response.txt").write_text("raw\n", encoding="utf-8")
    assert "FAIL" in levels(check(qc, bundle), "C3")


def test_c5_detects_wrong_machine_key_order(qc, bundle: Path) -> None:
    path = run_path(bundle) / "verifier" / "score.json"
    value = json.loads(path.read_text())
    write_json(path, dict(reversed(tuple(value.items()))))
    assert "FAIL" in levels(check(qc, bundle), "C5")


def test_c6_detects_pytest_item_order(qc, bundle: Path) -> None:
    def reverse(value: Any) -> None:
        assert isinstance(value, dict)
        item = value["pytest"]["tests"][0]
        value["pytest"]["tests"][0] = dict(reversed(tuple(item.items())))

    edit_json(run_path(bundle) / "report.json", reverse)
    assert "FAIL" in levels(check(qc, bundle), "C6")


def test_c7_detects_empty_required_file(qc, bundle: Path) -> None:
    (bundle / "instruction.md").write_text("", encoding="utf-8")
    assert "FAIL" in levels(check(qc, bundle), "C7")


def test_c8_detects_lfs_pointer(qc, bundle: Path) -> None:
    data = bundle / "environment" / "data"
    data.mkdir()
    (data / "ledger.csv").write_text(
        "version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 123\n",
        encoding="utf-8",
    )
    assert "FAIL" in levels(check(qc, bundle), "C8")


def test_c9_warns_on_authoring_marker(qc, bundle: Path) -> None:
    (bundle / "instruction.md").write_text("Reconcile it. TODO: finish.\n", encoding="utf-8")
    assert "WARN" in levels(check(qc, bundle), "C9")


def test_e1_warns_on_best_first_order(qc, tmp_path: Path) -> None:
    bundle = build_bundle(tmp_path, runs=3)
    for index, score in enumerate((90.0, 60.0, 30.0), start=1):
        edit_json(
            run_path(bundle, index=index) / "report.json",
            lambda value, score=score: value.update({"final_reward": score}),
        )
    assert "WARN" in levels(check(qc, bundle), "E1")


def test_e2_rejects_non_ethara_author(qc, bundle: Path) -> None:
    path = bundle / "task.toml"
    path.write_text(path.read_text().replace("@ethara.ai", "@example.com"), encoding="utf-8")
    assert "FAIL" in levels(check(qc, bundle), "E2")


def test_e3_detects_verifier_mode_drift(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "result.json",
        lambda value: value.update({"verifier_environment_mode": "shared"}),
    )
    assert "FAIL" in levels(check(qc, bundle), "E3")


def test_e4_warns_on_small_trajectory(qc, bundle: Path) -> None:
    write_json(run_path(bundle) / "agent" / "trajectory.json", {"steps": []})
    assert "WARN" in levels(check(qc, bundle), "E4")


def test_e5_detects_failed_artifact_collection(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "artifacts" / "manifest.json",
        lambda value: value.append({"source": "/app/out", "status": "failed"}),
    )
    assert "FAIL" in levels(check(qc, bundle), "E5")


def test_p1_detects_instruction_edited_after_run(qc, bundle: Path) -> None:
    run = run_path(bundle)
    copy = run / "artifacts" / "logs" / "agent" / "trajectory.json"
    copy.parent.mkdir(parents=True)
    copy.write_bytes((run / "agent" / "trajectory.json").read_bytes())
    (bundle / "instruction.md").write_text("Reconcile the ledger to the cent.\n", encoding="utf-8")
    report = check(qc, bundle)
    assert levels(report, "P1") == ["FAIL"]
    assert "line 1 col 21" in messages(report, "P1")[0]


def test_p1_detects_stale_artifacts_copy(qc, bundle: Path) -> None:
    copy = run_path(bundle) / "artifacts" / "logs" / "agent" / "trajectory.json"
    write_json(copy, {"steps": [{"step_id": 1, "source": "user", "message": "Reconcile another ledger.\n"}]})
    report = check(qc, bundle)
    assert levels(report, "P1") == ["FAIL"]
    assert "artifacts/logs/agent/trajectory.json" in messages(report, "P1")[0]


def test_p1_detects_missing_user_prompt(qc, bundle: Path) -> None:
    write_json(run_path(bundle) / "agent" / "trajectory.json", {"steps": [{"source": "agent", "message": "done"}]})
    assert "FAIL" in levels(check(qc, bundle), "P1")


def test_raw_source_comparison_is_absent(qc) -> None:
    assert "G1" not in {spec.check for spec in qc.CATALOG}
    assert not hasattr(qc, "build_raw_index")
    with pytest.raises(SystemExit):
        qc.build_parser().parse_args([".", "--raw", "../Output"])


def test_m1_rejects_unmasked_directory(qc, tmp_path: Path) -> None:
    bundle = build_bundle(tmp_path, masked=False)
    assert "FAIL" in levels(check(qc, bundle), "M1")


def test_m2_detects_masked_identity_drift(qc, bundle: Path) -> None:
    path = bundle / "task.toml"
    path.write_text(path.read_text().replace(IDENTIFIER, "wrong-name"), encoding="utf-8")
    assert "FAIL" in levels(check(qc, bundle), "M2")


def _set_trial_name(bundle: Path, name: str) -> None:
    run = run_path(bundle)
    for file_name in ("config.json", "result.json"):
        edit_json(run / file_name, lambda data: data.__setitem__("trial_name", name))


@pytest.mark.parametrize("suffix", ["regrade_r13_2", "h9rEqkp", "r1"])
def test_m2_accepts_any_trial_suffix(qc, bundle: Path, suffix: str) -> None:
    _set_trial_name(bundle, f"{IDENTIFIER[:32]}__{suffix}")
    assert "FAIL" not in levels(check(qc, bundle), "M2")


@pytest.mark.parametrize(
    "name",
    [
        f"{SLUG}__h9rEqkp",
        f"{IDENTIFIER}__VCGpBak",
        f"{IDENTIFIER[:32]}__",
        f"{IDENTIFIER[:32]}",
    ],
)
def test_m2_rejects_unmasked_trial_prefix(qc, bundle: Path, name: str) -> None:
    _set_trial_name(bundle, name)
    assert "FAIL" in levels(check(qc, bundle), "M2")


def test_m3_detects_host_path_in_binary_scan(qc, bundle: Path) -> None:
    data = bundle / "environment" / "data"
    data.mkdir()
    (data / "blob.bin").write_bytes(b"prefix\x00/Users/alice/private/task suffix")
    assert "FAIL" in levels(check(qc, bundle), "M3")


def test_m3_detects_linux_home_path_in_run_metadata(qc, bundle: Path) -> None:
    edit_json(
        run_path(bundle) / "config.json",
        lambda value: value.update({"trials_dir": "/home/alice/jobs/run"}),
    )
    assert "FAIL" in levels(check(qc, bundle), "M3")


def test_m3_ignores_linux_home_path_in_task_content(qc, bundle: Path) -> None:
    data = bundle / "environment" / "data"
    data.mkdir()
    (data / "catalog.tsv").write_text("share\t/home/shared/Finance/Payroll/q3.xlsx\n", encoding="utf-8")
    assert "FAIL" not in levels(check(qc, bundle), "M3")


def test_m3_ignores_container_tmp_paths(qc, bundle: Path) -> None:
    (bundle / "instruction.md").write_text("Write scratch files under /tmp/work and /var/tmp only.\n", encoding="utf-8")
    assert "FAIL" not in levels(check(qc, bundle), "M3")


def test_m4_detects_original_slug_variant(qc, bundle: Path) -> None:
    (bundle / "instruction.md").write_text(f"Internal name: {SLUG}\n", encoding="utf-8")
    assert "FAIL" in levels(check(qc, bundle, slug=SLUG), "M4")
