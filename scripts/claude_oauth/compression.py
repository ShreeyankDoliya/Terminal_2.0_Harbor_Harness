"""Headroom context compression for outbound Anthropic Messages requests.

The bridge already sits between the sandboxed agent and ``api.anthropic.com``
and rewrites request bodies (system prefix, tool renaming, billing
attribution). This module adds one more outbound transform: shrinking the bulky
text the agent has accumulated — mostly command output captured in
``tool_result`` blocks — before it is billed as input tokens.

This is what covers containerized agents such as ``claude-code``, which call
the Anthropic API directly from inside their sandbox and therefore never pass
through ``harbor.llms.lite_llm``. The two paths share nothing but the idea; see
``src/harbor/llms/headroom.py`` for the in-process equivalent.

WHY THIS OPERATES ON BLOCKS, NOT WHOLE MESSAGES
-----------------------------------------------
Headroom's ``compress()`` expects OpenAI-shaped ``[{role, content}]`` messages
with string content. The Anthropic Messages API instead nests a list of typed
blocks (``text``, ``tool_use``, ``tool_result``) per message, and those blocks
carry structure the API validates:

* every ``tool_result.tool_use_id`` must match a preceding ``tool_use.id`` —
  drop or renumber one and Anthropic 400s the whole request, killing the run;
* ``tool_use.input`` is a JSON argument object, not prose;
* block order and count are meaningful.

So the body is never handed to Headroom wholesale. Instead each *text payload*
is compressed individually and written back in place, leaving every structural
field byte-identical. Headroom already works per message internally (it emits
one transform entry per message), so per-payload compression matches its own
behavior rather than fighting it.

PROMPT CACHING
--------------
Anthropic bills a cache read at a fraction of a normal input token, so
rewriting content that sits inside a cached prefix can cost more than it saves.
Any block carrying a ``cache_control`` marker is therefore left untouched, and
compression is deterministic per payload: the same text always compresses to
the same output regardless of what follows it. That keeps the request prefix
stable across turns, so the cache still hits after the first rewrite instead of
being invalidated on every request.

FAIL-OPEN POLICY
----------------
Identical to the in-process path: any failure — missing package, raising
``compress()``, or a post-transform structural check that does not match the
input — returns the ORIGINAL body unchanged. A compression bug must never turn
into a failed trajectory.
"""

from __future__ import annotations

import copy
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import logging

_LOG = logging.getLogger(__name__)

# Number of most-recent messages never compressed. The agent conditions its next
# action on these, and they are also the least likely to have been billed yet.
DEFAULT_PROTECT_RECENT = 4

# Only payloads at least this many characters are worth a compression attempt.
# Roughly 1000 tokens, matching the in-process default; below this Headroom's
# router no-ops anyway and the call is wasted work.
DEFAULT_MIN_CHARS = 4000

DEFAULT_TARGET_RATIO = 0.4


def _flag(name: str, default: str = "0") -> bool:
    return os.environ.get(name, default).strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
        "",
    )


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        _LOG.warning("%s=%r is not an int; using %d", name, raw, default)
        return default


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        _LOG.warning("%s=%r is not a float; using %s", name, raw, default)
        return default


def compression_enabled() -> bool:
    """Whether outbound compression is switched on."""
    return _flag("ANUBIS_CC_HEADROOM", "0")


def log_compression_status() -> None:
    """Log whether compression will actually run, once at bridge startup.

    ``ANUBIS_CC_HEADROOM`` being on is not sufficient — the optional package
    also has to be importable. Reporting it here rather than from the wrapper
    script keeps the wrapper free of extra interpreter invocations.
    """
    if not compression_enabled():
        _LOG.info("Headroom compression disabled (ANUBIS_CC_HEADROOM=0)")
        return
    try:
        import headroom  # noqa: F401
    except ImportError:
        _LOG.warning(
            "ANUBIS_CC_HEADROOM is on but 'headroom' is not importable; "
            "requests will be forwarded uncompressed. "
            "Install it with: uv sync --extra headroom"
        )
        return
    _LOG.info(
        "Headroom compression enabled (protect_recent=%d, min_chars=%d)",
        _protect_recent(),
        _min_chars(),
    )


def _protect_recent() -> int:
    return _int_env("ANUBIS_CC_HEADROOM_PROTECT_RECENT", DEFAULT_PROTECT_RECENT)


