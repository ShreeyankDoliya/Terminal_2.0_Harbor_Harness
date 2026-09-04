"""Tests for scripts/build_trajectory_usage.py — Finance payload assembly."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from build_trajectory_usage import (  # noqa: E402
    SENT_MARKER_NAME,
    USAGE_API_URL_ENV,
    USAGE_AUTH_VALUE_ENV,
    TrajectoryMetrics,
    load_sent_ids,
    post_records,
    record_sent,
    build_judge_lines,
    build_record,
    build_records,
    warn_about_gaps,
)
from claude_oauth.project import BudgetContext, ProjectContext  # noqa: E402

FINAL_METRICS = {
    "total_prompt_tokens": 219990,
    "total_completion_tokens": 8739,
    "total_cached_tokens": 174952,
    "total_cost_usd": 0.58643475,
    "total_steps": 7,
    "extra": {
        "service_tiers": ["standard"],
        "total_cache_creation_input_tokens": 44235,
        "total_cache_read_input_tokens": 174952,
    },
}

TRIAL_CONFIG = {
    "task": {"path": "dataset/55c08684"},
    "trial_name": "55c08684__HkhpeN4",
    "agent": {"name": "claude-code", "model_name": "claude-opus-4-8"},
    "job_id": "8726453f-97a4-4fa3-91ab-c8f062f60302",
}

JUDGE_USAGE = {
    "input_tokens": 12345,
    "output_tokens": 678,
    "cache_creation_input_tokens": 100,
    "cache_read_input_tokens": 900,
}

FULL_PROJECT = ProjectContext(
    project_id="Anubis", project_type="technical", team_type="projects"
)
RFP_BUDGET = BudgetContext(budget_type="rfp", rfp_sub_type="testing")


def _make_trial(
    tmp_path: Path,
    *,
    final_metrics: dict | None = FINAL_METRICS,
    report: dict | None = None,
) -> Path:
    trial = tmp_path / "job" / "trajectory" / "Run 1"
    (trial / "agent").mkdir(parents=True)
    (trial / "config.json").write_text(json.dumps(TRIAL_CONFIG))
    if final_metrics is not None:
        (trial / "agent" / "trajectory.json").write_text(
            json.dumps({"final_metrics": final_metrics})
        )
    if report is not None:
        (trial / "report.json").write_text(json.dumps(report))
    return trial


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    monkeypatch.setattr("claude_oauth.project._CONF_PATH", tmp_path / "absent.env")
    for var in (
        "ANUBIS_PROJECT_ID",
        "ANUBIS_PROJECT_TYPE",
        "ANUBIS_TEAM_TYPE",
        "ANUBIS_BUDGET_TYPE",
        "ANUBIS_RFP_SUB_TYPE",
        "ANUBIS_PRODUCTION_MODE",
        "ANUBIS_SUBSCRIPTION_ID",
    ):
        monkeypatch.delenv(var, raising=False)


# ---------------------------------------------------------------------------
# TrajectoryMetrics
# ---------------------------------------------------------------------------


def test_metrics_read_from_final_metrics(tmp_path):
    m = TrajectoryMetrics.from_trial_dir(_make_trial(tmp_path))
    assert m.input_tokens == 219990
    assert m.output_tokens == 8739
    assert m.cost_usd == 0.58643475
    assert m.cache_read_tokens == 174952
    assert m.cache_creation_tokens == 44235
    assert m.steps == 7


def test_metrics_fall_back_to_collapsed_cache_total(tmp_path):
    """Adapters other than claude-code emit no split; total_cached_tokens stands in."""
    fm = {k: v for k, v in FINAL_METRICS.items() if k != "extra"}
    m = TrajectoryMetrics.from_trial_dir(_make_trial(tmp_path, final_metrics=fm))
    assert m.cache_read_tokens == 174952
    assert m.cache_creation_tokens is None


def test_metrics_missing_trajectory_is_empty_not_zero(tmp_path):
    m = TrajectoryMetrics.from_trial_dir(_make_trial(tmp_path, final_metrics=None))
    assert m.is_empty
    assert m.input_tokens is None
    assert m.cost_usd is None


def test_metrics_tolerate_garbage_types(tmp_path):
    m = TrajectoryMetrics.from_trial_dir(
        _make_trial(
            tmp_path, final_metrics={"total_prompt_tokens": "lots", "extra": []}
        )
    )
    assert m.input_tokens is None
    assert m.cache_creation_tokens is None


def test_booleans_are_not_treated_as_numbers(tmp_path):
    m = TrajectoryMetrics.from_trial_dir(
        _make_trial(tmp_path, final_metrics={"total_prompt_tokens": True})
    )
    assert m.input_tokens is None


# ---------------------------------------------------------------------------
# judge_lines
# ---------------------------------------------------------------------------


def test_judge_lines_from_report(tmp_path):
    trial = _make_trial(
        tmp_path,
        report={"judge_model": "claude-sonnet-4-6", "judge_usage": JUDGE_USAGE},
    )
    lines = build_judge_lines(trial)
    assert len(lines) == 1
    assert lines[0]["model_name"] == "claude-sonnet-4-6"
    assert lines[0]["judge_input_tokens"] == 12345
    assert lines[0]["judge_output_tokens"] == 678
    assert lines[0]["judge_input_cache_tokens"] == 900   # reads
    assert lines[0]["judge_output_cache_tokens"] == 100  # writes


def test_judge_lines_empty_when_usage_absent(tmp_path):
    """Trials graded before usage capture must yield [], not a zero-filled line."""
    trial = _make_trial(
        tmp_path, report={"model": "claude-opus-4-8", "final_reward": 90.9}
    )
    assert build_judge_lines(trial) == []


def test_judge_lines_empty_without_report(tmp_path):
    assert build_judge_lines(_make_trial(tmp_path)) == []


def test_judge_lines_falls_back_to_model_label(tmp_path):
    trial = _make_trial(
        tmp_path, report={"model": "label-only", "judge_usage": JUDGE_USAGE}
    )
    assert build_judge_lines(trial)[0]["model_name"] == "label-only"


# ---------------------------------------------------------------------------
# build_record — every schema field
# ---------------------------------------------------------------------------


def test_record_contains_every_documented_field(tmp_path):
    record = build_record(
        _make_trial(tmp_path, report={"judge_model": "j", "judge_usage": JUDGE_USAGE}),
        project=FULL_PROJECT,
        budget=RFP_BUDGET,
        subscription_id="SUB-98765",
        generated_at="2026-08-11T12:00:00+05:30",
        include_diagnostics=False,
    )
    assert set(record) == {
        "project_id",
        "project_type",
        "task_id",
        "trajectory_id",
        "team_type",
        "budget_type",
        "rfp_sub_type",
        "production_mode",
        "is_phase_based",
        "generated_at",
        "model_name",
        "trajectory_input_tokens",
        "trajectory_output_tokens",
        "trajectory_input_cache_tokens",
        "trajectory_output_cache_tokens",
        "trajectory_cost_usd",
        "subscription_id",
        "judge_lines",
    }


def test_record_values_come_from_the_run(tmp_path):
    record = build_record(
        _make_trial(tmp_path),
        project=FULL_PROJECT,
        budget=RFP_BUDGET,
        subscription_id="SUB-98765",
    )
    assert record["trajectory_input_tokens"] == 219990
    assert record["trajectory_output_tokens"] == 8739
    assert record["trajectory_input_cache_tokens"] == 174952
    assert record["trajectory_cost_usd"] == 0.58643475
    assert record["model_name"] == "claude-opus-4-8"
    assert record["trajectory_id"] == "55c08684__HkhpeN4"
    assert record["subscription_id"] == "SUB-98765"


def test_output_cache_tokens_carry_the_cache_write_count(tmp_path):
    """Two cache slots, two Anthropic numbers: reads in, writes out.

    Was previously hardcoded to 0 on the grounds that "output cache tokens"
    has no literal counterpart. That dropped a real measurement; the write
    count now fills the second slot instead of being confined to _diagnostics.
    """
    record = build_record(
        _make_trial(tmp_path), project=FULL_PROJECT, budget=RFP_BUDGET
    )
    assert record["trajectory_input_cache_tokens"] == 174952   # reads
    assert record["trajectory_output_cache_tokens"] == 44235   # writes
    assert record["_diagnostics"]["trajectory_cache_creation_tokens"] == 44235


def test_cache_write_mapping_can_be_turned_off(tmp_path):
    record = build_record(
        _make_trial(tmp_path),
        project=FULL_PROJECT,
        budget=RFP_BUDGET,
        cache_creation_as_output_cache=False,
    )
    assert record["trajectory_output_cache_tokens"] == 0


def test_subscription_id_is_never_derived_from_account(tmp_path):
    record = build_record(
        _make_trial(tmp_path), project=FULL_PROJECT, budget=RFP_BUDGET
    )
    assert record["subscription_id"] is None


def test_diagnostics_can_be_stripped_for_sending(tmp_path):
    record = build_record(
        _make_trial(tmp_path),
        project=FULL_PROJECT,
        budget=RFP_BUDGET,
        include_diagnostics=False,
    )
    assert "_diagnostics" not in record


def test_record_on_empty_trial_has_nulls_not_zeros(tmp_path):
    record = build_record(
        _make_trial(tmp_path, final_metrics=None),
        project=FULL_PROJECT,
        budget=RFP_BUDGET,
    )
    assert record["trajectory_input_tokens"] is None
    assert record["trajectory_cost_usd"] is None


# ---------------------------------------------------------------------------
# Budget serialisation follows the documented rules
# ---------------------------------------------------------------------------


def test_rfp_leaves_production_mode_empty_string(tmp_path):
    record = build_record(
        _make_trial(tmp_path), project=FULL_PROJECT, budget=RFP_BUDGET
    )
    assert record["budget_type"] == "rfp"
    assert record["rfp_sub_type"] == "testing"
    assert record["production_mode"] is False
    assert record["is_phase_based"] is False


def test_production_multiphase_sets_phase_based(tmp_path):
    budget = BudgetContext(budget_type="production", production_mode="multiphase")
    record = build_record(_make_trial(tmp_path), project=FULL_PROJECT, budget=budget)
    assert record["rfp_sub_type"] is False
    assert record["production_mode"] == "multiphase"
    assert record["is_phase_based"] is True


def test_production_singlephase_is_not_phase_based(tmp_path):
    budget = BudgetContext(budget_type="production", production_mode="singlephase")
    assert (
        build_record(_make_trial(tmp_path), project=FULL_PROJECT, budget=budget)[
            "is_phase_based"
        ]
        is False
    )


# ---------------------------------------------------------------------------
# build_records over a bundle
# ---------------------------------------------------------------------------


def test_build_records_covers_every_trial_with_one_timestamp(tmp_path, monkeypatch):
    job = tmp_path / "job"
    for name in ("Run 1", "Run 2"):
        d = job / "trajectory" / name
        (d / "agent").mkdir(parents=True)
        (d / "config.json").write_text(json.dumps({**TRIAL_CONFIG, "trial_name": name}))
        (d / "agent" / "trajectory.json").write_text(
            json.dumps({"final_metrics": FINAL_METRICS})
        )
    monkeypatch.setenv("ANUBIS_PROJECT_ID", "Anubis")
    monkeypatch.setenv("ANUBIS_SUBSCRIPTION_ID", "SUB-1")

    records = build_records(job)
    assert [r["trajectory_id"] for r in records] == ["Run 1", "Run 2"]
    assert {r["project_id"] for r in records} == {"Anubis"}
    assert {r["subscription_id"] for r in records} == {"SUB-1"}
    # One stamp for the whole bundle, so records from one job agree.
    assert len({r["generated_at"] for r in records}) == 1


def test_build_records_on_missing_dir_is_empty(tmp_path):
    assert build_records(tmp_path / "nope") == []


def test_build_records_accepts_a_single_trial_dir(tmp_path):
    assert len(build_records(_make_trial(tmp_path))) == 1


# ---------------------------------------------------------------------------
# Gap reporting
# ---------------------------------------------------------------------------


def test_warn_about_gaps_counts_every_missing_field(tmp_path, caplog):
    records = [
        build_record(
            _make_trial(tmp_path, final_metrics=None),
            project=ProjectContext(),
            budget=BudgetContext(),
        )
    ]
    with caplog.at_level("WARNING"):
        problems = warn_about_gaps(
            records,
            ProjectContext(),
            BudgetContext(),
            __import__("logging").getLogger(),
        )
    assert problems > 0
    assert "subscription_id" in caplog.text


def test_warn_about_gaps_silent_on_a_complete_record(tmp_path):
    record = build_record(
        _make_trial(tmp_path, report={"judge_model": "j", "judge_usage": JUDGE_USAGE}),
        project=FULL_PROJECT,
        budget=RFP_BUDGET,
        subscription_id="SUB-1",
    )
    assert (
        warn_about_gaps(
            [record], FULL_PROJECT, RFP_BUDGET, __import__("logging").getLogger()
        )
        == 0
    )


# ---------------------------------------------------------------------------
# Sending — the duplicate-record guard is the point of these
# ---------------------------------------------------------------------------


def _sendable(*ids: str) -> list[dict]:
    return [
        {"trajectory_id": i, "project_id": "Anubis", "_diagnostics": {"x": 1}}
        for i in ids
    ]


@pytest.fixture
def send_env(monkeypatch):
    monkeypatch.setenv(USAGE_API_URL_ENV, "https://projects-stage.example/api/v1/x")
    monkeypatch.setenv(USAGE_AUTH_VALUE_ENV, "Bearer secret-token-value")


def _mock_httpx(monkeypatch, handler):
    import httpx

    real = httpx.Client

    def factory(*a, **kw):
        kw.pop("timeout", None)
        return real(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "Client", factory)


def test_post_sends_each_record_and_marks_it(tmp_path, monkeypatch, send_env):
    import httpx

    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(201, json={"ok": True})

    _mock_httpx(monkeypatch, handler)
    assert post_records(_sendable("a", "b"), tmp_path) == 0
    assert [r["trajectory_id"] for r in seen] == ["a", "b"]
    assert load_sent_ids(tmp_path) == {"a", "b"}


def test_diagnostics_stripped_before_sending(tmp_path, monkeypatch, send_env):
    import httpx

    bodies = []
    _mock_httpx(
        monkeypatch,
        lambda r: (bodies.append(json.loads(r.content)), httpx.Response(200, json={}))[
            1
        ],
    )
    post_records(_sendable("a"), tmp_path)
    assert "_diagnostics" not in bodies[0]


def test_already_accepted_records_are_skipped(tmp_path, monkeypatch, send_env):
    """Re-finalising a bundle must not create duplicate usage records."""
    import httpx

    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(200, json={})

    _mock_httpx(monkeypatch, handler)
    post_records(_sendable("a", "b"), tmp_path)
    post_records(_sendable("a", "b"), tmp_path)
    assert calls["n"] == 2, "already-accepted records were re-sent"


def test_resend_overrides_the_guard(tmp_path, monkeypatch, send_env):
    import httpx

    calls = {"n": 0}
    _mock_httpx(
        monkeypatch,
        lambda r: (
            calls.__setitem__("n", calls["n"] + 1),
            httpx.Response(200, json={}),
        )[1],
    )
    post_records(_sendable("a"), tmp_path)
    post_records(_sendable("a"), tmp_path, resend=True)
    assert calls["n"] == 2


def test_rejected_record_is_not_marked_sent(tmp_path, monkeypatch, send_env):
    import httpx

    _mock_httpx(monkeypatch, lambda r: httpx.Response(400, text="bad project"))
    assert post_records(_sendable("a"), tmp_path) == 1
    assert load_sent_ids(tmp_path) == set()


def test_network_error_counted_not_raised(tmp_path, monkeypatch, send_env):
    import httpx

    def handler(request):
        raise httpx.ConnectError("down", request=request)

    _mock_httpx(monkeypatch, handler)
    assert post_records(_sendable("a"), tmp_path) == 1
    assert load_sent_ids(tmp_path) == set()


def test_one_failure_does_not_stop_the_batch(tmp_path, monkeypatch, send_env):
    import httpx

    def handler(request):
        body = json.loads(request.content)
        return httpx.Response(500 if body["trajectory_id"] == "a" else 200, json={})

    _mock_httpx(monkeypatch, handler)
    assert post_records(_sendable("a", "b"), tmp_path) == 1
    assert load_sent_ids(tmp_path) == {"b"}


def test_refuses_without_url(tmp_path, monkeypatch):
    monkeypatch.delenv(USAGE_API_URL_ENV, raising=False)
    assert post_records(_sendable("a"), tmp_path) == 1


def test_refuses_without_credential(tmp_path, monkeypatch):
    monkeypatch.setenv(USAGE_API_URL_ENV, "https://x/y")
    monkeypatch.delenv(USAGE_AUTH_VALUE_ENV, raising=False)
    assert post_records(_sendable("a"), tmp_path) == 1


def test_dry_run_sends_nothing(tmp_path, monkeypatch, send_env):

    def handler(request):
        raise AssertionError("dry run must not issue a request")

    _mock_httpx(monkeypatch, handler)
    assert post_records(_sendable("a"), tmp_path, dry_run=True) == 0
    assert load_sent_ids(tmp_path) == set()


def test_dry_run_redacts_credential(tmp_path, send_env, caplog):
    with caplog.at_level("INFO"):
        post_records(_sendable("a"), tmp_path, dry_run=True)
    assert "secret-token-value" not in caplog.text


def test_marker_accumulates_and_tolerates_corruption(tmp_path):
    record_sent(tmp_path, "a", "HTTP 200")
    record_sent(tmp_path, "b", "HTTP 201")
    assert load_sent_ids(tmp_path) == {"a", "b"}
    (tmp_path / SENT_MARKER_NAME).write_text("{not json")
    assert load_sent_ids(tmp_path) == set()


def test_finalize_submits_only_when_an_endpoint_is_configured():
    """Automatic submission is opt-in via ANUBIS_USAGE_API_URL.

    Replaces an earlier rule that finalize must never post at all. That rule
    existed because finalize_pending.sh re-sweeps bundles and would have
    duplicated billing rows; the sent-marker guard now prevents that, so the
    requirement became "submit, but only to a configured endpoint".
    """
    finalize = (Path(__file__).resolve().parents[1] / "finalize_outputs.sh").read_text()
    assert "build_trajectory_usage.py" in finalize
    assert "--post" in finalize
    # The flag must sit behind the endpoint check, never unconditionally.
    assert "ANUBIS_USAGE_API_URL" in finalize
    post_line = next(line for line in finalize.splitlines() if "--post" in line)
    assert post_line.strip().startswith("_USAGE_ARGS+="), post_line


def test_finalize_usage_step_cannot_fail_the_bundle():
    """Grading must survive any failure in the usage step."""
    finalize = (Path(__file__).resolve().parents[1] / "finalize_outputs.sh").read_text()
    step = finalize.split("step 5/5", 1)[1]
    assert "|| echo" in step, "the usage step must not propagate a non-zero exit"


# ---------------------------------------------------------------------------
# subscription_id — Claude account uuid fallback, gated to single-slot pools
# ---------------------------------------------------------------------------


class _FakeInfo:
    account_uuid = "5faf08a3-557f-4d26-936b-5d07b05d079b"


def _patch_account(monkeypatch, *, slots=None, info=_FakeInfo()):
    """Stand in for claude_oauth.profile inside build_trajectory_usage."""
    import claude_oauth.profile as prof

    class _Provider:
        pass

    provider = _Provider()
    if slots is not None:
        provider._slots = slots
    monkeypatch.setattr(prof, "resolve_provider_from_env", lambda: provider)
    monkeypatch.setattr(
        prof,
        "AccountInfoResolver",
        lambda **kw: type("R", (), {"resolve_current": lambda self, p: info})(),
    )
    return provider


def test_subscription_id_falls_back_to_account_uuid(tmp_path, monkeypatch):
    _patch_account(monkeypatch, slots=["one"])
    records = build_records(_make_trial(tmp_path).parent.parent)
    assert records[0]["subscription_id"] == _FakeInfo.account_uuid


def test_single_default_provider_counts_as_one_account(tmp_path, monkeypatch):
    """No pool configured at all -> one implicit account -> fallback applies."""
    _patch_account(monkeypatch, slots=None)
    records = build_records(_make_trial(tmp_path).parent.parent)
    assert records[0]["subscription_id"] == _FakeInfo.account_uuid


def test_multi_slot_pool_leaves_subscription_id_unset(tmp_path, monkeypatch, caplog):
    """Which slot served a trial is not recorded; guessing would misattribute."""
    _patch_account(monkeypatch, slots=["a", "b", "c"])
    with caplog.at_level("WARNING"):
        records = build_records(_make_trial(tmp_path).parent.parent)
    assert records[0]["subscription_id"] is None
    assert "3 slots" in caplog.text


def test_explicit_env_beats_the_account_fallback(tmp_path, monkeypatch):
    _patch_account(monkeypatch, slots=["one"])
    monkeypatch.setenv("ANUBIS_SUBSCRIPTION_ID", "SUB-EXPLICIT")
    records = build_records(_make_trial(tmp_path).parent.parent)
    assert records[0]["subscription_id"] == "SUB-EXPLICIT"


def test_fallback_can_be_disabled(tmp_path, monkeypatch):
    _patch_account(monkeypatch, slots=["one"])
    records = build_records(
        _make_trial(tmp_path).parent.parent, use_account_subscription=False
    )
    assert records[0]["subscription_id"] is None


def test_failed_account_lookup_leaves_it_unset(tmp_path, monkeypatch):
    _patch_account(monkeypatch, slots=["one"], info=None)
    records = build_records(_make_trial(tmp_path).parent.parent)
    assert records[0]["subscription_id"] is None


def test_account_lookup_exception_never_breaks_the_build(tmp_path, monkeypatch):
    import claude_oauth.profile as prof

    def boom():
        raise RuntimeError("keychain locked")

    monkeypatch.setattr(prof, "resolve_provider_from_env", boom)
    records = build_records(_make_trial(tmp_path).parent.parent)
    assert records[0]["subscription_id"] is None
    assert records[0]["trajectory_input_tokens"] == 219990


# ---------------------------------------------------------------------------
# Multi-account attribution via the bridge's accounts_used.json
# ---------------------------------------------------------------------------


class _Slot:
    def __init__(self, label, prefix):
        self.label = label
        self.provider = type(
            "P", (), {"token_prefix": staticmethod(lambda p=prefix: p)}
        )()


def _patch_pool(monkeypatch, slots, uuid_by_label):
    import claude_oauth.profile as prof

    provider = type("Pool", (), {})()
    provider._slots = slots
    monkeypatch.setattr(prof, "resolve_provider_from_env", lambda: provider)

    class _R:
        def resolve(self, source, label="default"):
            uuid = uuid_by_label.get(label)
            return type("I", (), {"account_uuid": uuid})() if uuid else None

        def resolve_current(self, p):
            return None

    monkeypatch.setattr(prof, "AccountInfoResolver", lambda **kw: _R())


def _job_with_accounts_used(tmp_path, prefixes):
    trial = _make_trial(tmp_path)
    job = trial.parent.parent
    (job / "accounts_used.json").write_text(json.dumps({"accounts_used": prefixes}))
    return job


def test_multi_slot_pool_attributes_via_recorded_account(tmp_path, monkeypatch):
    """The bridge recorded one account, so the job is attributable after all."""
    slots = [_Slot("a", "sk-ant-oat01-AAAA"), _Slot("b", "sk-ant-oat01-BBBB")]
    _patch_pool(monkeypatch, slots, {"a": "uuid-a", "b": "uuid-b"})
    job = _job_with_accounts_used(tmp_path, ["sk-ant-oat01-BBBB"])
    assert build_records(job)[0]["subscription_id"] == "uuid-b"


def test_multi_slot_with_failover_stays_unset(tmp_path, monkeypatch, caplog):
    """Two accounts served the job; no single subscription can be named."""
    slots = [_Slot("a", "sk-ant-oat01-AAAA"), _Slot("b", "sk-ant-oat01-BBBB")]
    _patch_pool(monkeypatch, slots, {"a": "uuid-a", "b": "uuid-b"})
    job = _job_with_accounts_used(tmp_path, ["sk-ant-oat01-AAAA", "sk-ant-oat01-BBBB"])
    with caplog.at_level("WARNING"):
        assert build_records(job)[0]["subscription_id"] is None
    assert "2 account(s)" in caplog.text


def test_multi_slot_without_a_log_stays_unset(tmp_path, monkeypatch, caplog):
    """Older bundles have no accounts_used.json; must not guess."""
    slots = [_Slot("a", "sk-ant-oat01-AAAA"), _Slot("b", "sk-ant-oat01-BBBB")]
    _patch_pool(monkeypatch, slots, {"a": "uuid-a", "b": "uuid-b"})
    trial = _make_trial(tmp_path)
    with caplog.at_level("WARNING"):
        assert build_records(trial.parent.parent)[0]["subscription_id"] is None
    assert "0 account(s)" in caplog.text


def test_recorded_account_matching_no_slot_stays_unset(tmp_path, monkeypatch, caplog):
    slots = [_Slot("a", "sk-ant-oat01-AAAA"), _Slot("b", "sk-ant-oat01-BBBB")]
    _patch_pool(monkeypatch, slots, {"a": "uuid-a", "b": "uuid-b"})
    job = _job_with_accounts_used(tmp_path, ["sk-ant-oat01-ZZZZ"])
    with caplog.at_level("WARNING"):
        assert build_records(job)[0]["subscription_id"] is None
    assert "matches no configured slot" in caplog.text


# ---------------------------------------------------------------------------
# judge_cost_usd — computed, because the API returns tokens and no cost
# ---------------------------------------------------------------------------


def test_judge_cost_is_priced_from_tokens(tmp_path, monkeypatch):
    import build_trajectory_usage as bt

    fake = type("L", (), {"cost_per_token": staticmethod(lambda **kw: (0.0165, 0.0206))})
    monkeypatch.setitem(sys.modules, "litellm", fake)
    trial = _make_trial(
        tmp_path, report={"judge_model": "claude-sonnet-4-6", "judge_usage": JUDGE_USAGE}
    )
    line = bt.build_judge_lines(trial)[0]
    assert line["judge_cost_usd"] == pytest.approx(0.0371)


def test_judge_cost_is_none_without_litellm(tmp_path, monkeypatch):
    import builtins

    import build_trajectory_usage as bt

    real_import = builtins.__import__

    def no_litellm(name, *a, **kw):
        if name == "litellm":
            raise ImportError("not installed")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_litellm)
    trial = _make_trial(
        tmp_path, report={"judge_model": "claude-sonnet-4-6", "judge_usage": JUDGE_USAGE}
    )
    # Without litellm the local rate table now prices known models rather than
    # leaving the cost null -- a null judge cost was reaching Odoo on every run,
    # because litellm is declared in harness/pyproject.toml but no venv carries it.
    cost = bt.build_judge_lines(trial)[0]["judge_cost_usd"]
    assert cost is not None and cost > 0

    # A model in neither litellm nor the table still yields null, not a guess.
    trial2 = _make_trial(
        tmp_path / "other",
        report={"judge_model": "some-unreleased-model", "judge_usage": JUDGE_USAGE},
    )
    assert bt.build_judge_lines(trial2)[0]["judge_cost_usd"] is None


def test_unknown_model_prices_to_none_not_zero(tmp_path, monkeypatch):
    import build_trajectory_usage as bt

    def boom(**kw):
        raise ValueError("unknown model")

    monkeypatch.setitem(sys.modules, "litellm", type("L", (), {"cost_per_token": staticmethod(boom)}))
    trial = _make_trial(
        tmp_path, report={"judge_model": "made-up-model", "judge_usage": JUDGE_USAGE}
    )
    assert bt.build_judge_lines(trial)[0]["judge_cost_usd"] is None


def test_no_model_means_no_cost(tmp_path):
    import build_trajectory_usage as bt

    assert bt.judge_cost_usd(None, JUDGE_USAGE) is None
