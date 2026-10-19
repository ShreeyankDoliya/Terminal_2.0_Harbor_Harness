import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from kiro_oauth import bridge
from kiro_oauth.acp_session import PromptChunk

TOOLS = [
    {"type": "function", "function": {"name": "terminal", "parameters": {"type": "object", "properties": {"command": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "finish", "parameters": {"type": "object", "properties": {}}}},
]


class FakeProvider:
    kiro_cli_path = "/bin/false"

    def get_access_token(self):
        return "t"


def make_client(monkeypatch, replies):
    prompts: list[str] = []

    class FakeSession:
        def __init__(self, **_):
            pass

        async def start(self):
            pass

        async def close(self):
            pass

        async def prompt(self, text):
            prompts.append(text)
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            if isinstance(reply, tuple):
                await asyncio.sleep(reply[0])
                reply = reply[1]
            yield PromptChunk(kind="text", text=reply)
            yield PromptChunk(kind="stop", stop_reason="end_turn")

    monkeypatch.setattr(bridge, "ACPSession", FakeSession)
    monkeypatch.setattr(bridge, "CredentialProvider", FakeProvider)
    monkeypatch.setattr(bridge, "_RETRY_DELAY_SECS", 0)
    monkeypatch.delenv("ANUBIS_KIRO_BRIDGE_SECRET", raising=False)
    return TestClient(bridge.build_app()), prompts


def body(stream):
    return {"model": "openai/claude-opus-5", "stream": stream, "tools": TOOLS,
            "messages": [{"role": "user", "content": "go"}]}


@pytest.mark.parametrize("stream", [False, True])
def test_text_only_reply_is_repaired_into_tool_call(monkeypatch, stream):
    client, prompts = make_client(monkeypatch, [
        "I'll look around first.",
        '<tool_call>{"name": "terminal", "arguments": {"command": "ls"}}</tool_call>',
    ])
    resp = client.post("/chat/completions", json=body(stream))
    assert resp.status_code == 200
    assert len(prompts) == 2 and "no function call the client could parse" in prompts[1]
    if stream:
        events = [json.loads(l[6:]) for l in resp.text.strip().split("\n\n") if l != "data: [DONE]"]
        assert events[1]["choices"][0]["delta"]["tool_calls"][0]["function"]["name"] == "terminal"
    else:
        assert resp.json()["choices"][0]["finish_reason"] == "tool_calls"


def test_repair_gives_up_after_limit(monkeypatch):
    client, prompts = make_client(monkeypatch, ["a", "b", "c"])
    resp = client.post("/chat/completions", json=body(False))
    assert resp.status_code == 200
    assert len(prompts) == 1 + bridge._MAX_TOOL_REPAIRS
    assert resp.json()["choices"][0]["message"]["content"] == "c"


@pytest.mark.parametrize("stream", [False, True])
def test_transient_failure_retried_with_fresh_session(monkeypatch, stream):
    client, prompts = make_client(monkeypatch, [
        RuntimeError("session/prompt timed out after 300s"),
        '<tool_call>{"name": "terminal", "arguments": {"command": "ls"}}</tool_call>',
    ])
    resp = client.post("/chat/completions", json=body(stream))
    assert resp.status_code == 200 and len(prompts) == 2
    assert '"terminal"' in resp.text


@pytest.mark.parametrize("stream", [False, True])
def test_persistent_failure_aborts_connection_instead_of_empty_reply(monkeypatch, stream):
    client, _ = make_client(monkeypatch, [RuntimeError("boom"), RuntimeError("boom")])
    with pytest.raises(RuntimeError, match="boom"):
        client.post("/chat/completions", json=body(stream))


def test_keepalive_sent_while_model_works(monkeypatch):
    client, _ = make_client(monkeypatch, [
        (0.35, '<tool_call>{"name": "terminal", "arguments": {}}</tool_call>'),
    ])
    monkeypatch.setattr(bridge, "_KEEPALIVE_SECS", 0.1)
    resp = client.post("/chat/completions", json=body(False))
    assert resp.text.startswith(" ")
    assert json.loads(resp.text)["choices"][0]["finish_reason"] == "tool_calls"
    client2, _ = make_client(monkeypatch, [
        (0.35, '<tool_call>{"name": "terminal", "arguments": {}}</tool_call>'),
    ])
    assert client2.post("/chat/completions", json=body(True)).text.startswith(": keepalive")


def test_usage_ledger_row_written(monkeypatch, tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    client, _ = make_client(monkeypatch, ['{"score": "yes"}'])
    monkeypatch.setenv("ANUBIS_KIRO_USAGE_LEDGER", str(ledger))
    resp = client.post("/chat/completions", json={"model": "gpt-5.6-sol", "messages": [{"role": "user", "content": "grade"}]})
    assert resp.status_code == 200
    row = json.loads(ledger.read_text().strip())
    assert row["model"] == "gpt-5.6-sol" and row["completion_tokens"] == len('{"score": "yes"}') // 4
