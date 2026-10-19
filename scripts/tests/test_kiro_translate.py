import asyncio
import json

from kiro_oauth.acp_session import PromptChunk
from kiro_oauth.translate import (
    acp_chunks_to_openai_stream,
    build_chat_completion,
    chat_messages_to_acp_text,
    completion_to_sse,
    needs_tool_repair,
    parse_tool_calls,
    tool_repair_prompt,
)

TOOLS = [{
    "type": "function",
    "function": {
        "name": "terminal",
        "description": "Run a shell command",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}}},
    },
}]


def test_tools_rendered_into_system_section():
    text = chat_messages_to_acp_text(
        [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
        tools=TOOLS,
        tool_choice="required",
    )
    assert text.startswith("[System]\nsys")
    assert '"name": "terminal"' in text
    assert "<tool_call>" in text
    assert "must call at least one function" in text
    assert text.endswith("User: hi")


def test_no_tools_prompt_unchanged():
    text = chat_messages_to_acp_text([{"role": "user", "content": "hi"}])
    assert text == "User: hi"


def test_history_renders_tool_calls_and_results():
    text = chat_messages_to_acp_text([
        {"role": "user", "content": "go"},
        {"role": "assistant", "content": "running", "tool_calls": [{
            "id": "call_1", "type": "function",
            "function": {"name": "terminal", "arguments": '{"command": "ls"}'},
        }]},
        {"role": "tool", "tool_call_id": "call_1", "name": "terminal", "content": "a.txt"},
    ], tools=TOOLS)
    assert '{"id": "call_1", "name": "terminal", "arguments": {"command": "ls"}}' in text
    assert '<tool_result tool_call_id="call_1" name="terminal">\na.txt\n</tool_result>' in text


def test_parse_single_and_multiple_calls():
    content, calls = parse_tool_calls(
        'Looking.\n<tool_call>\n{"name": "terminal", "arguments": {"command": "ls"}}\n</tool_call>\n'
        '<tool_call>{"name": "terminal", "arguments": {"command": "pwd"}}</tool_call>'
    )
    assert content == "Looking."
    assert [json.loads(c["function"]["arguments"])["command"] for c in calls] == ["ls", "pwd"]
    assert all(c["id"].startswith("call_") and c["type"] == "function" for c in calls)


def test_parse_call_with_raw_newlines_in_string_argument():
    content, calls = parse_tool_calls(
        'Writing.\n<tool_call>\n{"name": "file_editor", "arguments": '
        '{"command": "create", "file_text": "import os\nprint(1)\n\tx = 2\n"}}\n</tool_call>'
    )
    assert content == "Writing."
    assert len(calls) == 1
    assert json.loads(calls[0]["function"]["arguments"])["file_text"] == "import os\nprint(1)\n\tx = 2\n"


def test_parse_fenced_and_unclosed_block():
    _, calls = parse_tool_calls('<tool_call>\n```json\n{"name": "terminal", "arguments": {}}\n```\n</tool_call>')
    assert calls[0]["function"] == {"name": "terminal", "arguments": "{}"}
    _, calls = parse_tool_calls('<tool_call>{"name": "terminal", "arguments": {"command": "x"}}')
    assert len(calls) == 1


def test_parse_invalid_block_kept_as_text():
    text = "<tool_call>not json</tool_call>"
    assert parse_tool_calls(text) == (text, [])
    assert parse_tool_calls("plain answer") == ("plain answer", [])


def test_build_chat_completion_with_tool_call():
    resp = build_chat_completion(
        content='<tool_call>{"name": "terminal", "arguments": {"command": "ls"}}</tool_call>',
        model="m", request_id="r", stop_reason="end_turn", with_tools=True,
    )
    choice = resp["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"]["content"] is None
    assert choice["message"]["tool_calls"][0]["function"]["name"] == "terminal"


def test_build_chat_completion_text_only_when_tools_disabled():
    raw = '<tool_call>{"name": "terminal", "arguments": {}}</tool_call>'
    resp = build_chat_completion(content=raw, model="m", request_id="r", with_tools=False)
    assert resp["choices"][0]["message"] == {"role": "assistant", "content": raw}


def _stream(texts, with_tools):
    async def chunks():
        for t in texts:
            yield PromptChunk(kind="text", text=t)
        yield PromptChunk(kind="stop", stop_reason="end_turn")

    async def run():
        return [line async for line in acp_chunks_to_openai_stream(chunks(), "m", "r", with_tools)]

    lines = asyncio.run(run())
    assert lines[-1] == "data: [DONE]\n\n"
    return [json.loads(l[len("data: "):]) for l in lines[:-1]]


def test_stream_emits_tool_call_deltas_across_split_chunks():
    events = _stream(['ok <tool_ca', 'll>{"name": "terminal", ', '"arguments": {"command": "ls"}}</tool_call>'], True)
    deltas = [e["choices"][0]["delta"] for e in events]
    assert deltas[0] == {"role": "assistant", "content": "ok"}
    tc = deltas[1]["tool_calls"][0]
    assert tc["index"] == 0 and tc["function"]["name"] == "terminal"
    assert events[-1]["choices"][0]["finish_reason"] == "tool_calls"


def test_stream_without_tools_passes_text_through():
    events = _stream(["PO", "NG"], False)
    assert "".join(e["choices"][0]["delta"].get("content", "") for e in events) == "PONG"
    assert events[-1]["choices"][0]["finish_reason"] == "stop"


INVOKE_TOOLS = TOOLS + [{
    "type": "function",
    "function": {
        "name": "file_editor",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "view_range": {"type": "array"},
        }},
    },
}, {"type": "function", "function": {"name": "finish", "parameters": {"type": "object", "properties": {}}}}]


