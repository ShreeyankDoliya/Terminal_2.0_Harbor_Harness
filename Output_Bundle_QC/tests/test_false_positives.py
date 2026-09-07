"""Locks the ten false positives that were found and fixed by measuring the cohort.

Each of these once fired on a CORRECT bundle. Every one was removed only after
measuring real data, and the measurement is recorded in the test name and body
so nobody has to rediscover it.

These tests are the reason the gate can be trusted. A check that cries wolf on
correct work teaches people to route around the gate, which is strictly worse
than having no gate: the failures stop being read at all.

If one of these starts failing, the fix is almost never "update the test".
"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import build_bundle, levels, messages

MIN_BYTES = 50_000


def check(qc, bundle: Path, **kwargs):
    return qc.check_bundle(bundle, MIN_BYTES, **kwargs)


def edit_json(path: Path, mutate) -> None:
    payload = json.loads(path.read_text())
    mutate(payload)
    path.write_text(json.dumps(payload, indent=2))


def test_empty_justification_on_passed_item_is_not_a_defect(qc, bundle):
    """Measured: 8,256 graded items. passed=False ALWAYS has a justification
    (4,241), passed=True ALWAYS empty (4,015). Zero exceptions. It is harness
    convention, confirmed by the official packager, which strips justification
    from any item that is not explicitly failed. Flagging it produced 399
    false positives."""
    report = check(qc, bundle)
    assert not [f for f in report.findings if "justification" in f.message.lower()]


def test_missing_justification_on_failed_item_still_reported(qc, bundle):
    run = bundle / "trajectories" / "glm-5.3" / "run_1"
    edit_json(
        run / "report.json",
        lambda r: [
            item.update({"justification": ""})
            for item in r["rubric"]
            if item["passed"] is False
        ],
    )
    report = check(qc, bundle)
    assert any(
        "justification" in m.lower() for m in messages(report, "B3")
    ), "a penalty with no stated reason must still be reported"


def test_exception_with_real_results_warns_but_does_not_block(qc, bundle):
    """Measured: 14 runs recorded PermissionError while keeping real scores
    (test 8.62, rubric 70.43, 5 passed / 17 failed pytest). The error hit a log
    write on the grading host AFTER verification. Failing on the presence of an
    exception would have condemned 14 sound runs."""
    run = bundle / "trajectories" / "glm-5.3" / "run_1"
    edit_json(
        run / "result.json",
        lambda r: r.update(
            {
                "exception_info": {
                    "exception_type": "PermissionError",
                    "exception_message": "[Errno 13] Permission denied: '/home/ec2-user/logs'",
                }
            }
        ),
    )
    report = check(qc, bundle)
    assert "WARN" in levels(report, "B4")
    assert "FAIL" not in levels(report, "B4")


def test_exception_with_nothing_produced_does_block(qc, bundle):
    run = bundle / "trajectories" / "glm-5.3" / "run_1"
    edit_json(
        run / "result.json",
        lambda r: r.update(
            {"exception_info": {"exception_type": "NetworkConnectionError"}}
        ),
    )

    def zero_out(payload):
        payload["test_weights_percentage"] = 0.0
        payload["rubric_weights_percentage"] = 0.0
        payload["final_reward"] = 0.0
        payload["pytest"]["passed"] = 0
        for test in payload["pytest"]["tests"]:
            test["passed"] = False
        for item in payload["rubric"]:
            item["passed"] = item["is_positive"] is False

    edit_json(run / "report.json", zero_out)
    report = check(qc, bundle)
    assert "FAIL" in levels(report, "B4")


def test_runs_out_of_started_at_order_is_not_reported(qc, tmp_path):
    """Measured: the bundle designated as the structural reference has its own
    runs in scrambled time order, and chronological ordering fired on 46 of 50
    arms. A rule the reference does not follow is not a rule. E1 flags only
    strictly-descending-by-score, which is the actual cherry-picking tell."""
    bundle = build_bundle(tmp_path / "task")
    arm = bundle / "trajectories" / "glm-5.3"
    for index, run in enumerate(sorted(arm.glob("run_*")), start=1):
        edit_json(
            run / "result.json",
            lambda r, i=index: r.update({"started_at": f"2026-09-{20 - i:02d}T10:00:00"}),
        )
    report = check(qc, bundle)
    assert not levels(report, "E1")


def test_descending_by_score_layout_is_reported(qc, bundle):
    arm = bundle / "trajectories" / "glm-5.3"
    runs = sorted(arm.glob("run_*"), key=lambda p: int(p.name.split("_")[1]))
    for index, run in enumerate(runs):
        value = 90.0 - index * 10
        edit_json(
            run / "report.json",
            lambda r, v=value: r.update({"final_reward": v}),
        )
        edit_json(
            run / "verifier" / "score.json",
            lambda s, v=value: s.update({"final_reward": v}),
        )
    report = check(qc, bundle)
    assert "WARN" in levels(report, "E1")


def test_ordinary_judge_prose_containing_not_evaluated_is_not_a_dead_judge(qc, bundle):
    """Measured: 'which subsequent rules were not evaluated' appeared in the
    justification of a perfectly healthy gpt-5.6-sol run (rubric 19.51). A bare
    substring match on 'not evaluated' flagged it as a hung judge."""
    run = bundle / "trajectories" / "glm-5.3" / "run_1"

    def reword(payload):
        for item in payload["rubric"]:
            if item["passed"] is False:
                item["justification"] = (
                    "R2 was not satisfied, which meant subsequent rules were "
                    "not evaluated against the final answer."
                )

    edit_json(run / "report.json", reword)
    report = check(qc, bundle)
    assert not levels(report, "B3")


def test_declared_dead_judge_is_still_caught(qc, bundle):
    run = bundle / "trajectories" / "glm-5.3" / "run_1"
    edit_json(
        run / "report.json",
        lambda r: r.update({"judge_model": "gpt-5.6-sol (SKIPPED)"}),
    )
    report = check(qc, bundle)
    assert "FAIL" in levels(report, "B3") + levels(report, "B1")


def test_agent_timeout_multiplier_is_not_drift(qc, bundle):
    """Measured from harbor source: agent_timeout_multiplier (execution) and
    agent_setup_timeout_multiplier (setup) are two separate co-existing
    settings added in the same commit, not old-vs-new names. An earlier version
    of E3 reported one as 'the older key'."""
    run = bundle / "trajectories" / "glm-5.3" / "run_1"
    edit_json(
        run / "config.json",
        lambda c: c.update({"agent_timeout_multiplier": None}),
    )
    report = check(qc, bundle)
    assert not [f for f in report.findings if "timeout_multiplier" in f.message]


def test_verifier_mode_absent_is_not_a_disagreement(qc, bundle):
    """Measured: verifier_environment_mode was added to the harness on
    2026-07-21. 206 of 400 cohort runs predate it and omit it entirely, while
    194 carry it and all 194 agree. Absence is not disagreement."""
    run = bundle / "trajectories" / "glm-5.3" / "run_1"
    edit_json(
        run / "result.json",
        lambda r: r.pop("verifier_environment_mode", None),
    )
    report = check(qc, bundle)
    assert "FAIL" not in levels(report, "E3")


def test_verifier_mode_disagreement_is_reported(qc, bundle):
    run = bundle / "trajectories" / "glm-5.3" / "run_1"
    edit_json(
        run / "result.json",
        lambda r: r.update({"verifier_environment_mode": "shared"}),
    )
    report = check(qc, bundle)
    assert "FAIL" in levels(report, "E3")


def test_empty_artifact_status_is_normal(qc, bundle):
    """Measured: 400 of 400 cohort runs carry exactly one entry with
    status 'empty' -- the /logs/artifacts convention directory the harness
    always injects and agents rarely write to. Treating it as a defect would
    fail the entire cohort while pointing at nothing."""
    report = check(qc, bundle)
    assert not levels(report, "E5")


def test_failed_artifact_status_is_reported(qc, bundle):
    run = bundle / "trajectories" / "glm-5.3" / "run_1"
    edit_json(
        run / "artifacts" / "manifest.json",
        lambda entries: entries.append(
            {
                "source": "/app/out/window.py",
                "destination": "artifacts/app/out/window.py",
                "type": "file",
                "status": "failed",
                "service": None,
            }
        ),
    )
    report = check(qc, bundle)
    assert "FAIL" in levels(report, "E5")


def test_deliberately_empty_data_file_is_not_reported(qc, bundle):
    """Measured: 7c7a8b23/environment/data/frames_batch_07.jsonl is zero bytes
    on purpose -- tests/test_output.py references it three times as the
    expected empty-batch input. C7 covers required files only."""
    data = bundle / "environment" / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "frames_batch_07.jsonl").write_text("")
    report = check(qc, bundle)
    assert not levels(report, "C7")


def test_empty_required_file_is_reported(qc, bundle):
    (bundle / "trajectories" / "glm-5.3" / "run_1" / "agent" / "trajectory.json").write_text("")
    report = check(qc, bundle)
    assert "FAIL" in levels(report, "C7")


def test_word_placeholder_in_domain_prose_is_not_a_marker(qc, bundle):
    """Measured: all four cohort hits for 'placeholder'/'TBD' were ordinary
    domain prose, e.g. 'the frame index column holds a dump-local placeholder'.
    C9 matches only TODO/FIXME/XXX/HACK/lorem ipsum."""
    (bundle / "README.md").write_text(
        "# Synthetic task\n\n"
        "The frame index column holds a dump-local placeholder that the agent "
        "must resolve. Values marked TBD in the source are expected.\n"
    )
    report = check(qc, bundle)
    assert not levels(report, "C9")


def test_real_authoring_marker_is_reported(qc, bundle):
    (bundle / "instruction.md").write_text("Reconcile the ledger.\n\nTODO: add the edge cases\n")
    report = check(qc, bundle)
    assert "WARN" in levels(report, "C9") or "FAIL" in levels(report, "C9")


def test_cached_judge_prompt_is_not_an_empty_transcript(qc, bundle):
    """Measured: eight 0dca64cf opus runs report input_tokens=3 against
    200-370 KB trajectories, because the prompt arrived through Anthropic's
    prompt cache and is billed under cache_creation_input_tokens (~11,400).
    Their justifications quote the transcript in detail. B8 sums all four token
    fields and fires only on exactly zero."""
    run = bundle / "trajectories" / "glm-5.3" / "run_1"
    edit_json(
        run / "report.json",
        lambda r: r.update(
            {
                "judge_usage": {
                    "input_tokens": 3,
                    "cache_creation_input_tokens": 11_400,
                    "cache_read_input_tokens": 0,
                    "output_tokens": 2_100,
                }
            }
        ),
    )
    report = check(qc, bundle)
    assert not levels(report, "B8")


def test_judge_that_consumed_nothing_is_reported(qc, bundle):
    run = bundle / "trajectories" / "glm-5.3" / "run_1"
    edit_json(
        run / "report.json",
        lambda r: r.update({"judge_usage": {"input_tokens": 0, "output_tokens": 0}}),
    )
    report = check(qc, bundle)
    assert "FAIL" in levels(report, "B8")
