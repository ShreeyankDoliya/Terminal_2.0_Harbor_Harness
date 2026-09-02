"""Tests for the judge-usage capture added to scripts/judge_trajectory.py.

The judge call is on the live grading path, so these focus on the contract that
matters: usage is recorded when present, and its absence never breaks grading.
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import judge_trajectory  # noqa: E402

TEXT_BLOCK = {"type": "text", "text": "VERDICT: pass"}
USAGE = {
    "input_tokens": 12345,
    "output_tokens": 678,
    "cache_creation_input_tokens": 100,
    "cache_read_input_tokens": 900,
}


def _patch_client(monkeypatch, handler):
    """Point judge_trajectory's httpx.Client at a mock transport."""
    real_client = httpx.Client

    def factory(*args, **kwargs):
        kwargs.pop("timeout", None)
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(judge_trajectory.httpx, "Client", factory)


def _call():
    return judge_trajectory.call_judge_api("sys", "user", "m", "http://bridge", "key")


def test_returns_text_and_usage(monkeypatch):
    _patch_client(
        monkeypatch,
        lambda r: httpx.Response(200, json={"content": [TEXT_BLOCK], "usage": USAGE}),
    )
    text, usage = _call()
    assert text == "VERDICT: pass"
    assert usage == USAGE


def test_missing_usage_yields_empty_dict_not_failure(monkeypatch):
    """Older or proxied responses may omit usage; grading must still succeed."""
    _patch_client(
        monkeypatch, lambda r: httpx.Response(200, json={"content": [TEXT_BLOCK]})
    )
    text, usage = _call()
    assert text == "VERDICT: pass"
    assert usage == {}


def test_non_dict_usage_is_normalised(monkeypatch):
    _patch_client(
        monkeypatch,
        lambda r: httpx.Response(
            200, json={"content": [TEXT_BLOCK], "usage": "nonsense"}
        ),
    )
    assert _call()[1] == {}


def test_text_block_is_still_found_past_other_blocks(monkeypatch):
    _patch_client(
        monkeypatch,
        lambda r: httpx.Response(
            200,
            json={
                "content": [{"type": "thinking", "thinking": "..."}, TEXT_BLOCK],
                "usage": USAGE,
            },
        ),
    )
    assert _call()[0] == "VERDICT: pass"


def test_response_without_text_block_still_raises(monkeypatch):
    """Pre-existing behaviour must be preserved, not softened by the change."""
    _patch_client(
        monkeypatch,
        lambda r: httpx.Response(200, json={"content": [], "usage": USAGE}),
    )
    # "attempts", not "retries": a 429 no longer consumes the ordinary retry
    # budget, so the count can exceed max_retries and "retries" would misreport
    # it. Non-rate-limited failures still stop at 3, as asserted here.
    with pytest.raises(RuntimeError, match="after 3 attempts"):
        judge_trajectory.call_judge_api("s", "u", "m", "http://b", "k", max_retries=3)


def test_usage_reaches_report_json_shape():
    """The report keys build_trajectory_usage reads are the ones written here."""
    source = Path(judge_trajectory.__file__).read_text(encoding="utf-8")
    assert '"judge_usage": judge_usage' in source
    assert '"judge_model": model' in source
