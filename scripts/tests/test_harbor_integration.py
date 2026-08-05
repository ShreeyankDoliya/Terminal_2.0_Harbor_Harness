"""The contract between the bridge and the harness.

`run-with-subscription.sh` makes no changes to the harness: it relies on
Harbor's stock ``claude-code`` agent forwarding ``ANTHROPIC_BASE_URL`` and
``ANTHROPIC_API_KEY`` into the task container. If that ever stops being true,
pilots would silently fall back to whatever credential the agent finds next —
billing an API key instead of the subscription — with no visible error. This
test fails loudly instead.

Skipped unless Harbor is importable (it lives in the `harness/` submodule and
is not a dependency of `scripts/`). Run it from `anubis/harness` with that
project's interpreter::

    .venv/bin/python -m pytest ../scripts/tests/test_harbor_integration.py -q
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from claude_oauth.launcher import ClaudeOAuthBridge

harbor_claude_code = pytest.importorskip(
    "harbor.agents.installed.claude_code",
    reason="Harbor not importable — run from the harness project to exercise this test",
)

_MODEL = "anthropic/claude-opus-4-1"

# Anything left set here could route the agent around the bridge.
_AUTH_VARS = (
    "CLAUDE_FORCE_OAUTH",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "AWS_BEARER_TOKEN_BEDROCK",
)


def _mock_environment():
    """An AsyncMock BaseEnvironment whose exec() always succeeds."""
    environment = AsyncMock()
    environment.default_user = "agent"
    environment.exec.return_value = AsyncMock(return_code=0, stdout="", stderr="")
    return environment


def _exec_envs(environment) -> list[dict]:
    return [call.kwargs.get("env", {}) for call in environment.exec.call_args_list]


@pytest.mark.asyncio
async def test_bridge_env_reaches_the_task_container(monkeypatch, tmp_path):
    for var in _AUTH_VARS:
        monkeypatch.delenv(var, raising=False)

    bridge = ClaudeOAuthBridge(
        port=8765,
        host="127.0.0.1",
        container_host="host.docker.internal",
        bridge_secret="verification-secret",
    )
    # Exactly what launcher.run_with_bridge() injects into the child process.
    for key, value in bridge.client_env().items():
        monkeypatch.setenv(key, value)

    environment = _mock_environment()
    agent = harbor_claude_code.ClaudeCode(logs_dir=tmp_path, model_name=_MODEL)
    await agent.run("do something", environment, AsyncMock())

    envs = _exec_envs(environment)
    assert envs, "the agent never exec'd anything"
    assert any(
        e.get("ANTHROPIC_BASE_URL") == "http://host.docker.internal:8765" for e in envs
    ), "bridge base URL never reached the container — pilots would bypass the subscription"
    assert any(
        e.get("ANTHROPIC_API_KEY") == "verification-secret" for e in envs
    ), "bridge secret never reached the container — the bridge would reject every request"