def _min_chars() -> int:
    return _int_env("ANUBIS_CC_HEADROOM_MIN_CHARS", DEFAULT_MIN_CHARS)


def _target_ratio() -> float:
    return _float_env("ANUBIS_CC_HEADROOM_TARGET_RATIO", DEFAULT_TARGET_RATIO)


# ---------------------------------------------------------------------------
# Structural fingerprint — the safety net
# ---------------------------------------------------------------------------


def _fingerprint(messages: Any) -> Any:
    """Summarize everything about ``messages`` that compression must preserve.

    Captures roles, block types, block ordering, and the identifiers that tie
    ``tool_result`` blocks back to their ``tool_use``. Text payloads are
    deliberately excluded — those are what we intend to change. Comparing the
    fingerprint before and after is what makes an accidental structural edit
    impossible to ship.
    """
    if not isinstance(messages, list):
        return None
    shape: list[Any] = []
    for msg in messages:
        if not isinstance(msg, dict):
            shape.append(("raw", type(msg).__name__))
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            shape.append((msg.get("role"), "str" if isinstance(content, str) else None))
            continue
        blocks: list[Any] = []
        for blk in content:
            if not isinstance(blk, dict):
                blocks.append(("raw", type(blk).__name__))
                continue
            blocks.append(
                (
                    blk.get("type"),
                    blk.get("id"),
                    blk.get("tool_use_id"),
                    blk.get("name"),
                    # A cache breakpoint moving would silently change billing.
                    bool(blk.get("cache_control")),
                )
            )
        shape.append((msg.get("role"), tuple(blocks)))
    return shape


# ---------------------------------------------------------------------------
# Compression
# ---------------------------------------------------------------------------


class _Compressor:
    """Compresses individual text payloads, memoized within one request.

    Memoizing matters for prompt caching as much as for speed: identical text
    must always yield identical output so the request prefix stays stable
    across turns.
    """

    def __init__(self, compress: Any, config: Any, model: str) -> None:
        self._compress = compress
        self._config = config
        self._model = model
        # text -> (compressed_text, tokens_before, tokens_after)
        self._cache: dict[str, tuple[str, int, int]] = {}
        self.tokens_before = 0
        self.tokens_after = 0
        self.payloads_compressed = 0
        self.compress_calls = 0
        self.transforms: set[str] = set()

    def _record(self, text: str, entry: tuple[str, int, int]) -> str:
        """Apply a cache entry, counting its savings once per *application*.

        Repeated payloads are compressed once but substituted many times, so
        accounting per application rather than per ``compress()`` call is what
        makes the reported savings match what is actually sent upstream.
        """
        self._cache[text] = entry
        new_text, before, after = entry
        if new_text != text:
            self.tokens_before += before
            self.tokens_after += after
            self.payloads_compressed += 1
        return new_text

    def maybe(self, text: str) -> str:
        """Return a compressed ``text``, or the original when not worthwhile."""
        if not isinstance(text, str) or len(text) < _min_chars():
            return text
        cached = self._cache.get(text)
        if cached is not None:
            return self._record(text, cached)

        self.compress_calls += 1
        try:
            result = self._compress(
                [{"role": "user", "content": text}],
                model=self._model,
                config=self._config,
            )
        except Exception as e:
            _LOG.warning("headroom.compress raised %s; leaving payload intact", e)
            return self._record(text, (text, 0, 0))

        messages = getattr(result, "messages", None) or []
        saved = int(getattr(result, "tokens_saved", 0) or 0)
        if saved <= 0 or not messages:
            return self._record(text, (text, 0, 0))

        new_text = messages[0].get("content") if isinstance(messages[0], dict) else None
        if not isinstance(new_text, str) or not new_text:
            return self._record(text, (text, 0, 0))

        self.transforms.update(
            str(t) for t in (getattr(result, "transforms_applied", []) or [])
        )
        return self._record(
            text,
            (
                new_text,
                int(getattr(result, "tokens_before", 0) or 0),
                int(getattr(result, "tokens_after", 0) or 0),
            ),
        )


