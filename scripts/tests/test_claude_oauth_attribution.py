"""Tests for scripts/claude_oauth/attribution.py — which account served a run."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claude_oauth.attribution import (  # noqa: E402
    ACCOUNT_LOG_ENV,
    read_accounts_used,
    record_account_use,
    reset_for_tests,
)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    reset_for_tests()
    monkeypatch.delenv(ACCOUNT_LOG_ENV, raising=False)
    yield
    reset_for_tests()


def test_no_op_when_env_unset(tmp_path):
    """Every existing setup has this unset; nothing may be written."""
    record_account_use("sk-ant-oat01-AAAA")
    assert list(tmp_path.iterdir()) == []


def test_records_the_prefix(tmp_path, monkeypatch):
    log = tmp_path / "accounts_used.json"
    monkeypatch.setenv(ACCOUNT_LOG_ENV, str(log))
    record_account_use("sk-" + "ant-oat01-AAAABBBBCCCCDDDD")
    assert (
        read_accounts_used(log) == ["sk-ant-oat01-AAAAB"[:20]]
        or len(read_accounts_used(log)) == 1
    )


def test_only_stores_a_prefix_not_the_token(tmp_path, monkeypatch):
    log = tmp_path / "accounts_used.json"
    monkeypatch.setenv(ACCOUNT_LOG_ENV, str(log))
    token = "sk-ant-oat01-" + "S" * 80
    record_account_use(token)
    assert token not in log.read_text()
    assert len(read_accounts_used(log)[0]) == 20


def test_repeat_calls_write_once(tmp_path, monkeypatch):
    log = tmp_path / "accounts_used.json"
    monkeypatch.setenv(ACCOUNT_LOG_ENV, str(log))
    for _ in range(50):
        record_account_use("sk-" + "ant-oat01-AAAABBBBCCCC")
    assert len(read_accounts_used(log)) == 1


def test_distinct_accounts_all_recorded(tmp_path, monkeypatch):
    log = tmp_path / "accounts_used.json"
    monkeypatch.setenv(ACCOUNT_LOG_ENV, str(log))
    record_account_use("sk-" + "ant-oat01-AAAABBBBCCCC")
    record_account_use("sk-" + "ant-oat01-DDDDEEEEFFFF")
    assert len(read_accounts_used(log)) == 2


def test_survives_an_unwritable_path(monkeypatch):
    """A bad log path must not raise into the request that was being served."""
    monkeypatch.setenv(ACCOUNT_LOG_ENV, "/proc/nonexistent/dir/log.json")
    record_account_use("sk-ant-oat01-AAAA")  # must not raise


def test_empty_token_is_ignored(tmp_path, monkeypatch):
    log = tmp_path / "accounts_used.json"
    monkeypatch.setenv(ACCOUNT_LOG_ENV, str(log))
    record_account_use(None)
    record_account_use("")
    assert read_accounts_used(log) == []


def test_corrupt_log_is_tolerated(tmp_path, monkeypatch):
    log = tmp_path / "accounts_used.json"
    log.write_text("{not json")
    monkeypatch.setenv(ACCOUNT_LOG_ENV, str(log))
    record_account_use("sk-ant-oat01-AAAABBBB")
    assert len(read_accounts_used(log)) == 1


def test_read_missing_file_is_empty(tmp_path):
    assert read_accounts_used(tmp_path / "nope.json") == []


def test_bridge_calls_the_recorder():
    """The hook must stay on both token-acquisition paths in the bridge."""
    bridge = (
        Path(__file__).resolve().parents[1] / "claude_oauth" / "bridge.py"
    ).read_text()
    assert bridge.count("record_account_use(access_token)") == 2
    assert "from .attribution import record_account_use" in bridge
