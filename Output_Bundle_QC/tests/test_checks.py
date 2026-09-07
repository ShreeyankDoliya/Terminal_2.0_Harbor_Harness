"""One test per check, each breaking exactly one thing in an otherwise clean bundle.

A check that never fires in a test is a check nobody has proven works. Six of
these were written after the fact for checks that had only ever been observed
returning zero findings on a healthy cohort -- which is indistinguishable from a
check that is silently broken.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import MODEL, build_bundle, build_run, levels

MIN_BYTES = 50_000
ARM = ("trajectories", "glm-5.3")


def check(qc, bundle: Path, **kwargs):
    return qc.check_bundle(bundle, MIN_BYTES, **kwargs)


def edit_json(path: Path, mutate) -> None:
    payload = json.loads(path.read_text())
    mutate(payload)
    path.write_text(json.dumps(payload, indent=2))


def run_path(bundle: Path, index: int = 1) -> Path:
    return bundle.joinpath(*ARM, f"run_{index}")


def test_clean_bundle_has_no_failures(qc, bundle):
    report = check(qc, bundle)
    assert not [f for f in report.findings if f.level in ("FAIL", "WARN")]


def test_clean_bundle_leaves_no_check_unrun(qc, bundle):
    report = check(qc, bundle)
    unrun = sorted(report.not_run())
    assert not unrun, f"these checks never executed on a clean bundle: {unrun}"


def test_a1_summary_disagreeing_with_reports(qc, bundle):
    edit_json(
        bundle.joinpath(*ARM, "pass_summary.json"),
        lambda s: s.update({"average_combined_score": 99.9}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A1")


def test_a2_score_disagreeing_with_report(qc, bundle):
    edit_json(
        run_path(bundle) / "verifier" / "score.json",
        lambda s: s.update({"final_reward": 12.34}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A2")


def test_a3_run_index_not_matching_folder(qc, bundle):
    edit_json(run_path(bundle) / "report.json", lambda r: r.update({"run_index": 7}))
    assert "FAIL" in levels(check(qc, bundle), "A3")


def test_a4_rubric_text_reworded_after_grading(qc, bundle):
    """The count still matches, so a count-only check passes. This is the exact
    gap that existed while A4 compared lengths only."""
    edit_json(
        bundle / "tests" / "rubric.json",
        lambda items: items[0].update({"criterion": "Agent reads at least one file"}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A4")


def test_a4_rubric_score_changed_after_grading(qc, bundle):
    edit_json(bundle / "tests" / "rubric.json", lambda items: items[1].update({"score": 5}))
    assert "FAIL" in levels(check(qc, bundle), "A4")


def test_a5_weighted_test_never_ran(qc, bundle):
    edit_json(bundle / "tests" / "test_weights.json", lambda w: w.update({"test_ghost": 3}))
    assert "FAIL" in levels(check(qc, bundle), "A5")


def test_a6_duplicate_trial_across_runs(qc, bundle):
    edit_json(
        run_path(bundle, 2) / "result.json",
        lambda r: r.update({"id": "trial-0001-uuid"}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A6")


def test_a7_hand_edited_score_is_caught(qc, bundle):
    """A2 cannot see this: report.json and score.json are edited together, so
    they agree with each other and disagree only with the rubric verdicts they
    are supposed to summarise."""
    for path in (
        run_path(bundle) / "report.json",
        run_path(bundle) / "verifier" / "score.json",
    ):
        edit_json(path, lambda p: p.update({"rubric_weights_percentage": 95.0}))
    assert "FAIL" in levels(check(qc, bundle), "A7")


def test_a8_score_sign_contradicts_polarity(qc, bundle):
    edit_json(
        bundle / "tests" / "rubric.json",
        lambda items: items[2].update({"score": 5}),
    )
    assert "FAIL" in levels(check(qc, bundle), "A8")


def test_b1_wrong_judge_model(qc, bundle):
    edit_json(
        run_path(bundle) / "report.json",
        lambda r: r.update({"judge_model": "claude-sonnet-4-6"}),
    )
    assert "FAIL" in levels(check(qc, bundle), "B1")


def test_b2_two_judges_across_arms(qc, tmp_path):
    bundle = build_bundle(tmp_path / "task", arms=(MODEL, "claude-opus-5"))
    for run in (bundle / "trajectories" / "claude-opus-5").glob("run_*"):
        edit_json(
            run / "report.json", lambda r: r.update({"judge_model": "claude-sonnet-4-6"})
        )
        edit_json(
            run / "verifier" / "score.json",
            lambda s: s.update({"judge_model": "claude-sonnet-4-6"}),
        )
    report = check(qc, bundle)
    assert "FAIL" in levels(report, "B2") or "FAIL" in levels(report, "B1")


@pytest.mark.parametrize(
    "field,value,expected",
    [
        ("test_weights_percentage", 0.0, "FAIL"),
        ("rubric_weights_percentage", 0.0, "FAIL"),
        ("test_weights_percentage", 100.0, "FAIL"),
        ("final_reward", 0.0, "FAIL"),
        ("final_reward", 100.0, "FAIL"),
        ("final_reward", -4.0, "WARN"),
    ],
)
def test_b5_degenerate_score_matrix(qc, bundle, field, value, expected):
    for path in (
        run_path(bundle) / "report.json",
        run_path(bundle) / "verifier" / "score.json",
    ):
        edit_json(path, lambda p: p.update({field: value}))
    assert expected in levels(check(qc, bundle), "B5")


@pytest.mark.parametrize(
    "field,value",
    [("test_weights_percentage", -3.0), ("rubric_weights_percentage", -3.0)],
)
def test_b5_negative_halves_are_allowed_silently(qc, bundle, field, value):
    for path in (
        run_path(bundle) / "report.json",
        run_path(bundle) / "verifier" / "score.json",
    ):
        edit_json(path, lambda p: p.update({field: value}))
    assert not [
        f for f in check(qc, bundle).findings if f.check == "B5" and field in f.message
    ]


@pytest.mark.parametrize(
    "runs,quota", [(1, 0), (2, 0), (3, 0), (4, 1), (7, 1), (8, 2), (16, 2)]
)
def test_b6_quota_ladder(qc, runs, quota):
    assert qc.rubric_saturation_quota(runs) == quota


def test_b6_over_quota_fails_earliest_and_keeps_final(qc, bundle):
    arm = bundle.joinpath(*ARM)
    for index in (1, 2, 3, 4):
        for path in (
            arm / f"run_{index}" / "report.json",
            arm / f"run_{index}" / "verifier" / "score.json",
        ):
            edit_json(path, lambda p: p.update({"rubric_weights_percentage": 100.0}))
    report = check(qc, bundle)
    failed = [f.message for f in report.findings if f.check == "B6" and f.level == "FAIL"]
    warned = [f.message for f in report.findings if f.check == "B6" and f.level == "WARN"]
    assert len(failed) == 2 and len(warned) == 2
    assert all("run_1" in m or "run_2" in m for m in failed)
    assert all("run_3" in m or "run_4" in m for m in warned)


def test_b7_truncated_judge_verdict(qc, bundle):
    def mark(payload):
        payload["rubric"][0]["truncation_affected"] = True

    edit_json(run_path(bundle) / "report.json", mark)
    report = check(qc, bundle)
    assert "FAIL" in levels(report, "B7")
    assert any("re-judg" in m.lower() for m in [f.message for f in report.findings])


def test_c1_single_capitalised_run_is_accepted(qc, tmp_path):
    bundle = build_bundle(
        tmp_path / "task", runs=1, layout="trajectory", run_dir_style="Run N"
    )
    report = check(qc, bundle)
    assert not levels(report, "C1")
    assert not report.not_run()


def test_c1_multiple_capitalised_runs_are_rejected(qc, tmp_path):
    bundle = build_bundle(
        tmp_path / "task", runs=3, layout="trajectory", run_dir_style="Run N"
    )
    assert "FAIL" in levels(check(qc, bundle), "C1")


def test_c1_non_contiguous_numbering(qc, bundle):
    target = bundle.joinpath(*ARM)
    (target / "run_8").rename(target / "run_9")
    assert "FAIL" in levels(check(qc, bundle), "C1")


def test_c2_missing_required_run_file(qc, bundle):
    (run_path(bundle) / "verifier" / "ctrf.json").unlink()
    assert "FAIL" in levels(check(qc, bundle), "C2")


def test_c3_leaked_intermediate(qc, bundle):
    (run_path(bundle) / "judge_response.txt").write_text("raw judge output\n")
    assert "FAIL" in levels(check(qc, bundle), "C3")


def test_c5_wrong_key_order(qc, bundle):
    path = run_path(bundle) / "verifier" / "score.json"
    payload = json.loads(path.read_text())
    path.write_text(json.dumps(dict(reversed(list(payload.items()))), indent=2))
    assert "FAIL" in levels(check(qc, bundle), "C5")


def test_c6_wrong_rubric_item_field_order(qc, bundle):
    def reverse_items(payload):
        payload["rubric"] = [
            dict(reversed(list(item.items()))) for item in payload["rubric"]
        ]

    edit_json(run_path(bundle) / "report.json", reverse_items)
    assert "FAIL" in levels(check(qc, bundle), "C6")


def test_c8_git_lfs_pointer_stub(qc, bundle):
    data = bundle / "environment" / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "ledger.csv").write_text(
        "version https://git-lfs.github.com/spec/v1\n"
        "oid sha256:abc123\nsize 10485760\n"
    )
    assert "FAIL" in levels(check(qc, bundle), "C8")


def test_d2_structure_md_must_not_ship(qc, bundle):
    (bundle / "STRUCTURE.md").write_text("# Bundle layout\n")
    assert "FAIL" in levels(check(qc, bundle), "D2")


@pytest.mark.parametrize(
    "authors",
    [
        "[]",
        '[{ email = "someone@example.com" }]',
        '[{ role = "", email = "someone@example.com" }]',
        '[{ role = "Task creator", email = "" }]',
    ],
)
def test_e2_author_shapes_that_must_fail(qc, bundle, authors):
    text = (bundle / "task.toml").read_text()
    start = text.index("authors = ")
    end = text.index("\n", start)
    (bundle / "task.toml").write_text(text[:start] + f"authors = {authors}" + text[end:])
    assert "FAIL" in levels(check(qc, bundle), "E2")


@pytest.mark.parametrize(
    "authors",
    [
        '[{ role = "Task creator", email = "a@example.com" }]',
        '[{ name = "A Person", email = "a@example.com" }]',
    ],
)
def test_e2_author_shapes_that_must_pass(qc, bundle, authors):
    text = (bundle / "task.toml").read_text()
    start = text.index("authors = ")
    end = text.index("\n", start)
    (bundle / "task.toml").write_text(text[:start] + f"authors = {authors}" + text[end:])
    assert not levels(check(qc, bundle), "E2")


def test_g1_packaged_bundle_diverging_from_raw_run(qc, bundle, tmp_path):
    """The defect class that got two bundles quarantined: the packaged copy is
    perfectly self-consistent and still disagrees with the run it came from."""
    raw = tmp_path / "raw" / "job" / "trial"
    build_run(raw, 1)
    raw_index = qc.build_raw_index(tmp_path / "raw")

    for path in (
        run_path(bundle) / "report.json",
        run_path(bundle) / "verifier" / "score.json",
    ):
        edit_json(path, lambda p: p.update({"rubric_weights_percentage": 41.0}))
    edit_json(
        run_path(bundle) / "report.json",
        lambda p: p.update({"final_reward": round((p["test_weights_percentage"] + 41.0) / 2, 2)}),
    )
    report = check(qc, bundle, raw_index=raw_index)
    assert "FAIL" in levels(report, "G1")


def test_g1_without_raw_reports_skip_not_pass(qc, bundle):
    report = check(qc, bundle)
    assert report.status("G1") == qc.SKIPPED
