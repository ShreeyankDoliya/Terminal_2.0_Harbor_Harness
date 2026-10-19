"""OpenAI chat <-> ACP translation helpers."""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any, AsyncIterator, Optional

from .acp_session import PromptChunk


TOOL_CALL_OPEN = "<tool_call>"
TOOL_CALL_CLOSE = "</tool_call>"
_TOOL_CALL_RE = re.compile(r"<tool_call>(.*?)(?:</tool_call>|\Z)", re.DOTALL)
# Claude's native XML call format, which the model sometimes falls back to:
# <function_calls><invoke name="x"><parameter name="k">v</parameter></invoke></function_calls>
_INVOKE_RE = re.compile(r'<invoke\s+name="([^"]+)"\s*>(.*?)</invoke>', re.DOTALL)
_PARAM_RE = re.compile(r'<parameter\s+name="([^"]+)"\s*>(.*?)</parameter>', re.DOTALL)
_FUNCTION_CALLS_TAG_RE = re.compile(r"</?function_calls>")
_TOOL_MARKUP_RE = re.compile(r"<tool_call|<invoke\b|<function_calls|<parameter\b")
FINISH_TOOL = "finish"


def _text_of(content: Any) -> str:
    if isinstance(content, list):
        # OpenAI vision-style multi-part. Keep text parts.
        return "".join(
            c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"
        )
    return str(content or "")


def _tool_choice_rule(tool_choice: Any) -> str:
    if tool_choice == "none":
        return "Do not call any function in this turn; reply with text only."
    if tool_choice == "required":
        return "You must call at least one function in this turn."
    if isinstance(tool_choice, dict):
        name = (tool_choice.get("function") or {}).get("name")
        if name:
            return f"You must call the function `{name}` in this turn."
    return "Call functions whenever they help; reply with plain text when no call is needed."


def render_tools_block(tools: list[dict], tool_choice: Any = None) -> str:
    """Describe the client's OpenAI function tools and the call protocol."""
    specs = []
    for t in tools:
        fn = t.get("function") if t.get("type", "function") == "function" else None
        if not fn or not fn.get("name"):
            continue
        specs.append(json.dumps({
            "name": fn["name"],
            "description": fn.get("description", ""),
            "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
        }, ensure_ascii=False))
    return (
        "# Function calling\n"
        "You are the model behind a client application. The client exposes the "
        "functions listed below and executes them for you; these are the only "
        "tools that exist. To call a function, output a block in exactly this form:\n"
        f"{TOOL_CALL_OPEN}\n"
        '{"name": "<function name>", "arguments": {<arguments as a JSON object>}}\n'
        f"{TOOL_CALL_CLOSE}\n"
        "Arguments must be valid JSON matching the function's parameters schema. "
        "You may write short text before the blocks and may emit several blocks. "
        "After your last block, end your reply immediately: the client runs the "
        "calls and sends the outputs back as <tool_result> blocks in the next turn. "
        "Never write a <tool_result> yourself and never guess a result.\n"
        f"{_tool_choice_rule(tool_choice)}\n\n"
        "Functions:\n" + "\n".join(specs)
    )


def _render_assistant(m: dict) -> str:
    parts = [_text_of(m.get("content"))]
    for tc in m.get("tool_calls") or []:
        fn = tc.get("function") or {}
        raw_args = fn.get("arguments") or "{}"
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        except json.JSONDecodeError:
            args = raw_args
        call = {"id": tc.get("id", ""), "name": fn.get("name", ""), "arguments": args}
        parts.append(f"{TOOL_CALL_OPEN}\n{json.dumps(call, ensure_ascii=False)}\n{TOOL_CALL_CLOSE}")
    return "\n".join(p for p in parts if p)


def _render_tool_result(m: dict) -> str:
    attrs = f'tool_call_id="{m.get("tool_call_id", "")}"'
    if m.get("name"):
        attrs += f' name="{m["name"]}"'
    return f"<tool_result {attrs}>\n{_text_of(m.get('content'))}\n</tool_result>"


