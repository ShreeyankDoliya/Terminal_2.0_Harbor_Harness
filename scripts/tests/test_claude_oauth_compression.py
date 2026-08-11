"""Tests for scripts/claude_oauth/compression.py — outbound body compression.

The bridge sits in front of every sandboxed claude-code request, so the bar
here is not "does it compress" but "can it ever corrupt a request". Most of
these tests assert the things that must NEVER change: tool_use/tool_result
pairing, block ordering, cache_control placement, and the untouched tail.

``headroom`` is an optional extra, so the package is faked via ``sys.modules``
rather than skipped — the happy path stays covered on a default box.
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claude_oauth import compression as comp

_ENV_VARS = (
    "ANUBIS_CC_HEADROOM",
    "ANUBIS_CC_HEADROOM_PROTECT_RECENT",
    "ANUBIS_CC_HEADROOM_MIN_CHARS",
    "ANUBIS_CC_HEADROOM_TARGET_RATIO",
    "ANUBIS_CC_HEADROOM_LOG_PATH",
)

# Long enough to clear the default min-chars gate.
BIG = "npm WARN deprecated pkg@1.0.0: no longer supported\n" * 200
SHORT = "ok"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)


class _FakeResult:
    def __init__(self, text: str) -> None:
        self.messages = [{"role": "user", "content": "COMPRESSED"}]
        self.tokens_before = 1000
        self.tokens_after = 400
        self.tokens_saved = 600
        self.compression_ratio = 0.4
        self.transforms_applied = ["router:log:0.2"]


def _install_fake_headroom(
    monkeypatch: pytest.MonkeyPatch, compress_fn: Any = None
) -> None:
    def _default(messages, **kwargs):
        return _FakeResult(messages[0]["content"])

    class _CompressConfig:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

    module = types.ModuleType("headroom")
    module.compress = compress_fn or _default
    module.CompressConfig = _CompressConfig
    monkeypatch.setitem(sys.modules, "headroom", module)


def _tool_body() -> dict[str, Any]:
    """A realistic agent turn: tool_use paired with a bulky tool_result."""
    return {
        "model": "claude-opus-4-1",
        "system": [{"type": "text", "text": "You are Claude Code."}],
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": BIG}]},
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_01ABC",
                        "name": "Bash",
                        "input": {"command": "npm install"},
                    }
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "toolu_01ABC",
                        "content": [{"type": "text", "text": BIG}],
                    }
                ],
            },
            {"role": "assistant", "content": [{"type": "text", "text": SHORT}]},
        ],
    }


# ---------------------------------------------------------------------------
# Default-off and fail-open
# ---------------------------------------------------------------------------


def test_disabled_by_default_returns_body_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _boom(*a: Any, **k: Any) -> None:
        raise AssertionError("compress() called while disabled")

    _install_fake_headroom(monkeypatch, _boom)
    body = _tool_body()
    out, stats = comp.compress_body_outbound(body)

    assert out is body
    assert stats == {}


def test_missing_package_fails_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setitem(sys.modules, "headroom", None)

    body = _tool_body()
    out, stats = comp.compress_body_outbound(body)

    assert out is body
    assert stats == {}


def test_compress_raising_fails_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")

    def _raise(*a: Any, **k: Any) -> None:
        raise RuntimeError("tokenizer exploded")

    _install_fake_headroom(monkeypatch, _raise)
    body = _tool_body()
    original = json.dumps(body)
    out, stats = comp.compress_body_outbound(body)

    assert stats == {}
    assert json.dumps(out) == original


def test_non_messages_body_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    _install_fake_headroom(monkeypatch)

    body: dict[str, Any] = {"model": "claude-opus-4-1"}
    out, stats = comp.compress_body_outbound(body)

    assert out is body
    assert stats == {}


# ---------------------------------------------------------------------------
# Structural invariants — the ones that would kill a trajectory
# ---------------------------------------------------------------------------


def test_tool_use_id_pairing_survives(monkeypatch: pytest.MonkeyPatch) -> None:
    """tool_result.tool_use_id must still match its tool_use.id.

    Anthropic 400s the whole request if this pairing breaks, which would end
    the run rather than degrade it.
    """
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    _install_fake_headroom(monkeypatch)

    out, stats = comp.compress_body_outbound(_tool_body())

    assert stats["payloads_compressed"] > 0
    msgs = out["messages"]
    use_ids = [
        b["id"]
        for m in msgs
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "tool_use"
    ]
    result_ids = [
        b["tool_use_id"]
        for m in msgs
        for b in m["content"]
        if isinstance(b, dict) and b.get("type") == "tool_result"
    ]
    assert use_ids == ["toolu_01ABC"]
    assert result_ids == ["toolu_01ABC"]


def test_tool_use_input_is_never_rewritten(monkeypatch: pytest.MonkeyPatch) -> None:
    """tool_use.input is a JSON argument object, not prose."""
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_MIN_CHARS", "1")
    _install_fake_headroom(monkeypatch)

    body = _tool_body()
    body["messages"][1]["content"][0]["input"] = {"command": BIG}
    out, _ = comp.compress_body_outbound(body)

    assert out["messages"][1]["content"][0]["input"] == {"command": BIG}


def test_block_count_and_order_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    _install_fake_headroom(monkeypatch)

    body = _tool_body()
    before = [[b.get("type") for b in m["content"]] for m in body["messages"]]
    out, _ = comp.compress_body_outbound(body)
    after = [[b.get("type") for b in m["content"]] for m in out["messages"]]

    assert before == after


def test_structural_edit_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """If compression ever corrupted structure, the original must be sent.

    Simulated by a compress() that returns a result whose text is fine but
    where we then break the fingerprint — the guard is what we're testing.
    """
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    _install_fake_headroom(monkeypatch)

    body = _tool_body()
    original = json.dumps(body)

    real_fingerprint = comp._fingerprint
    calls = {"n": 0}

    def _drifting(messages: Any) -> Any:
        calls["n"] += 1
        # Second call is the post-transform check: report a different shape.
        if calls["n"] == 2:
            return ["totally-different"]
        return real_fingerprint(messages)

    monkeypatch.setattr(comp, "_fingerprint", _drifting)
    out, stats = comp.compress_body_outbound(body)

    assert stats == {}
    assert json.dumps(out) == original


# ---------------------------------------------------------------------------
# Prompt-caching and tail protection
# ---------------------------------------------------------------------------


def test_cache_control_blocks_are_never_touched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rewriting a cached block would invalidate the prefix and cost more."""
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    _install_fake_headroom(monkeypatch)

    body = _tool_body()
    body["messages"][0]["content"][0]["cache_control"] = {"type": "ephemeral"}
    out, _ = comp.compress_body_outbound(body)

    cached = out["messages"][0]["content"][0]
    assert cached["text"] == BIG
    assert cached["cache_control"] == {"type": "ephemeral"}


