"""Unit tests for OpenHands MCP server integration."""

import json
from unittest.mock import AsyncMock

import pytest

from harbor.agents.installed.openhands import OpenHands
from harbor.models.task.config import MCPServerConfig


class TestBuildMCPConfigToml:
    """Test _build_mcp_config_toml() output."""

    def test_no_mcp_servers_returns_none(self, temp_dir):
        agent = OpenHands(logs_dir=temp_dir)
        assert agent._build_mcp_config_toml() is None

    def test_sse_server(self, temp_dir):
        servers = [
            MCPServerConfig(
                name="mcp-server", transport="sse", url="http://mcp-server:8000/sse"
            )
        ]
        agent = OpenHands(logs_dir=temp_dir, mcp_servers=servers)
        result = agent._build_mcp_config_toml()

        assert "[mcp]" in result
        assert 'sse_servers = [{url = "http://mcp-server:8000/sse"}]' in result
        assert "shttp_servers" not in result
        assert "stdio_servers" not in result

    def test_streamable_http_server(self, temp_dir):
        servers = [
            MCPServerConfig(
                name="mcp-server",
                transport="streamable-http",
                url="http://mcp-server:8000/mcp",
            )
        ]
        agent = OpenHands(logs_dir=temp_dir, mcp_servers=servers)
        result = agent._build_mcp_config_toml()

        assert "[mcp]" in result
        assert 'shttp_servers = [{url = "http://mcp-server:8000/mcp"}]' in result
        assert "sse_servers" not in result
        assert "stdio_servers" not in result

    def test_stdio_server(self, temp_dir):
        servers = [
            MCPServerConfig(
                name="stdio-server",
                transport="stdio",
                command="npx",
                args=["-y", "my-mcp"],
            )
        ]
        agent = OpenHands(logs_dir=temp_dir, mcp_servers=servers)
        result = agent._build_mcp_config_toml()

        assert "[mcp]" in result
        assert (
            'stdio_servers = [{name = "stdio-server", command = "npx", args = ["-y", "my-mcp"]}]'
            in result
        )
        assert "sse_servers" not in result
        assert "shttp_servers" not in result

    def test_multiple_servers(self, temp_dir):
        servers = [
            MCPServerConfig(name="server-a", transport="sse", url="http://a:8000/sse"),
            MCPServerConfig(
                name="server-b",
                transport="streamable-http",
                url="http://b:8000/mcp",
            ),
            MCPServerConfig(name="server-c", transport="stdio", command="server-c"),
        ]
        agent = OpenHands(logs_dir=temp_dir, mcp_servers=servers)
        result = agent._build_mcp_config_toml()

        assert "sse_servers" in result
        assert "shttp_servers" in result
        assert "stdio_servers" in result


class TestCreateRunAgentCommandsMCP:
    """Test that run() handles MCP servers correctly."""

    @pytest.fixture(autouse=True)
    def _set_env(self, monkeypatch):
        monkeypatch.setenv("LLM_API_KEY", "test-key")
        monkeypatch.setenv("LLM_MODEL", "test-model")

    @pytest.mark.asyncio
    async def test_no_mcp_servers_single_exec(self, temp_dir):
        agent = OpenHands(logs_dir=temp_dir)
        mock_env = AsyncMock()
        mock_env.exec.return_value = AsyncMock(return_code=0, stdout="", stderr="")
        await agent.run("do something", mock_env, AsyncMock())
        exec_calls = mock_env.exec.call_args_list
        assert len(exec_calls) == 1
        assert "--config-file" not in exec_calls[0].kwargs["command"]

    @pytest.mark.asyncio
    async def test_runtime_model_override_preserves_metadata_label(self, temp_dir):
        agent = OpenHands(
            logs_dir=temp_dir,
            model_name="glm-5.3",
            extra_env={"LLM_API_KEY": "test-key", "LLM_RUNTIME_MODEL": "bedrock/arn:test"},
        )
        mock_env = AsyncMock()
        mock_env.exec.return_value = AsyncMock(return_code=0, stdout="", stderr="")
        await agent.run("do something", mock_env, AsyncMock())
        assert agent.model_name == "glm-5.3"
        assert mock_env.exec.call_args.kwargs["env"]["LLM_MODEL"] == "bedrock/arn:test"

    @pytest.mark.asyncio
    async def test_mcp_servers_writes_config_and_passes_flag(self, temp_dir):
        servers = [
            MCPServerConfig(
                name="mcp-server",
                transport="streamable-http",
                url="http://mcp-server:8000/mcp",
            )
        ]
        agent = OpenHands(logs_dir=temp_dir, mcp_servers=servers)
        mock_env = AsyncMock()
        mock_env.exec.return_value = AsyncMock(return_code=0, stdout="", stderr="")
        await agent.run("do something", mock_env, AsyncMock())
        exec_calls = mock_env.exec.call_args_list
        assert len(exec_calls) == 2
        setup_cmd = exec_calls[0].kwargs["command"]
        run_cmd = exec_calls[1].kwargs["command"]
        assert "$HOME/.openhands/config.toml" in setup_cmd
        assert "[mcp]" in setup_cmd
        assert "--config-file" in run_cmd
        assert "$HOME/.openhands/config.toml" in run_cmd


