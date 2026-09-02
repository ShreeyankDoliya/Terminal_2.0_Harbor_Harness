"""Tests for scripts/claude_oauth/project.py — project/task provenance."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claude_oauth.project import (
    BUDGET_TYPE_ENV,
    PRODUCTION_MODE_ENV,
    PROJECT_ID_ENV,
    PROJECT_TYPE_ENV,
    RFP_SUB_TYPE_ENV,
    TEAM_TYPE_ENV,
    BudgetContext,
    ProjectContext,
    TrialIdentity,
    build_trial_metadata,
    iter_trial_dirs,
)

TRIAL_CONFIG = {
    "task": {"path": "dataset/55c08684-d6af-5abb-94a5-0ab303c4ad17"},
    "trial_name": "55c08684-d6af-5abb-94a5-0ab303c4__HkhpeN4",
    "trials_dir": "Output/ledger-skew-pass2",
    "agent": {"name": "claude-code", "model_name": "claude-opus-4-8"},
    "job_id": "8726453f-97a4-4fa3-91ab-c8f062f60302",
}


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for var in (PROJECT_ID_ENV, PROJECT_TYPE_ENV, TEAM_TYPE_ENV):
        monkeypatch.delenv(var, raising=False)
    # Isolate from the developer's real ~/.anubis/subscription.env, which is a
    # fallback source; without this these tests pass or fail per machine.
    monkeypatch.setattr("claude_oauth.project._CONF_PATH", tmp_path / "absent.env")


def _make_trial(tmp_path: Path, config: dict | None = None) -> Path:
    trial = tmp_path / "job" / TRIAL_CONFIG["trial_name"]
    trial.mkdir(parents=True)
    (trial / "config.json").write_text(
        json.dumps(config if config is not None else TRIAL_CONFIG)
    )
    return trial


# ---------------------------------------------------------------------------
# ProjectContext — env sourced
# ---------------------------------------------------------------------------


def test_project_context_reads_env(monkeypatch, clean_env):
    monkeypatch.setenv(PROJECT_ID_ENV, "PRJ-512")
    monkeypatch.setenv(PROJECT_TYPE_ENV, "Technical")  # capitalised: must normalise
    monkeypatch.setenv(TEAM_TYPE_ENV, "Projects")
    ctx = ProjectContext.from_env()
    assert (ctx.project_id, ctx.project_type, ctx.team_type) == (
        "PRJ-512",
        "technical",
        "projects",
    )
    assert ctx.problems() == []
    assert ctx.is_complete
    assert ctx.missing() == []


def test_project_context_absent_env_is_all_none(clean_env):
    ctx = ProjectContext.from_env()
    assert ctx == ProjectContext()
    assert not ctx.is_complete
    assert set(ctx.missing()) == {PROJECT_ID_ENV, PROJECT_TYPE_ENV, TEAM_TYPE_ENV}


def test_blank_and_whitespace_env_treated_as_unset(monkeypatch, clean_env):
    monkeypatch.setenv(PROJECT_ID_ENV, "")
    monkeypatch.setenv(PROJECT_TYPE_ENV, "   ")
    assert ProjectContext.from_env().project_id is None
    assert ProjectContext.from_env().project_type is None


def test_env_values_are_stripped(monkeypatch, clean_env):
    monkeypatch.setenv(PROJECT_ID_ENV, "  PRJ-512  ")
    assert ProjectContext.from_env().project_id == "PRJ-512"


def test_partial_context_reports_only_missing(monkeypatch, clean_env):
    monkeypatch.setenv(PROJECT_ID_ENV, "PRJ-512")
    ctx = ProjectContext.from_env()
    assert not ctx.is_complete
    assert set(ctx.missing()) == {PROJECT_TYPE_ENV, TEAM_TYPE_ENV}


# ---------------------------------------------------------------------------
# BudgetContext — the documented RFP / Production rules
# ---------------------------------------------------------------------------


@pytest.fixture
def clean_budget_env(monkeypatch, tmp_path):
    for var in (BUDGET_TYPE_ENV, RFP_SUB_TYPE_ENV, PRODUCTION_MODE_ENV):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("claude_oauth.project._CONF_PATH", tmp_path / "absent.env")


def test_budget_reads_env(monkeypatch, clean_budget_env):
    monkeypatch.setenv(
        BUDGET_TYPE_ENV, "RFP"
    )  # capitalised on purpose: must be normalised
    monkeypatch.setenv(RFP_SUB_TYPE_ENV, "Sampling")
    ctx = BudgetContext.from_env()
    assert ctx.budget_type == "rfp"
    assert ctx.rfp_sub_type == "sampling"
    assert ctx.is_valid


def test_is_phase_based_is_derived_not_configurable():
    assert BudgetContext(
        budget_type="production", production_mode="multiphase"
    ).is_phase_based
    assert not BudgetContext(
        budget_type="production", production_mode="singlephase"
    ).is_phase_based
    assert not BudgetContext(budget_type="rfp", rfp_sub_type="testing").is_phase_based


@pytest.mark.parametrize(
    "ctx",
    [
        BudgetContext(budget_type="rfp", rfp_sub_type="testing"),
        BudgetContext(budget_type="rfp", rfp_sub_type="sampling"),
        BudgetContext(budget_type="production", production_mode="singlephase"),
        BudgetContext(budget_type="production", production_mode="multiphase"),
    ],
)
def test_the_four_documented_variations_are_valid(ctx):
    assert ctx.problems() == []


def test_unset_budget_type_is_reported():
    assert BudgetContext().problems() == [f"{BUDGET_TYPE_ENV} is unset"]


def test_unknown_budget_type_is_reported():
    problems = BudgetContext(budget_type="Freebie").problems()
    assert len(problems) == 1 and "not one of" in problems[0]


def test_rfp_without_sub_type_is_reported():
    assert any("requires" in p for p in BudgetContext(budget_type="rfp").problems())


def test_rfp_with_production_mode_is_reported():
    problems = BudgetContext(
        budget_type="rfp", rfp_sub_type="testing", production_mode="multiphase"
    ).problems()
    assert any(PRODUCTION_MODE_ENV in p for p in problems)


def test_production_without_mode_is_reported():
    assert any(
        "requires" in p for p in BudgetContext(budget_type="production").problems()
    )


def test_production_with_rfp_sub_type_is_reported():
    problems = BudgetContext(
        budget_type="production", production_mode="singlephase", rfp_sub_type="testing"
    ).problems()
    assert any(RFP_SUB_TYPE_ENV in p for p in problems)


def test_unused_branch_serialises_as_empty_string_not_null():
    rfp = BudgetContext(budget_type="rfp", rfp_sub_type="testing").to_metadata()
    assert rfp["production_mode"] is False
    prod = BudgetContext(
        budget_type="production", production_mode="multiphase"
    ).to_metadata()
    assert prod["rfp_sub_type"] is False


def test_invalid_budget_still_serialises(clean_budget_env):
    """A bad tag warns; it must not stop a paid trajectory being recorded."""
    meta = BudgetContext(budget_type="nonsense").to_metadata()
    assert meta["budget_type"] == "nonsense"
    assert meta["is_phase_based"] is False


# ---------------------------------------------------------------------------
# TrialIdentity — read from the harness, never invented
# ---------------------------------------------------------------------------


def test_trial_identity_from_config(tmp_path):
    identity = TrialIdentity.from_trial_dir(_make_trial(tmp_path))
    assert identity.trajectory_id == TRIAL_CONFIG["trial_name"]
    assert identity.job_id == "8726453f-97a4-4fa3-91ab-c8f062f60302"
    assert identity.model_name == "claude-opus-4-8"
    assert identity.agent_name == "claude-code"
    assert identity.task_path == "dataset/55c08684-d6af-5abb-94a5-0ab303c4ad17"


def test_task_id_prefers_declared_task_name(tmp_path, monkeypatch):
    trial = _make_trial(tmp_path)
    task_dir = tmp_path / "dataset" / "55c08684-d6af-5abb-94a5-0ab303c4ad17"
    task_dir.mkdir(parents=True)
    (task_dir / "task.toml").write_text(
        '[task]\nname = "terminal-tasks/ledger-skew-reconciliation"\n'
    )
    monkeypatch.chdir(tmp_path)
    # Declared name wins over the directory name, minus its collection
    # namespace -- see test_task_id_drops_the_collection_namespace.
    assert (
        TrialIdentity.from_trial_dir(trial).task_id
        == "ledger-skew-reconciliation"
    )


def test_task_id_falls_back_to_directory_name(tmp_path, monkeypatch):
    """No task.toml reachable — use the path's basename rather than nothing.

    ``task.path`` is relative, so it resolves against the working directory.
    Without chdir the lookup escapes tmp_path and finds the repo's own
    ``dataset/55c08684-.../task.toml``, and the test then asserts against a
    real task's declared name instead of the fallback it means to exercise.
    """
    monkeypatch.chdir(tmp_path)
    assert (
        TrialIdentity.from_trial_dir(_make_trial(tmp_path)).task_id
        == "55c08684-d6af-5abb-94a5-0ab303c4ad17"
    )


def test_missing_config_degrades_to_directory_name(tmp_path):
    trial = tmp_path / "job" / "orphan-trial"
    trial.mkdir(parents=True)
    identity = TrialIdentity.from_trial_dir(trial)
    assert identity.trajectory_id == "orphan-trial"
    assert identity.task_id is None
    assert identity.job_id is None


def test_corrupt_config_does_not_raise(tmp_path):
    trial = _make_trial(tmp_path)
    (trial / "config.json").write_text("{not json")
    identity = TrialIdentity.from_trial_dir(trial)
    assert identity.trajectory_id == TRIAL_CONFIG["trial_name"]
    assert identity.job_id is None


def test_unexpected_config_shapes_do_not_raise(tmp_path):
    identity = TrialIdentity.from_trial_dir(
        _make_trial(tmp_path, {"agent": "not-a-dict", "task": ["also", "wrong"]})
    )
    assert identity.model_name is None
    assert identity.task_id is None


# ---------------------------------------------------------------------------
# build_trial_metadata
# ---------------------------------------------------------------------------


class _FakeAccount:
    def __init__(self, payload=None, boom=False):
        self._payload = payload or {"account_uuid": "acct-1"}
        self._boom = boom
        self.include_pii_seen = "unset"

    def to_metadata(self, *, include_pii=None):
        self.include_pii_seen = include_pii
        if self._boom:
            raise RuntimeError("serialisation exploded")
        return self._payload


def test_metadata_merges_project_trial_and_account(tmp_path, monkeypatch, clean_env):
    monkeypatch.setenv(PROJECT_ID_ENV, "PRJ-512")
    monkeypatch.setenv(PROJECT_TYPE_ENV, "Technical")
    monkeypatch.setenv(TEAM_TYPE_ENV, "Projects")
    # See test_task_id_falls_back_to_directory_name: the relative task.path
    # must resolve inside tmp_path, or task_id comes from the real repo.
    monkeypatch.chdir(tmp_path)
    meta = build_trial_metadata(
        _make_trial(tmp_path),
        account=_FakeAccount(),
        generated_at="2026-08-11T12:00:00+05:30",
    )
    assert meta["project_id"] == "PRJ-512"
    assert meta["project_type"] == "technical"
    assert meta["team_type"] == "projects"
    assert meta["task_id"] == "55c08684-d6af-5abb-94a5-0ab303c4ad17"
    assert meta["trajectory_id"] == TRIAL_CONFIG["trial_name"]
    assert meta["model_name"] == "claude-opus-4-8"
    assert meta["generated_at"] == "2026-08-11T12:00:00+05:30"
    assert meta["account"] == {"account_uuid": "acct-1"}


def test_metadata_without_account_is_explicit_none(tmp_path, clean_env):
    assert build_trial_metadata(_make_trial(tmp_path))["account"] is None


def test_metadata_survives_a_broken_account_object(tmp_path, clean_env):
    meta = build_trial_metadata(_make_trial(tmp_path), account=_FakeAccount(boom=True))
    assert meta["account"] is None
    assert meta["trajectory_id"] == TRIAL_CONFIG["trial_name"]


def test_include_pii_is_passed_through(tmp_path, clean_env):
    account = _FakeAccount()
    build_trial_metadata(_make_trial(tmp_path), account=account, include_pii=True)
    assert account.include_pii_seen is True


def test_metadata_never_invents_missing_project_fields(tmp_path, clean_env):
    meta = build_trial_metadata(_make_trial(tmp_path))
    assert meta["project_id"] is None
    assert meta["project_type"] is None
    assert meta["team_type"] is None


def test_metadata_on_a_nonexistent_dir_does_not_raise(tmp_path, clean_env):
    meta = build_trial_metadata(tmp_path / "nope")
    assert meta["trajectory_id"] == "nope"
    assert meta["job_id"] is None


def test_generated_at_is_timezone_aware(tmp_path, clean_env):
    from datetime import datetime

    stamp = build_trial_metadata(_make_trial(tmp_path))["generated_at"]
    assert datetime.fromisoformat(stamp).tzinfo is not None


def test_metadata_contains_no_subscription_id(tmp_path, clean_env):
    """subscription_id's meaning is unresolved; we must not guess at it."""
    assert "subscription_id" not in build_trial_metadata(_make_trial(tmp_path))


