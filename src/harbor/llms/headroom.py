"""Optional Headroom context compression for Harbor's in-process LLM calls.

Headroom (PyPI ``headroom-ai``) rewrites a chat history into a shorter one that
carries the same information, cutting prompt tokens before the request reaches
the provider. Harbor calls ``litellm.acompletion()`` in-process, so compression
is applied by calling ``headroom.compress()`` directly from
:meth:`harbor.llms.lite_llm.LiteLLM.call` rather than through a proxy callback.

Everything here is opt-in and best-effort:

* ``HARBOR_HEADROOM_ENABLED`` is unset by default, so :func:`maybe_compress`
  returns the caller's list unchanged before importing anything.
* ``headroom-ai`` is an optional extra (``uv sync --extra headroom``). When it
  is missing the import fails silently and compression is skipped.

FAIL-OPEN POLICY
----------------
Any failure — import error, config-schema drift, a raising ``compress()``, a
telemetry write error — MUST result in the ORIGINAL messages being returned and
the request proceeding uncompressed. Compression is an optimization, never a
correctness dependency. Nothing in this module may propagate an exception into
the LLM call path.

ORDERING
--------
``LiteLLM.call`` invokes :func:`maybe_compress` BEFORE
:func:`harbor.llms.utils.add_anthropic_caching`. That order is load-bearing:
``add_anthropic_caching`` places at most four ``cache_control`` breakpoints
walking the list newest-first, and Anthropic rejects a request carrying more
than four. Compressing afterwards could drop, duplicate, or strand those
markers, so compression must see the raw history and caching must see the final
one.

TOKEN-ACCOUNTING INVARIANT
--------------------------
This module never touches ``UsageInfo`` (which declares ``extra="forbid"``) or
the usage numbers extracted from the provider response. Compression stats are
reported separately, via ``LLMResponse.extra["headroom"]`` and an optional JSONL
sink at ``HARBOR_HEADROOM_LOG_PATH``. The two schemas stay disjoint.

NOT COVERED: the OpenAI Responses API path (``LiteLLM._call_responses``). It
builds ``input`` items rather than ``messages`` and supports server-side state
chaining via ``previous_response_id``, where the history never leaves the
provider. Excluding it is deliberate, not an oversight.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from litellm import Message

from harbor.utils.logger import logger

_logger = logger.getChild(__name__)

# Defaults. protect_recent is 4 rather than the 2 used for one-shot judge calls
# in sibling harnesses: Harbor's agent loops keep tool output in the most recent
# turns, and that output is what the next action is conditioned on.
DEFAULT_TARGET_RATIO = 0.4
DEFAULT_PROTECT_RECENT = 4

# Headroom applies this threshold PER MESSAGE, not to the conversation total.
# Sibling harnesses use 2000 for judge calls, where one huge evidence blob is
# sent per request. Harbor's agent loops instead send many medium-sized turns —
# measured tool output lands around 800-1600 tokens per message — so a 2000
# floor skips essentially all of them and compression silently no-ops. 1000 is
# the largest round threshold that still compresses realistic agent output.
DEFAULT_MIN_TOKENS = 1000

# Keys of the stats dict returned alongside the messages. Kept stable because
# they are surfaced in LLMResponse.extra["headroom"] and in the JSONL sink.
_STATS_KEYS = (
    "tokens_before",
    "tokens_after",
    "tokens_saved",
    "compression_ratio",
    "transforms_applied",
    "transforms_count",
)


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        _logger.warning(f"{name}={raw!r} is not a float. Using default {default}.")
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        _logger.warning(f"{name}={raw!r} is not an int. Using default {default}.")
        return default


def headroom_enabled() -> bool:
    """Whether Headroom compression is switched on. Off unless opted in.

    Read from the environment on every call rather than cached at import time,
    so a run can toggle it and tests can monkeypatch it.
    """
    return _env_flag("HARBOR_HEADROOM_ENABLED", default=False)


def _target_ratio() -> float:
    return _env_float("HARBOR_HEADROOM_TARGET_RATIO", DEFAULT_TARGET_RATIO)


def _protect_recent() -> int:
    return _env_int("HARBOR_HEADROOM_PROTECT_RECENT", DEFAULT_PROTECT_RECENT)


def _min_tokens() -> int:
    return _env_int("HARBOR_HEADROOM_MIN_TOKENS", DEFAULT_MIN_TOKENS)


def _as_plain_dicts(
    messages: list[dict[str, Any] | Message],
) -> list[dict[str, Any]] | None:
    """Coerce a history to the plain-dict list ``compress()`` expects.

    litellm ``Message`` objects are pydantic models; everything else is
    already a dict. Returns ``None`` if any entry cannot be coerced, so the
    caller skips compression rather than sending a malformed payload.
    """
    plain: list[dict[str, Any]] = []
    for msg in messages:
        if isinstance(msg, dict):
            plain.append(msg)
            continue
        dump = getattr(msg, "model_dump", None)
        if dump is None:
            _logger.debug(
                f"Cannot coerce {type(msg).__name__} to a dict. Skipping compression."
            )
            return None
        try:
            plain.append(dump())
        except Exception as e:
            _logger.debug(f"Coercing {type(msg).__name__} failed: {e}. Skipping.")
            return None
    return plain


def _write_telemetry(model: str, stats: dict[str, Any]) -> None:
    """Append one compression row to the optional JSONL sink. Never raises.

    Writes only to ``HARBOR_HEADROOM_LOG_PATH`` — never to any usage/metrics
    file, so the token-accounting schema stays untouched.
    """
    log_path = os.environ.get("HARBOR_HEADROOM_LOG_PATH")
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
        _logger.debug(f"Failed to write Headroom telemetry to {log_path}: {e}")


def maybe_compress(
    messages: list[dict[str, Any] | Message],
    model: str,
) -> tuple[list[dict[str, Any] | Message], dict[str, Any]]:
    """Compress ``messages`` with Headroom when enabled. Never raises.

    Args:
        messages: The chat history about to be sent to the provider.
        model: Harbor's model name, used by Headroom to pick a tokenizer.

    Returns:
        ``(messages, stats)``. On any skip or failure this is the caller's own
        list (same object) and an empty dict, so callers can treat an empty
        ``stats`` as "compression did not run".
    """
    if not headroom_enabled():
        return messages, {}

    # Imported lazily rather than at module scope: the package is an optional
    # extra that is off by default, so a disabled run never pays its import
    # cost. A missing package and a moved symbol both surface as ImportError.
    try:
        from headroom import CompressConfig, compress
    except ImportError:
        # Optional extra is not installed. Expected on a default box; the
        # feature is opt-in on both the flag and the dependency.
        _logger.debug(
            "HARBOR_HEADROOM_ENABLED is set but headroom-ai is not installed. "
            "Install it with `uv sync --extra headroom` to enable compression."
        )
        return messages, {}
    except Exception as e:  # pragma: no cover - defensive
        _logger.warning(f"Importing headroom raised {e}. Skipping compression.")
        return messages, {}

    # Headroom's compress() takes plain dicts. Harbor's history is typed to
    # allow litellm Message objects, so normalize first — otherwise a history
    # carrying one would fail inside compress() and silently skip compression.
    payload = _as_plain_dicts(messages)
    if payload is None:
        return messages, {}

    try:
        config = CompressConfig(
            # System prompts carry tool schemas and Harbor's structured-response
            # JSON template; rewriting them risks breaking response parsing.
            compress_system_messages=False,
            compress_user_messages=True,
            protect_recent=_protect_recent(),
            min_tokens_to_compress=_min_tokens(),
            target_ratio=_target_ratio(),
        )
    except Exception as e:
        # CompressConfig schema differs across headroom versions.
        _logger.warning(f"Building CompressConfig failed: {e}. Skipping compression.")
        return messages, {}

    try:
        result = compress(payload, model=model, config=config)
    except Exception as e:
        _logger.warning(f"headroom.compress raised {e}. Sending uncompressed.")
        return messages, {}

    # Headroom reports one transform entry per message it rewrote, so a long
    # history yields dozens of identical strings. These stats are serialized
    # into LLMResponse.extra and from there into trajectories, so collapse to
    # the distinct transforms and keep the raw total as a separate count.
    raw_transforms = list(getattr(result, "transforms_applied", []) or [])
    distinct_transforms = sorted({str(t) for t in raw_transforms})

    # Duck-typed extraction: a result object whose schema has drifted degrades
    # to zeros instead of raising into the call path.
    stats: dict[str, Any] = {
        "tokens_before": int(getattr(result, "tokens_before", 0) or 0),
        "tokens_after": int(getattr(result, "tokens_after", 0) or 0),
        "tokens_saved": int(getattr(result, "tokens_saved", 0) or 0),
        "compression_ratio": float(getattr(result, "compression_ratio", 0.0) or 0.0),
        "transforms_applied": distinct_transforms,
        "transforms_count": len(raw_transforms),
    }
    _write_telemetry(model, stats)

    compressed = getattr(result, "messages", None)
    if not compressed or stats["tokens_saved"] <= 0:
        # Nothing was gained. Keep the original list but still report the stats
        # so telemetry can distinguish "skipped" from "tried and saved nothing".
        return messages, stats

    _logger.debug(
        f"Headroom compressed {stats['tokens_before']} -> {stats['tokens_after']} "
        f"tokens ({stats['tokens_saved']} saved) for {model}"
    )
    return compressed, stats