def render_response_format(response_format: Any) -> str:
    """Instruction for OpenAI ``response_format`` (ACP has no structured output)."""
    if not isinstance(response_format, dict):
        return ""
    kind = response_format.get("type")
    if kind == "json_schema":
        schema = (response_format.get("json_schema") or {}).get("schema") or {}
        return (
            "# Output format\nReply with only a single JSON object that conforms to "
            "this JSON schema. No prose, no code fences.\n"
            + json.dumps(schema, ensure_ascii=False)
        )
    if kind == "json_object":
        return "# Output format\nReply with only a single valid JSON object. No prose, no code fences."
    return ""


def chat_messages_to_acp_text(
    messages: list[dict],
    tools: Optional[list[dict]] = None,
    tool_choice: Any = None,
    response_format: Any = None,
) -> str:
    """Flatten an OpenAI-style messages array into a single text prompt.

    ACP's `session/prompt` takes a prompt list of content blocks. Each ACP
    session is a *chat*, not a single-shot call, so for a stateless OpenAI
    request we send the whole convo as one text block. System messages are
    folded in at the top so the model still sees them. When ``tools`` are
    given, their schemas and the <tool_call> protocol are appended to the
    system section, and prior tool calls/results are rendered in that protocol.
    """
    parts: list[str] = []
    system_parts: list[str] = []
    for m in messages:
        role = m.get("role", "")
        if role == "system" or role == "developer":
            system_parts.append(_text_of(m.get("content")))
        elif role == "user":
            parts.append(f"User: {_text_of(m.get('content'))}")
        elif role == "assistant":
            parts.append(f"Assistant: {_render_assistant(m)}")
        elif role == "tool":
            parts.append(f"Tool: {_render_tool_result(m)}")
        else:
            parts.append(_text_of(m.get("content")))

    if tools:
        system_parts.append(render_tools_block(tools, tool_choice))
    format_rule = render_response_format(response_format)
    if format_rule:
        system_parts.append(format_rule)

    body = "\n\n".join(p for p in parts if p)
    if system_parts:
        header = "\n\n".join(p for p in system_parts if p)
        return f"[System]\n{header}\n\n{body}" if body else f"[System]\n{header}"
    return body


def _new_call(name: str, args: Any) -> dict:
    return {
        "id": f"call_{uuid.uuid4().hex[:24]}",
        "type": "function",
        "function": {
            "name": name,
            "arguments": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False),
        },
    }


def _decode_call(raw: str) -> Optional[dict]:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1] if "\n" in raw else ""
        raw = raw.rsplit("```", 1)[0]
    start = raw.find("{")
    if start < 0:
        return None
    try:
        # strict=False: models often emit raw newlines/tabs inside long string
        # arguments (e.g. file_text); strict JSON would reject the whole call.
        obj, _ = json.JSONDecoder(strict=False).raw_decode(raw[start:])
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("name"), str) or not obj["name"]:
        return None
    args = obj.get("arguments", obj.get("parameters", {}))
    if args is None:
        args = {}
    return _new_call(obj["name"], args)