# ---------------------------------------------------------------------------
# iter_trial_dirs
# ---------------------------------------------------------------------------


def test_iter_trial_dirs_finds_trials_in_stable_order(tmp_path):
    job = tmp_path / "job"
    for name in ("t-c", "t-a", "t-b"):
        d = job / name
        d.mkdir(parents=True)
        (d / "config.json").write_text("{}")
    (job / "logs").mkdir()
    (job / "result.json").write_text("{}")
    assert [p.name for p in iter_trial_dirs(job)] == ["t-a", "t-b", "t-c"]


def test_iter_trial_dirs_on_missing_dir_is_empty(tmp_path):
    assert iter_trial_dirs(tmp_path / "nope") == []


def test_iter_trial_dirs_finds_reshaped_layout(tmp_path):
    """reshape_trajectories.py moves trials into trajectory/Run <N>/."""
    job = tmp_path / "job"
    for name in ("Run 1", "Run 2"):
        d = job / "trajectory" / name
        d.mkdir(parents=True)
        (d / "config.json").write_text(json.dumps(TRIAL_CONFIG))
    (job / "logs").mkdir()
    (job / "pass_summary.json").write_text("{}")

    found = iter_trial_dirs(job)
    assert [p.name for p in found] == ["Run 1", "Run 2"]
    assert TrialIdentity.from_trial_dir(found[0]).job_id == TRIAL_CONFIG["job_id"]


