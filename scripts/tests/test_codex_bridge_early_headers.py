"""Non-streaming codex bridge requests must not sit silent past Harbor's sidecar limit.

Harbor's egress-control sidecar closes a proxied connection whose response has
not started within 15s. These tests drive the bridge with a fake upstream that
answers after a delay and check that slow unary turns commit headers early,
while fast ones keep a plain JSON response with the real status code.
"""

import asyncio
import json

import httpx
import pytest
from codex_oauth import bridge
from fastapi.testclient import TestClient

GRACE = 0.2
SLOW = 0.6

COMPLETED_SSE = (
    b'data: {"type":"response.output_item.done","item":{"type":"message","role":"assistant",'
    b'"content":[{"type":"output_text","text":"graded"}]}}\n\n'
    b'data: {"type":"response.completed","response":{"id":"resp_1","status":"completed","output":[]}}\n\n'
)


class FakeProvider:
    account_id = "acct-test"

    def get_access_token(self):
        return "tok"

    def get_token_and_account(self):
        return "tok", self.account_id

    def reload(self):
        pass


def make_client(monkeypatch, delay, status=200, grace=GRACE):
    async def upstream(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(delay)
        if status >= 400:
            return httpx.Response(status, json={"error": {"message": "boom"}})
        return httpx.Response(200, content=COMPLETED_SSE,
                              headers={"content-type": "text/event-stream"})

    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(upstream)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(bridge.httpx, "AsyncClient", fake_client)
    monkeypatch.setenv("ANUBIS_CODEX_EARLY_HEADERS_SEC", str(grace))
    monkeypatch.delenv("ANUBIS_CODEX_BRIDGE_SECRET", raising=False)
    monkeypatch.delenv("ANUBIS_CODEX_ACCOUNT_POOL", raising=False)
    return TestClient(bridge.build_app(provider=FakeProvider()))


CHAT = {"model": "gpt-5.6-sol", "messages": [{"role": "user", "content": "grade"}]}
RESPONSES = {"model": "gpt-5.6-sol", "input": "grade"}


def test_keepalive_default_stays_below_sidecar_idle_timeout(monkeypatch):
    monkeypatch.delenv("ANUBIS_CODEX_KEEPALIVE_SEC", raising=False)
    assert bridge._keepalive_interval() == 5.0


def test_keepalive_interval_accepts_override(monkeypatch):
    monkeypatch.setenv("ANUBIS_CODEX_KEEPALIVE_SEC", "2.5")
    assert bridge._keepalive_interval() == 2.5


def test_invalid_keepalive_interval_uses_safe_default(monkeypatch):
    monkeypatch.setenv("ANUBIS_CODEX_KEEPALIVE_SEC", "invalid")
    assert bridge._keepalive_interval() == 5.0


def test_fast_chat_is_plain_json(monkeypatch):
    client = make_client(monkeypatch, delay=0)
    r = client.post("/v1/chat/completions", json=CHAT)
    assert r.status_code == 200
    assert "x-kaiju-bridge-mode" not in r.headers
    assert r.json()["choices"][0]["message"]["content"] == "graded"


def test_slow_chat_commits_headers_early_and_body_parses(monkeypatch):
    client = make_client(monkeypatch, delay=SLOW)
    r = client.post("/v1/chat/completions", json=CHAT)
    assert r.status_code == 200
    assert r.headers["x-kaiju-bridge-mode"] == "early-headers"
    assert r.headers["content-type"].startswith("application/json")
    assert r.content.startswith(b" ")
    body = json.loads(r.content)
    assert body["object"] == "chat.completion"
    assert body["choices"][0]["message"]["content"] == "graded"


def test_slow_responses_endpoint_commits_headers_early(monkeypatch):
    client = make_client(monkeypatch, delay=SLOW)
    r = client.post("/v1/responses", json=RESPONSES)
    assert r.headers["x-kaiju-bridge-mode"] == "early-headers"
    body = json.loads(r.content)
    assert body["id"] == "resp_1"
    assert body["output"][0]["content"][0]["text"] == "graded"


def test_fast_upstream_error_keeps_real_status(monkeypatch):
    client = make_client(monkeypatch, delay=0, status=400)
    r = client.post("/v1/chat/completions", json=CHAT)
    assert r.status_code == 400
    assert "x-kaiju-bridge-mode" not in r.headers


def test_slow_upstream_error_aborts_instead_of_faking_success(monkeypatch):
    client = make_client(monkeypatch, delay=SLOW, status=500)
    with pytest.raises(bridge._LateUpstreamError):
        client.post("/v1/chat/completions", json=CHAT)


def test_grace_zero_restores_old_behaviour(monkeypatch):
    client = make_client(monkeypatch, delay=SLOW, grace=0)
    r = client.post("/v1/chat/completions", json=CHAT)
    assert r.status_code == 200
    assert "x-kaiju-bridge-mode" not in r.headers
    assert not r.content.startswith(b" ")