def _compress_block(blk: dict[str, Any], compressor: _Compressor) -> None:
    """Compress the text inside one content block, in place.

    Blocks carrying a ``cache_control`` marker are skipped so a cached prefix is
    never invalidated. ``tool_use`` blocks are skipped entirely: their ``input``
    is a JSON argument object the tool will parse, not prose.
    """
    if blk.get("cache_control"):
        return

    btype = blk.get("type")

    if btype == "text":
        text = blk.get("text")
        if isinstance(text, str):
            blk["text"] = compressor.maybe(text)
        return

    if btype == "tool_result":
        # tool_use_id and is_error are left alone; only the payload changes.
        content = blk.get("content")
        if isinstance(content, str):
            blk["content"] = compressor.maybe(content)
        elif isinstance(content, list):
            for inner in content:
                if (
                    isinstance(inner, dict)
                    and inner.get("type") == "text"
                    and isinstance(inner.get("text"), str)
                    and not inner.get("cache_control")
                ):
                    inner["text"] = compressor.maybe(inner["text"])


def compress_body_outbound(
    body: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compress bulky text in an Anthropic Messages request body.

    Returns ``(body, stats)``. On any skip or failure the returned body is the
    caller's original object and ``stats`` is empty, so the request proceeds
    exactly as it would have without this module.
    """
    if not compression_enabled() or not isinstance(body, dict):
        return body, {}

    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        return body, {}

    try:
        from headroom import CompressConfig, compress
    except ImportError:
        _LOG.debug("ANUBIS_CC_HEADROOM is set but headroom-ai is not installed")
        return body, {}
    except Exception as e:  # pragma: no cover - defensive
        _LOG.warning("Importing headroom raised %s; skipping compression", e)
        return body, {}

    try:
        config = CompressConfig(
            compress_user_messages=True,
            compress_system_messages=False,
            protect_recent=0,  # the tail is protected here, per message
            min_tokens_to_compress=0,  # gated by _min_chars() before we call
            target_ratio=_target_ratio(),
        )
    except Exception as e:
        _LOG.warning("Building CompressConfig failed: %s; skipping compression", e)
        return body, {}

    model = body.get("model")
    compressor = _Compressor(compress, config, model if isinstance(model, str) else "")

    before = _fingerprint(messages)
    # Deep-copied so a mid-transform failure cannot leave a half-rewritten body.
    candidate = copy.deepcopy(messages)

    protect = max(0, _protect_recent())
    editable = len(candidate) - protect
    if editable <= 0:
        return body, {}

    try:
        for msg in candidate[:editable]:
            if not isinstance(msg, dict):
                continue
            content = msg.get("content")
            if isinstance(content, str):
                msg["content"] = compressor.maybe(content)
            elif isinstance(content, list):
                for blk in content:
                    if isinstance(blk, dict):
                        _compress_block(blk, compressor)
    except Exception as e:
        _LOG.warning("Compression pass raised %s; sending body unchanged", e)
        return body, {}

    if compressor.payloads_compressed == 0:
        return body, {}

    # Refuse to ship a body whose structure moved, however slightly.
    if _fingerprint(candidate) != before:
        _LOG.warning("Compression altered request structure; sending body unchanged")
        return body, {}

    saved = compressor.tokens_before - compressor.tokens_after
    stats = {
        "tokens_before": compressor.tokens_before,
        "tokens_after": compressor.tokens_after,
        "tokens_saved": saved,
        "payloads_compressed": compressor.payloads_compressed,
        # Lower than payloads_compressed when identical payloads repeat and the
        # memo serves them; the gap is compression work saved.
        "compress_calls": compressor.compress_calls,
        "messages_total": len(candidate),
        "transforms_applied": sorted(compressor.transforms),
    }

    body["messages"] = candidate
    _write_telemetry(model if isinstance(model, str) else "", stats)
    _LOG.info(
        "headroom: %d payload(s) compressed, ~%d tokens saved",
        compressor.payloads_compressed,
        saved,
    )
    return body, stats


def _write_telemetry(model: str, stats: dict[str, Any]) -> None:
    """Append one row to the optional JSONL sink. Never raises.

    Writes only to its own path — the bridge's usage/attribution records are a
    separate schema and must not be mixed with compression telemetry.
    """
    log_path = os.environ.get("ANUBIS_CC_HEADROOM_LOG_PATH")
    if not log_path:
        return
    try:
        row = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "model": model,
            **stats,
        }
        path = Path(log_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except Exception as e:
        _LOG.debug("Failed to write compression telemetry to %s: %s", log_path, e)
