"""OpenAI chat <-> ACP translation helpers."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncIterator, Optional

from .acp_session import PromptChunk


def chat_messages_to_acp_text(messages: list[dict]) -> str:
    """Flatten an OpenAI-style messages array into a single text prompt.

    ACP's `session/prompt` takes a prompt list of content blocks. Each ACP
    session is a *chat*, not a single-shot call, so for a stateless OpenAI
    request we send the whole convo as one text block. System messages are
    folded in at the top so the model still sees them.
    """
    parts: list[str] = []
    system_parts: list[str] = []
    for m in messages:
        role = m.get("role", "")
        content = m.get("content", "")
        if isinstance(content, list):
            # OpenAI vision-style multi-part. Keep text parts.
            content = "".join(
                c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"
            )
        content = str(content or "")
        if role == "system":
            system_parts.append(content)
        elif role == "user":
            parts.append(f"User: {content}")
        elif role == "assistant":
            parts.append(f"Assistant: {content}")
        elif role == "tool":
            parts.append(f"Tool: {content}")
        else:
            parts.append(content)

    body = "\n\n".join(p for p in parts if p)
    if system_parts:
        header = "\n\n".join(system_parts)
        return f"[System]\n{header}\n\n{body}" if body else f"[System]\n{header}"
    return body


_FINISH_REASON_MAP = {
    "end_turn": "stop",
    "max_tokens": "length",
    "cancelled": "stop",
    "refusal": "content_filter",
    "tool_use": "tool_calls",
}


def _finish_reason(stop_reason: Optional[str]) -> str:
    if not stop_reason:
        return "stop"
    return _FINISH_REASON_MAP.get(stop_reason, "stop")


async def acp_chunks_to_openai_stream(
    chunks: AsyncIterator[PromptChunk],
    model: str,
    request_id: str,
) -> AsyncIterator[str]:
    """Convert ACP PromptChunk stream to OpenAI SSE lines."""
    created = int(time.time())
    first = True

    def envelope(delta: dict, finish: Optional[str] = None) -> str:
        payload = {
            "id": f"chatcmpl-{request_id}",
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "delta": delta,
                    "finish_reason": finish,
                }
            ],
        }
        return f"data: {json.dumps(payload)}\n\n"

    try:
        async for chunk in chunks:
            if chunk.kind == "text":
                delta = {"content": chunk.text}
                if first:
                    delta["role"] = "assistant"
                    first = False
                yield envelope(delta)
            elif chunk.kind == "stop":
                finish = _finish_reason(chunk.stop_reason)
                yield envelope({}, finish=finish)
                yield "data: [DONE]\n\n"
                return
            # thought / tool_call / unknown - skipped in OpenAI stream for now
    except Exception as e:
        err_payload = {
            "id": f"chatcmpl-{request_id}",
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "delta": {"content": f"[bridge error: {e}]"},
                    "finish_reason": "stop",
                }
            ],
        }
        yield f"data: {json.dumps(err_payload)}\n\n"
        yield "data: [DONE]\n\n"


async def collect_acp_chunks(
    chunks: AsyncIterator[PromptChunk],
) -> tuple[str, Optional[str]]:
    """Drain an ACP chunk stream into (full_text, stop_reason)."""
    buf: list[str] = []
    stop_reason: Optional[str] = None
    async for chunk in chunks:
        if chunk.kind == "text":
            buf.append(chunk.text)
        elif chunk.kind == "stop":
            stop_reason = chunk.stop_reason
    return "".join(buf), stop_reason


def build_chat_completion(
    content: str,
    model: str,
    request_id: str,
    stop_reason: Optional[str] = None,
    prompt_text: str = "",
) -> dict[str, Any]:
    """Build a non-streaming OpenAI chat.completion response object."""
    # Rough token estimate (we don't get usage from ACP). Using len/4 heuristic.
    prompt_tokens = max(0, len(prompt_text) // 4)
    completion_tokens = max(0, len(content) // 4)
    return {
        "id": f"chatcmpl-{request_id}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": _finish_reason(stop_reason),
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def new_request_id() -> str:
    return uuid.uuid4().hex[:24]
