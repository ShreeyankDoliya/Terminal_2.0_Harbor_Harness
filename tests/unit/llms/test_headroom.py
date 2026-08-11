"""Tests for optional Headroom context compression.

Compression is opt-in on two independent axes: the ``HARBOR_HEADROOM_ENABLED``
flag and the ``headroom-ai`` optional extra. These tests cover the default
(neither present, so the call path is unchanged), each fail-open path, and the
happy path where compressed messages reach ``litellm.acompletion``.

``headroom`` is not installed in CI, so the package is faked via
``sys.modules`` rather than skipped — that keeps the happy path covered on a
default box.
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from litellm import Message

from harbor.llms import headroom as headroom_mod
from harbor.llms.lite_llm import LiteLLM

# maybe_compress takes the same invariant list type as add_anthropic_caching, so
# call sites need the union element type rather than a bare dict literal.
MessageList = list[dict[str, Any] | Message]


def _msgs(content: str = "hello") -> MessageList:
    """One-user-turn history, typed the way the call path expects."""
    return [{"role": "user", "content": content}]


_ENV_VARS = (
    "HARBOR_HEADROOM_ENABLED",
    "HARBOR_HEADROOM_TARGET_RATIO",
    "HARBOR_HEADROOM_PROTECT_RECENT",
    "HARBOR_HEADROOM_MIN_TOKENS",
    "HARBOR_HEADROOM_LOG_PATH",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test from an unconfigured environment."""
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)


class _FakeResult:
    """Stand-in for headroom's CompressResult."""

    def __init__(
        self,
        messages: list[dict[str, Any]],
        tokens_before: int = 1000,
        tokens_after: int = 400,
    ) -> None:
        self.messages = messages
        self.tokens_before = tokens_before
        self.tokens_after = tokens_after
        self.tokens_saved = tokens_before - tokens_after
        self.compression_ratio = tokens_after / tokens_before if tokens_before else 0.0
        self.transforms_applied = ["dedupe", "truncate"]


def _install_fake_headroom(
    monkeypatch: pytest.MonkeyPatch,
    compress_fn: Any,
    config_cls: Any = None,
) -> dict[str, Any]:
    """Register a fake ``headroom`` module and return a call-recording dict."""
    recorded: dict[str, Any] = {}

    class _CompressConfig:
        def __init__(self, **kwargs: Any) -> None:
            recorded["config_kwargs"] = kwargs

    module = types.ModuleType("headroom")
    module.compress = compress_fn  # ty: ignore[unresolved-attribute]
    module.CompressConfig = config_cls or _CompressConfig  # ty: ignore[unresolved-attribute]
    monkeypatch.setitem(sys.modules, "headroom", module)
    return recorded


# --------------------------------------------------------------------------
# maybe_compress: the default and the fail-open paths
# --------------------------------------------------------------------------