class TestCacheUsageSplit:
    """Cache reads and cache writes must be recorded separately."""

    def test_no_cache_usage_leaves_extra_unset(self, temp_dir):
        agent = OpenHands(logs_dir=temp_dir)
        assert agent._cache_usage_extra(0, 0) is None

    def test_cache_usage_is_split_into_read_and_write(self, temp_dir):
        agent = OpenHands(logs_dir=temp_dir)
        assert agent._cache_usage_extra(900, 40) == {
            "total_cache_read_input_tokens": 900,
            "total_cache_creation_input_tokens": 40,
        }

    @pytest.mark.parametrize(
        "key",
        [
            "cache_write_tokens",
            "cache_creation_tokens",
            "cache_creation_input_tokens",
            "cache_write_input_tokens",
        ],
    )
    def test_cache_write_counter_aliases_are_recognised(self, temp_dir, key):
        agent = OpenHands(logs_dir=temp_dir)
        assert agent._read_cache_write_tokens({key: 77}) == 77

    def test_unknown_cache_write_counter_reads_as_zero(self, temp_dir):
        agent = OpenHands(logs_dir=temp_dir)
        assert agent._read_cache_write_tokens({"something_else": 5}) == 0

    def test_events_trajectory_records_cache_write_tokens(self, temp_dir):
        agent = OpenHands(logs_dir=temp_dir)
        events_dir = temp_dir / "session" / "events"
        events_dir.mkdir(parents=True)
        (events_dir / "0.json").write_text(
            json.dumps(
                {
                    "source": "agent",
                    "message": "done",
                    "timestamp": "2026-01-01T00:00:00",
                    "llm_metrics": {
                        "accumulated_cost": 1.25,
                        "accumulated_token_usage": {
                            "prompt_tokens": 1000,
                            "completion_tokens": 50,
                            "cache_read_tokens": 900,
                            "cache_write_tokens": 40,
                        },
                    },
                }
            )
        )

        trajectory = agent._convert_events_to_trajectory(events_dir)

        assert trajectory is not None
        assert trajectory.final_metrics.total_cached_tokens == 900
        assert trajectory.final_metrics.extra == {
            "total_cache_read_input_tokens": 900,
            "total_cache_creation_input_tokens": 40,
        }

    def test_completions_trajectory_sums_cache_write_tokens(self, temp_dir):
        agent = OpenHands(logs_dir=temp_dir)
        events_dir = temp_dir / "session" / "events"
        events_dir.mkdir(parents=True)
        completions_dir = temp_dir / "session" / "llm_completions"
        completions_dir.mkdir(parents=True)

        for index, cache_write in enumerate((15, 25)):
            (completions_dir / f"model-17000000{index}.0.json").write_text(
                json.dumps(
                    {
                        "messages": [
                            {"role": "system", "content": [{"text": "sys"}]},
                            {"role": "user", "content": [{"text": "task"}]},
                        ],
                        "response": {
                            "choices": [{"message": {"content": "ok"}}],
                            "usage": {
                                "prompt_tokens": 100,
                                "completion_tokens": 10,
                                "cache_read_tokens": 60,
                                "cache_creation_input_tokens": cache_write,
                            }
                        },
                        "timestamp": 1700000000.0 + index,
                        "cost": 0.5,
                    }
                )
            )

        trajectory = agent._convert_completions_to_trajectory(
            completions_dir, events_dir
        )

        assert trajectory is not None
        assert trajectory.final_metrics.extra["total_cache_creation_input_tokens"] == 40