def test_top_level_layout_wins_over_trajectory_dir(tmp_path):
    """A running job has both; the live trials are the top-level ones."""
    job = tmp_path / "job"
    live = job / "trial-live"
    live.mkdir(parents=True)
    (live / "config.json").write_text("{}")
    stale = job / "trajectory" / "Run 1"
    stale.mkdir(parents=True)
    (stale / "config.json").write_text("{}")
    assert [p.name for p in iter_trial_dirs(job)] == ["trial-live"]


# ---------------------------------------------------------------------------
# subscription.env fallback — env wins, config fills the gap
# ---------------------------------------------------------------------------


def test_config_file_fills_unset_env(monkeypatch, tmp_path, clean_env):
    conf = tmp_path / "subscription.env"
    conf.write_text(
        "# comment\nANUBIS_CC_BRIDGE_SECRET=xyz\nANUBIS_PROJECT_ID=Anubis\n"
        "ANUBIS_PROJECT_TYPE=technical\n"
    )
    monkeypatch.setattr("claude_oauth.project._CONF_PATH", conf)
    ctx = ProjectContext.from_env()
    assert ctx.project_id == "Anubis"
    assert ctx.project_type == "technical"


def test_environment_wins_over_config_file(monkeypatch, tmp_path, clean_env):
    conf = tmp_path / "subscription.env"
    conf.write_text("ANUBIS_PROJECT_ID=FromConfig\n")
    monkeypatch.setattr("claude_oauth.project._CONF_PATH", conf)
    monkeypatch.setenv(PROJECT_ID_ENV, "FromEnv")
    assert ProjectContext.from_env().project_id == "FromEnv"