def _param_schemas(tools: Optional[list[dict]]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for t in tools or []:
        fn = t.get("function") or {}
        if fn.get("name"):
            out[fn["name"]] = (fn.get("parameters") or {}).get("properties") or {}
    return out


def _coerce_param(value: str, schema: dict) -> Any:
    if schema.get("type") in ("integer", "number", "boolean", "object", "array"):
        try:
            return json.loads(value, strict=False)
        except json.JSONDecodeError:
            return value
    return value


def _parse_invoke_calls(text: str, tools: Optional[list[dict]]) -> tuple[str, list[dict]]:
    schemas = _param_schemas(tools)
    calls: list[dict] = []

    def replace(match: re.Match) -> str:
        name = match.group(1)
        props = schemas.get(name, {})
        args = {
            p.group(1): _coerce_param(p.group(2), props.get(p.group(1), {}))
            for p in _PARAM_RE.finditer(match.group(2))
        }
        calls.append(_new_call(name, args))
        return ""

    remaining = _INVOKE_RE.sub(replace, text)
    if calls:
        remaining = _FUNCTION_CALLS_TAG_RE.sub("", remaining)
    return remaining, calls


def parse_tool_calls(
    text: str, tools: Optional[list[dict]] = None
) -> tuple[Optional[str], list[dict]]:
    """Split model text into (remaining content, OpenAI tool_calls).

    Accepts the prompted <tool_call> JSON protocol and Claude's native
    <invoke> XML form. Blocks that do not decode are left in the content so
    nothing the model wrote is silently lost.
    """
    calls: list[dict] = []
    kept: list[str] = []
    pos = 0
    for match in _TOOL_CALL_RE.finditer(text):
        call = _decode_call(match.group(1))
        if call is None:
            continue
        kept.append(text[pos:match.start()])
        pos = match.end()
        calls.append(call)
    kept.append(text[pos:])
    remaining, invoke_calls = _parse_invoke_calls("".join(kept), tools)
    calls.extend(invoke_calls)
    if not calls:
        return text, []
    return (remaining.strip() or None), calls


def needs_tool_repair(text: str, tools: Optional[list[dict]]) -> bool:
    """True when a reply without parseable calls would wrongly end the agent.

    That is the case when the model attempted call markup that did not
    decode, or when the client signals completion through a ``finish``
    function (so a plain-text reply is never a valid way to stop).
    """
    if _TOOL_MARKUP_RE.search(text):
        return True
    return FINISH_TOOL in _param_schemas(tools)


def tool_repair_prompt(tools: Optional[list[dict]]) -> str:
    done_rule = (
        f" If the task is fully complete, call the `{FINISH_TOOL}` function."
        if FINISH_TOOL in _param_schemas(tools)
        else ""
    )
    return (
        "Your previous reply contained no function call the client could parse, "
        "so nothing was executed. Reply again with your next action as one or more "
        f"{TOOL_CALL_OPEN} blocks, each holding a single JSON object "
        '{"name": "<function name>", "arguments": {...}} with every string value '
        "properly JSON-escaped, followed by nothing else." + done_rule
    )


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


def _sse_envelope(request_id: str, created: int, model: str, delta: dict, finish: Optional[str] = None) -> str:
    payload = {
        "id": f"chatcmpl-{request_id}",
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(payload)}\n\n"


def completion_to_sse(
    text: str,
    stop_reason: Optional[str],
    model: str,
    request_id: str,
    tools: Optional[list[dict]] = None,
) -> list[str]:
    """SSE lines for an already-complete tool-enabled reply."""
    created = int(time.time())
    content, tool_calls = parse_tool_calls(text, tools)
    delta: dict[str, Any] = {"role": "assistant"}
    if content:
        delta["content"] = content
    lines = [_sse_envelope(request_id, created, model, delta)]
    if tool_calls:
        lines.append(_sse_envelope(request_id, created, model, {"tool_calls": [
            {"index": i, **tc} for i, tc in enumerate(tool_calls)
        ]}))
    finish = "tool_calls" if tool_calls else _finish_reason(stop_reason)
    lines.append(_sse_envelope(request_id, created, model, {}, finish=finish))
    lines.append("data: [DONE]\n\n")
    return lines


async def acp_chunks_to_openai_stream(
    chunks: AsyncIterator[PromptChunk],
    model: str,
    request_id: str,
    with_tools: bool = False,
) -> AsyncIterator[str]:
    """Convert ACP PromptChunk stream to OpenAI SSE lines.

    With ``with_tools`` the reply is buffered until the turn ends, because a
    <tool_call> block can only be parsed once it is complete; content and
    tool_calls are then emitted as single deltas.
    """
    created = int(time.time())
    first = True

    def envelope(delta: dict, finish: Optional[str] = None) -> str:
        return _sse_envelope(request_id, created, model, delta, finish)

    try:
        if with_tools:
            text, stop_reason = await collect_acp_chunks(chunks)
            for line in completion_to_sse(text, stop_reason, model, request_id):
                yield line
            return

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
    with_tools: bool = False,
    tools: Optional[list[dict]] = None,
) -> dict[str, Any]:
    """Build a non-streaming OpenAI chat.completion response object."""
    # Rough token estimate (we don't get usage from ACP). Using len/4 heuristic.
    prompt_tokens = max(0, len(prompt_text) // 4)
    completion_tokens = max(0, len(content) // 4)
    message: dict[str, Any] = {"role": "assistant", "content": content}
    finish = _finish_reason(stop_reason)
    if with_tools:
        message["content"], tool_calls = parse_tool_calls(content, tools)
        if tool_calls:
            message["tool_calls"] = tool_calls
            finish = "tool_calls"
    return {
        "id": f"chatcmpl-{request_id}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": finish,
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
