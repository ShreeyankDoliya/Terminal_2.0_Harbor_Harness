"""Tests for judge_trajectory.call_judge_api's rate-limit recovery.

The 429 path had no cover. It is the branch that decides whether an
artifact-heavy finalize ends with a graded trial or with no report.json at
all, and it is the hardest branch to reach by running the thing -- provoking a
real 429 means hammering a live subscription. Faking the transport is the only
way it gets exercised at all, so it is faked here rather than left untested.

``time.sleep`` is stubbed throughout: these assert the *decisions* (how many
attempts, how long each wait, when to give up), not that the process really
blocks for 20 seconds.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "judge_trajectory.py"
_spec = importlib.util.spec_from_file_location("judge_trajectory", SCRIPT)
jt = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(jt)

import httpx


def _resp(status: int, *, retry_after: str | None = None, text: str = "ok"):
    headers = {} if retry_after is None else {"retry-after": retry_after}
    if status == 200:
        return httpx.Response(
            200,
            json={"content": [{"type": "text", "text": text}],
                  "usage": {"input_tokens": 1, "output_tokens": 2}},
            request=httpx.Request("POST", "http://stub/v1/messages"),
        )
    return httpx.Response(
        status, headers=headers, json={"error": "x"},
        request=httpx.Request("POST", "http://stub/v1/messages"),
    )


@pytest.fixture
def transport(monkeypatch):
    """Queue of responses; records every sleep the retry loop asks for."""
    state = {"queue": [], "sleeps": [], "posts": 0}

    class _Client:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, *a, **k):
            state["posts"] += 1
            return state["queue"].pop(0)

    monkeypatch.setattr(jt.httpx, "Client", _Client)
    monkeypatch.setattr(jt.time, "sleep", lambda d: state["sleeps"].append(d))
    return state


def _call():
    return jt.call_judge_api("sys", "usr", "m", "http://stub", "k")


class TestRateLimitRetry:
    def test_recovers_from_a_single_429(self, transport):
        transport["queue"] = [_resp(429), _resp(200, text="graded")]
        text, usage = _call()
        assert text == "graded"
        assert usage == {"input_tokens": 1, "output_tokens": 2}
        assert transport["posts"] == 2
        assert transport["sleeps"] == [20.0]

    def test_backoff_follows_the_ladder(self, transport):
        transport["queue"] = [_resp(429), _resp(429), _resp(429), _resp(200)]
        _call()
        assert transport["sleeps"] == [20.0, 45.0, 60.0]

    def test_retry_after_header_is_honoured(self, transport):
        """Guessing shorter than the value the API asked for is the bug."""
        transport["queue"] = [_resp(429, retry_after="37"), _resp(200)]
        _call()
        assert transport["sleeps"] == [37.0]

    def test_retry_after_is_capped(self, transport):
        transport["queue"] = [_resp(429, retry_after="99999"), _resp(200)]
        _call()
        assert transport["sleeps"] == [jt._RETRY_AFTER_CAP]

    def test_garbage_retry_after_falls_back_to_the_ladder(self, transport):
        transport["queue"] = [_resp(429, retry_after="soon"), _resp(200)]
        _call()
        assert transport["sleeps"] == [20.0]

    def test_529_is_retried_too(self, transport):
        transport["queue"] = [_resp(529), _resp(200)]
        _call()
        assert transport["posts"] == 2

    def test_gives_up_after_the_rate_limit_budget(self, transport):
        """``_RATE_LIMIT_ATTEMPTS`` counts waits, so the loop sends one more
        request than that: the last one is the attempt the final wait bought."""
        transport["queue"] = [_resp(429)] * (jt._RATE_LIMIT_ATTEMPTS + 4)
        with pytest.raises(RuntimeError, match="Judge API failed"):
            _call()
        assert transport["posts"] == jt._RATE_LIMIT_ATTEMPTS + 1
        assert len(transport["sleeps"]) == jt._RATE_LIMIT_ATTEMPTS

    def test_backoff_saturates_rather_than_growing_without_bound(self, transport):
        transport["queue"] = [_resp(429)] * (jt._RATE_LIMIT_ATTEMPTS + 4)
        with pytest.raises(RuntimeError):
            _call()
        assert transport["sleeps"] == [20.0, 45.0, 60.0, 60.0, 90.0, 90.0]
        assert transport["sleeps"][-1] == float(jt._RATE_LIMIT_BACKOFF[-1])
        # ~6 minutes of waiting before giving up, against ~6s under a plain
        # three-attempt exponential budget.
        assert sum(transport["sleeps"]) > 300

    def test_429s_do_not_consume_the_ordinary_retry_budget(self, transport):
        """The documented intent: a 429 says "wait", not "this request is bad".

        With max_retries=3, four 429s would exhaust an ordinary budget. They
        must not -- otherwise a rate limit is unsurvivable by construction.
        """
        transport["queue"] = [_resp(429)] * 4 + [_resp(200, text="late")]
        text, _ = _call()
        assert text == "late"
        assert transport["posts"] == 5

    def test_non_rate_limit_errors_still_give_up_at_max_retries(self, transport):
        transport["queue"] = [_resp(500)] * 5
        with pytest.raises(RuntimeError, match="Judge API failed"):
            _call()
        assert transport["posts"] == 3
        assert transport["sleeps"] == [2.0, 4.0]