def test_commented_out_config_entry_is_ignored(monkeypatch, tmp_path, clean_env):
    conf = tmp_path / "subscription.env"
    conf.write_text("#ANUBIS_PROJECT_ID=Commented\n")
    monkeypatch.setattr("claude_oauth.project._CONF_PATH", conf)
    assert ProjectContext.from_env().project_id is None


def test_missing_config_file_is_not_an_error(monkeypatch, tmp_path, clean_env):
    monkeypatch.setattr("claude_oauth.project._CONF_PATH", tmp_path / "nope.env")
    assert ProjectContext.from_env().project_id is None


def test_quoted_config_value_is_unquoted(monkeypatch, tmp_path, clean_env):
    conf = tmp_path / "subscription.env"
    conf.write_text('ANUBIS_PROJECT_ID="Anubis"\n')
    monkeypatch.setattr("claude_oauth.project._CONF_PATH", conf)
    assert ProjectContext.from_env().project_id == "Anubis"


# ---------------------------------------------------------------------------
# task_id namespace stripping
# ---------------------------------------------------------------------------


def _trial_with_task_name(tmp_path: Path, declared: str) -> Path:
    trial = _make_trial(tmp_path)
    task_dir = tmp_path / "dataset" / "55c08684-d6af-5abb-94a5-0ab303c4ad17"
    task_dir.mkdir(parents=True)
    (task_dir / "task.toml").write_text(f'[task]\nname = "{declared}"\n')
    return trial