def test_protected_tail_is_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "2")
    _install_fake_headroom(monkeypatch)

    body = _tool_body()
    out, _ = comp.compress_body_outbound(body)

    # Last two messages keep their original payloads.
    assert out["messages"][2]["content"][0]["content"][0]["text"] == BIG
    assert out["messages"][3]["content"][0]["text"] == SHORT
    # The first message, outside the tail, was compressed.
    assert out["messages"][0]["content"][0]["text"] == "COMPRESSED"


def test_protect_recent_larger_than_history_is_a_no_op(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "99")
    _install_fake_headroom(monkeypatch)

    body = _tool_body()
    out, stats = comp.compress_body_outbound(body)

    assert out is body
    assert stats == {}


def test_identical_payloads_compress_identically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prefix stability: the same text must always yield the same output.

    If it did not, every turn would produce a different prefix and prompt
    caching would never hit.
    """
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")

    seen: list[str] = []

    def _counting(messages, **kwargs):
        seen.append(messages[0]["content"])
        return _FakeResult(messages[0]["content"])

    _install_fake_headroom(monkeypatch, _counting)

    body = _tool_body()
    out, stats = comp.compress_body_outbound(body)

    first = out["messages"][0]["content"][0]["text"]
    nested = out["messages"][2]["content"][0]["content"][0]["text"]
    assert first == nested == "COMPRESSED"
    # BIG appears twice but is only sent to compress() once (memoized)...
    assert seen.count(BIG) == 1
    assert stats["compress_calls"] == 1
    # ...while both substitutions are still counted, so reported savings match
    # what actually goes upstream rather than only the first occurrence.
    assert stats["payloads_compressed"] == 2
    assert stats["tokens_saved"] == 1200


# ---------------------------------------------------------------------------
# Content shapes and telemetry
# ---------------------------------------------------------------------------


def test_short_payloads_are_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    _install_fake_headroom(monkeypatch)

    body = {
        "model": "claude-opus-4-1",
        "messages": [{"role": "user", "content": [{"type": "text", "text": SHORT}]}],
    }
    out, stats = comp.compress_body_outbound(body)

    assert out is body
    assert stats == {}


def test_plain_string_content_is_compressed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    _install_fake_headroom(monkeypatch)

    body = {"model": "claude-opus-4-1", "messages": [{"role": "user", "content": BIG}]}
    out, stats = comp.compress_body_outbound(body)

    assert out["messages"][0]["content"] == "COMPRESSED"
    assert stats["payloads_compressed"] == 1


def test_string_tool_result_content_is_compressed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    _install_fake_headroom(monkeypatch)

    body = {
        "model": "claude-opus-4-1",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "toolu_9",
                        "content": BIG,
                    }
                ],
            }
        ],
    }
    out, _ = comp.compress_body_outbound(body)

    blk = out["messages"][0]["content"][0]
    assert blk["content"] == "COMPRESSED"
    assert blk["tool_use_id"] == "toolu_9"


def test_system_prompt_is_never_compressed(monkeypatch: pytest.MonkeyPatch) -> None:
    """body['system'] is separate in the Anthropic API and carries the
    Claude Code identity prefix the OAuth path requires."""
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    _install_fake_headroom(monkeypatch)

    body = _tool_body()
    body["system"] = [{"type": "text", "text": BIG}]
    out, _ = comp.compress_body_outbound(body)

    assert out["system"] == [{"type": "text", "text": BIG}]


def test_telemetry_row_is_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log_path = tmp_path / "nested" / "compression.jsonl"
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_LOG_PATH", str(log_path))
    _install_fake_headroom(monkeypatch)

    comp.compress_body_outbound(_tool_body())

    rows = [json.loads(line) for line in log_path.read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["model"] == "claude-opus-4-1"
    assert rows[0]["payloads_compressed"] > 0


def test_unwritable_telemetry_path_does_not_break_compression(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM", "1")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_PROTECT_RECENT", "0")
    monkeypatch.setenv("ANUBIS_CC_HEADROOM_LOG_PATH", str(blocker / "x.jsonl"))
    _install_fake_headroom(monkeypatch)

    out, stats = comp.compress_body_outbound(_tool_body())

    assert stats["payloads_compressed"] > 0
    assert out["messages"][0]["content"][0]["text"] == "COMPRESSED"