def test_disabled_by_default_is_a_no_op(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset flag returns the caller's own list without importing headroom."""

    def _boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("compress() called while disabled")

    _install_fake_headroom(monkeypatch, _boom)

    messages = _msgs()
    result, stats = headroom_mod.maybe_compress(messages, "anthropic/claude-opus-4-1")

    assert result is messages
    assert stats == {}


def test_missing_package_fails_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """Enabled but headroom-ai absent -> original messages, no exception."""
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")
    monkeypatch.setitem(sys.modules, "headroom", None)

    messages = _msgs()
    result, stats = headroom_mod.maybe_compress(messages, "anthropic/claude-opus-4-1")

    assert result is messages
    assert stats == {}


def test_compress_raising_fails_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """A raising compress() must not propagate into the LLM call path."""
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")

    def _raise(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("tokenizer unavailable")

    _install_fake_headroom(monkeypatch, _raise)

    messages = _msgs()
    result, stats = headroom_mod.maybe_compress(messages, "anthropic/claude-opus-4-1")

    assert result is messages
    assert stats == {}


def test_config_schema_drift_fails_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """A CompressConfig that rejects our kwargs must not break the call."""
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")

    class _StrictConfig:
        def __init__(self, **kwargs: Any) -> None:
            raise TypeError("unexpected keyword argument 'protect_recent'")

    def _unused(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("compress() called despite config failure")

    _install_fake_headroom(monkeypatch, _unused, config_cls=_StrictConfig)

    messages = _msgs()
    result, stats = headroom_mod.maybe_compress(messages, "anthropic/claude-opus-4-1")

    assert result is messages
    assert stats == {}


def test_result_schema_drift_degrades_to_zeros(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A result object missing attributes yields zeros, not AttributeError."""
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")

    class _BareResult:
        pass

    _install_fake_headroom(monkeypatch, lambda *a, **k: _BareResult())

    messages = _msgs()
    result, stats = headroom_mod.maybe_compress(messages, "anthropic/claude-opus-4-1")

    assert result is messages
    assert stats["tokens_saved"] == 0
    assert stats["compression_ratio"] == 0.0
    assert stats["transforms_applied"] == []


def test_zero_savings_keeps_original_but_reports_stats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Trying and saving nothing is distinguishable from skipping."""
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")

    compressed = [{"role": "user", "content": "shorter"}]
    _install_fake_headroom(
        monkeypatch,
        lambda *a, **k: _FakeResult(compressed, tokens_before=500, tokens_after=500),
    )

    messages = _msgs()
    result, stats = headroom_mod.maybe_compress(messages, "anthropic/claude-opus-4-1")

    assert result is messages
    assert stats["tokens_saved"] == 0
    assert stats["tokens_before"] == 500


def test_happy_path_returns_compressed_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")

    compressed = [{"role": "user", "content": "short"}]
    recorded = _install_fake_headroom(
        monkeypatch, lambda *a, **k: _FakeResult(compressed)
    )

    messages = _msgs("a very long message")
    result, stats = headroom_mod.maybe_compress(messages, "anthropic/claude-opus-4-1")

    assert result == compressed
    assert stats["tokens_saved"] == 600
    assert stats["transforms_applied"] == ["dedupe", "truncate"]
    assert stats["transforms_count"] == 2
    # System prompts carry tool schemas and must never be rewritten.
    assert recorded["config_kwargs"]["compress_system_messages"] is False
    assert recorded["config_kwargs"]["compress_user_messages"] is True


def test_env_overrides_reach_compress_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "1")
    monkeypatch.setenv("HARBOR_HEADROOM_TARGET_RATIO", "0.25")
    monkeypatch.setenv("HARBOR_HEADROOM_PROTECT_RECENT", "7")
    monkeypatch.setenv("HARBOR_HEADROOM_MIN_TOKENS", "500")

    recorded = _install_fake_headroom(
        monkeypatch, lambda *a, **k: _FakeResult([{"role": "user", "content": "x"}])
    )

    headroom_mod.maybe_compress(_msgs(), "anthropic/claude-opus-4-1")

    kwargs = recorded["config_kwargs"]
    assert kwargs["target_ratio"] == 0.25
    assert kwargs["protect_recent"] == 7
    assert kwargs["min_tokens_to_compress"] == 500


def test_malformed_env_falls_back_to_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")
    monkeypatch.setenv("HARBOR_HEADROOM_TARGET_RATIO", "not-a-float")
    monkeypatch.setenv("HARBOR_HEADROOM_PROTECT_RECENT", "many")

    recorded = _install_fake_headroom(
        monkeypatch, lambda *a, **k: _FakeResult([{"role": "user", "content": "x"}])
    )

    headroom_mod.maybe_compress(_msgs(), "anthropic/claude-opus-4-1")

    kwargs = recorded["config_kwargs"]
    assert kwargs["target_ratio"] == headroom_mod.DEFAULT_TARGET_RATIO
    assert kwargs["protect_recent"] == headroom_mod.DEFAULT_PROTECT_RECENT


def test_telemetry_writes_jsonl_row(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log_path = tmp_path / "nested" / "headroom.jsonl"
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")
    monkeypatch.setenv("HARBOR_HEADROOM_LOG_PATH", str(log_path))

    _install_fake_headroom(
        monkeypatch, lambda *a, **k: _FakeResult([{"role": "user", "content": "x"}])
    )

    headroom_mod.maybe_compress(_msgs(), "anthropic/claude-opus-4-1")

    rows = [json.loads(line) for line in log_path.read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["model"] == "anthropic/claude-opus-4-1"
    assert rows[0]["tokens_saved"] == 600
    assert "ts" in rows[0]


def test_unwritable_telemetry_path_fails_open(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A bad log path must not break compression."""
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")
    monkeypatch.setenv("HARBOR_HEADROOM_LOG_PATH", str(blocker / "headroom.jsonl"))

    compressed = [{"role": "user", "content": "x"}]
    _install_fake_headroom(monkeypatch, lambda *a, **k: _FakeResult(compressed))

    result, stats = headroom_mod.maybe_compress(_msgs(), "anthropic/claude-opus-4-1")

    assert result == compressed
    assert stats["tokens_saved"] == 600


# --------------------------------------------------------------------------
# Integration with LiteLLM.call
# --------------------------------------------------------------------------


def _stub_completion_response() -> Any:
    """Minimal litellm-shaped response object."""
    return {
        "choices": [
            {
                "message": {"content": "ok", "reasoning_content": None},
                "finish_reason": "stop",
            }
        ],
        "model": "claude-opus-4-1",
        "id": "resp-1",
    }


def _capture_acompletion(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    async def fake_completion(*args: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return _stub_completion_response()

    monkeypatch.setattr("litellm.acompletion", fake_completion)
    return captured


@pytest.mark.asyncio
async def test_call_sends_uncompressed_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The default path must be byte-identical to pre-Headroom behavior."""
    captured = _capture_acompletion(monkeypatch)

    def _boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("compress() called while disabled")

    _install_fake_headroom(monkeypatch, _boom)

    llm = LiteLLM(model_name="anthropic/claude-opus-4-1")
    response = await llm.call(prompt="hello", message_history=[])

    assert response.content == "ok"
    assert response.extra is None
    # The user prompt survived intact.
    sent = json.dumps(captured["messages"])
    assert "hello" in sent


@pytest.mark.asyncio
async def test_call_sends_compressed_messages_and_reports_stats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")
    captured = _capture_acompletion(monkeypatch)

    compressed = [{"role": "user", "content": "compressed-marker"}]
    _install_fake_headroom(monkeypatch, lambda *a, **k: _FakeResult(compressed))

    llm = LiteLLM(model_name="anthropic/claude-opus-4-1")
    response = await llm.call(
        prompt="a very long message", message_history=[{"role": "user", "content": "x"}]
    )

    sent = json.dumps(captured["messages"])
    assert "compressed-marker" in sent
    assert "a very long message" not in sent

    assert response.extra is not None
    assert response.extra["headroom"]["tokens_saved"] == 600


@pytest.mark.asyncio
async def test_compression_preserves_cache_control_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Compression runs before caching, so the 4-breakpoint cap still holds.

    Anthropic rejects a request with more than 4 ``cache_control`` blocks. This
    guards the ordering in ``LiteLLM.call``: if compression ran after the
    caching pass, markers could be stranded or multiplied.
    """
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")
    captured = _capture_acompletion(monkeypatch)

    # Compressed output is multimodal: several content items per message, which
    # is exactly the shape that used to blow past the cap.
    compressed = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": f"item-{i}"},
                {"type": "image_url", "image_url": {"url": "data:image/webp;base64,A"}},
            ],
        }
        for i in range(5)
    ]
    _install_fake_headroom(monkeypatch, lambda *a, **k: _FakeResult(compressed))

    llm = LiteLLM(model_name="anthropic/claude-opus-4-1")
    await llm.call(prompt="hello", message_history=[])

    blocks = sum(
        1
        for msg in captured["messages"]
        if isinstance(msg.get("content"), list)
        for item in msg["content"]
        if isinstance(item, dict) and "cache_control" in item
    )
    assert blocks <= 4


@pytest.mark.asyncio
async def test_compression_failure_still_completes_the_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A broken headroom install must not take down a run."""
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")
    captured = _capture_acompletion(monkeypatch)

    def _raise(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("compress exploded")

    _install_fake_headroom(monkeypatch, _raise)

    llm = LiteLLM(model_name="anthropic/claude-opus-4-1")
    response = await llm.call(prompt="hello", message_history=[])

    assert response.content == "ok"
    assert response.extra is None
    assert "hello" in json.dumps(captured["messages"])


def test_duplicate_transforms_are_collapsed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Headroom emits one transform entry per rewritten message.

    A long history yields dozens of identical strings, and these stats are
    serialized into trajectories via LLMResponse.extra, so the distinct set is
    stored with the raw total kept separately.
    """
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")

    result = _FakeResult([{"role": "user", "content": "x"}])
    result.transforms_applied = ["router:log:0.16"] * 40 + ["dedupe"]
    _install_fake_headroom(monkeypatch, lambda *a, **k: result)

    _, stats = headroom_mod.maybe_compress(_msgs(), "anthropic/claude-opus-4-1")

    assert stats["transforms_applied"] == ["dedupe", "router:log:0.16"]
    assert stats["transforms_count"] == 41


def test_litellm_message_objects_are_normalized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A history carrying litellm Message objects still compresses.

    headroom's compress() takes plain dicts, so Message models are dumped
    first; without that the call would fail inside compress() and silently
    skip compression for every computer-1/terminus-2 history that holds one.
    """
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")

    seen: dict[str, Any] = {}

    def _capture(msgs: Any, **kwargs: Any) -> _FakeResult:
        seen["payload"] = msgs
        return _FakeResult([{"role": "user", "content": "short"}])

    _install_fake_headroom(monkeypatch, _capture)

    history: MessageList = [
        Message(role="assistant", content="a long assistant turn"),
        {"role": "user", "content": "and a dict turn"},
    ]
    _, stats = headroom_mod.maybe_compress(history, "anthropic/claude-opus-4-1")

    assert stats["tokens_saved"] == 600
    assert all(isinstance(m, dict) for m in seen["payload"])
    assert seen["payload"][0]["content"] == "a long assistant turn"


def test_uncoercible_message_skips_compression(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An entry that is neither dict nor pydantic model must not be sent."""
    monkeypatch.setenv("HARBOR_HEADROOM_ENABLED", "true")

    def _unused(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("compress() called with a malformed payload")

    _install_fake_headroom(monkeypatch, _unused)

    history: Any = ["not a message at all"]
    result, stats = headroom_mod.maybe_compress(history, "anthropic/claude-opus-4-1")

    assert result is history
    assert stats == {}