def test_parse_native_invoke_format_with_schema_coercion():
    text = (
        "Running it.\n\n<function_calls>\n<invoke name=\"terminal\">\n"
        "<parameter name=\"command\">cd /app && python3 x.py</parameter>\n</invoke>\n"
        "<invoke name=\"file_editor\">\n<parameter name=\"path\">123</parameter>\n"
        "<parameter name=\"view_range\">[1, 20]</parameter>\n</invoke>\n</function_calls>"
    )
    content, calls = parse_tool_calls(text, INVOKE_TOOLS)
    assert content == "Running it."
    assert [c["function"]["name"] for c in calls] == ["terminal", "file_editor"]
    assert json.loads(calls[0]["function"]["arguments"]) == {"command": "cd /app && python3 x.py"}
    assert json.loads(calls[1]["function"]["arguments"]) == {"path": "123", "view_range": [1, 20]}


def test_needs_tool_repair():
    assert needs_tool_repair("<tool_call>{broken</tool_call>", TOOLS)
    assert needs_tool_repair("<invoke name=\"terminal\">", TOOLS)
    assert not needs_tool_repair("all done", TOOLS)
    assert needs_tool_repair("all done", INVOKE_TOOLS)
    assert "`finish`" in tool_repair_prompt(INVOKE_TOOLS)
    assert "finish" not in tool_repair_prompt(TOOLS)


def test_response_format_json_schema_rendered():
    text = chat_messages_to_acp_text(
        [{"role": "user", "content": "grade"}],
        response_format={"type": "json_schema", "json_schema": {"schema": {"type": "object", "required": ["score"]}}},
    )
    assert "# Output format" in text and '"required": ["score"]' in text


def test_completion_to_sse_tool_call():
    lines = completion_to_sse('<tool_call>{"name": "terminal", "arguments": {}}</tool_call>', "end_turn", "m", "r")
    events = [json.loads(l[len("data: "):]) for l in lines[:-1]]
    assert lines[-1] == "data: [DONE]\n\n"
    assert events[1]["choices"][0]["delta"]["tool_calls"][0]["function"]["name"] == "terminal"
    assert events[-1]["choices"][0]["finish_reason"] == "tool_calls"


def test_stage_task_extends_only_verifier_allowlists(tmp_path):
    from kiro_oauth.stage_task import stage

    task = tmp_path / "src" / "abc"
    (task / "tests").mkdir(parents=True)
    (task / "tests" / "t.sh").write_text("x")
    (task / "task.toml").write_text(
        '[verifier]\nallowed_hosts = ["api.openai.com"]\n[verifier.env]\nK = "v"\n'
        '[verifier.environment]\nallowed_hosts = ["api.openai.com"]\n'
        '[agent]\nallowed_hosts = ["api.anthropic.com"]\n'
    )
    staged = stage(task, tmp_path / "stage", "host.docker.internal")
    assert staged.name == "abc" and (staged / "tests" / "t.sh").exists()
    text = (staged / "task.toml").read_text()
    assert text.count('"host.docker.internal", "api.openai.com"') == 2
    assert 'allowed_hosts = ["api.anthropic.com"]' in text
    assert "host.docker.internal" not in (task / "task.toml").read_text()

    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "task.toml").write_text('[verifier]\nenvironment_mode = "separate"\n')
    assert stage(plain, tmp_path / "stage", "host.docker.internal") == plain


def test_staged_task_records_original_and_packaging_uses_it(tmp_path):
    import json as _json
    import package_rfp_bundles as prb
    from kiro_oauth.stage_task import STAGED_FROM, stage

    task = tmp_path / "orig" / "t1"
    task.mkdir(parents=True)
    (task / "task.toml").write_text('[verifier]\nallowed_hosts = ["api.openai.com"]\n')
    staged = stage(task, tmp_path / "stage", "host.docker.internal")
    assert (staged / STAGED_FROM).read_text().strip() == str(task.resolve())

    run = tmp_path / "jobs" / "t1" / "trajectory" / "m" / "Run 1"
    run.mkdir(parents=True)
    (run / "config.json").write_text(_json.dumps({"task": {"path": str(staged)}}))
    assert prb._task_source(tmp_path / "jobs" / "t1") == task.resolve()