def test_task_id_drops_the_collection_namespace(tmp_path, monkeypatch):
    """The reported id is the task, not the collection it ships in.

    A namespaced [task] name and the unnamespaced directory-name fallback
    otherwise reach the consumer in two different shapes.
    """
    monkeypatch.chdir(tmp_path)
    trial = _trial_with_task_name(tmp_path, "terminal-tasks/ledger-skew-reconciliation")
    assert TrialIdentity.from_trial_dir(trial).task_id == "ledger-skew-reconciliation"


def test_task_id_is_unchanged_when_not_namespaced(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    trial = _trial_with_task_name(tmp_path, "ledger-skew-reconciliation")
    assert TrialIdentity.from_trial_dir(trial).task_id == "ledger-skew-reconciliation"


def test_task_id_keeps_only_the_last_segment(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    trial = _trial_with_task_name(tmp_path, "org/terminal-tasks/deep/task-name")
    assert TrialIdentity.from_trial_dir(trial).task_id == "task-name"


def test_task_id_survives_a_name_that_is_only_a_namespace(tmp_path, monkeypatch):
    """Nothing to recover -- report the declared name rather than "" ."""
    monkeypatch.chdir(tmp_path)
    trial = _trial_with_task_name(tmp_path, "terminal-tasks/")
    assert TrialIdentity.from_trial_dir(trial).task_id == "terminal-tasks/"
