#!/usr/bin/env python3
"""Harbor runner script for OpenHands SDK agent."""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from openhands.sdk import (
    LLM,
    Agent,
    AgentContext,
    Conversation,
    Tool,
    get_logger,
)
from openhands.sdk.context import Skill
from openhands.sdk.event import (
    ActionEvent,
    MessageEvent,
    ObservationEvent,
    TokenEvent,
)
from openhands.tools.file_editor import FileEditorTool
from openhands.tools.task_tracker import TaskTrackerTool
from openhands.tools.terminal import TerminalTool

logger = get_logger(__name__)


def load_skill_from_file(skill_path: Path) -> Skill | None:
    """Load a skill from a SKILL.md file."""
    if not skill_path.exists():
        return None

    content = skill_path.read_text()
    name = skill_path.parent.name

    return Skill(
        name=name,
        content=content,
        source=str(skill_path),
        trigger=None,  # Always active
    )


def discover_skills(skill_paths: list[str]) -> list[Skill]:
    """Discover skills from SkillsBench skill paths."""
    seen_names: set[str] = set()
    skills: list[Skill] = []

    for base_path_str in skill_paths:
        base_path = Path(base_path_str).expanduser()
        if not base_path.exists():
            continue

        # Look for SKILL.md files in immediate subdirectories
        for skill_dir in base_path.iterdir():
            if not skill_dir.is_dir():
                continue

            skill_file = skill_dir / "SKILL.md"
            if skill_file.exists():
                skill = load_skill_from_file(skill_file)
                if skill and skill.name not in seen_names:
                    seen_names.add(skill.name)
                    skills.append(skill)
                    logger.debug(f"Loaded skill: {skill.name} from {skill_file}")

    return skills


def _anubis_cache_write_tokens(usage):
    # anubis patch 7: cache-write usage. Bedrock bills cache writes well above
    # cache reads, and the counter name moves between OpenHands releases.
    getter = usage.get if hasattr(usage, "get") else lambda k: getattr(usage, k, None)
    for key in ('cache_write_tokens', 'cache_creation_tokens', 'cache_creation_input_tokens', 'cache_write_input_tokens'):
        value = getter(key)
        if isinstance(value, int):
            return value
    return 0


def build_trajectory(
    events: list[dict[str, Any]],
    llm_metrics: dict[str, Any],
    model_name: str,
    system_prompt: str | None = None,
    tool_definitions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build an ATIF-format trajectory from conversation events."""
    steps: list[dict[str, Any]] = []
    step_id = 1

    for event in events:
        event_type = event.get("type", "")

        if event_type == "user_message":
            steps.append(
                {
                    "step_id": step_id,
                    "timestamp": event.get("timestamp"),
                    "source": "user",
                    "message": event.get("content", ""),
                }
            )
            step_id += 1

        elif event_type == "assistant_message":
            step: dict[str, Any] = {
                "step_id": step_id,
                "timestamp": event.get("timestamp"),
                "source": "agent",
                "message": event.get("content", ""),
                "model_name": model_name,
            }

            # Add tool calls if present
            tool_calls = event.get("tool_calls", [])
            if tool_calls:
                step["tool_calls"] = [
                    {
                        "tool_call_id": tc.get("id", ""),
                        "function_name": tc.get("name", ""),
                        "arguments": tc.get("arguments", {}),
                    }
                    for tc in tool_calls
                ]

            token_data = event.get("token_ids")
            if token_data:
                step["metrics"] = {
                    "prompt_token_ids": token_data.get("prompt_token_ids", []),
                    "completion_token_ids": token_data.get("response_token_ids", []),
                }

            steps.append(step)
            step_id += 1

        elif event_type == "tool_result":
            # Find the previous step and add observation
            if steps and steps[-1].get("source") == "agent":
                steps[-1]["observation"] = {
                    "results": [
                        {
                            "source_call_id": event.get("tool_call_id"),
                            "content": event.get("content", ""),
                        }
                    ]
                }

    if system_prompt:
        system_step: dict[str, Any] = {
            "step_id": 0,
            "timestamp": steps[0]["timestamp"] if steps else None,
            "source": "system",
            "message": system_prompt,
        }
        steps.insert(0, system_step)

    for i, step in enumerate(steps):
        step["step_id"] = i + 1

    trajectory = {
        "schema_version": "ATIF-v1.5",
        "session_id": os.environ.get("SESSION_ID", "harbor-session"),
        "agent": {
            "name": "openhands-sdk",
            "tool_definitions": tool_definitions if tool_definitions else None,
            "version": "unknown",  # Will be filled by SDK
        },
        "steps": steps,
        "final_metrics": {
            "total_prompt_tokens": llm_metrics.get("prompt_tokens", 0),
            "total_completion_tokens": llm_metrics.get("completion_tokens", 0),
            "total_cached_tokens": llm_metrics.get("cached_tokens", 0),
            "extra": {
                "total_cache_read_input_tokens": llm_metrics.get(
                    "cached_tokens", 0
                ),
                "total_cache_creation_input_tokens": llm_metrics.get(
                    "cache_write_tokens", 0
                ),
            },
            "total_cost_usd": llm_metrics.get("cost_usd", 0.0),
        },
    }

    return trajectory


def _build_events_snapshot(conversation, llm, agent):
    token_usage = llm.metrics.accumulated_token_usage
    metrics = {
        "prompt_tokens": token_usage.prompt_tokens if token_usage else 0,
        "completion_tokens": token_usage.completion_tokens if token_usage else 0,
        "cached_tokens": token_usage.cache_read_tokens if token_usage else 0,
        "cache_write_tokens": _anubis_cache_write_tokens(token_usage),
        "cost_usd": llm.metrics.accumulated_cost,
    }

    system_prompt = None
    tool_definitions: list[dict[str, Any]] = []
    try:
        system_prompt = agent.static_system_message
    except Exception:
        pass
    try:
        for _tool_name, tool_obj in agent.tools_map.items():
            tool_definitions.append(tool_obj.to_openai_tool())
    except Exception:
        pass

    events_list: list[dict[str, Any]] = []
    last_agent_timestamp: str | None = None
    for event in conversation.state.events:
        if isinstance(event, MessageEvent):
            content = ""
            if event.llm_message:
                msg_content = getattr(event.llm_message, "content", None)
                if isinstance(msg_content, list):
                    content = "\n".join(
                        getattr(c, "text", str(c))
                        for c in msg_content
                        if getattr(c, "text", None)
                    )
                elif msg_content:
                    content = str(msg_content)
            if event.source == "user":
                events_list.append(
                    {
                        "type": "user_message",
                        "content": content,
                        "timestamp": event.timestamp,
                    }
                )
            elif event.source == "agent":
                entry: dict[str, Any] = {
                    "type": "assistant_message",
                    "content": content,
                    "timestamp": event.timestamp,
                }
                events_list.append(entry)
                last_agent_timestamp = event.timestamp
        elif isinstance(event, ActionEvent):
            tool_call_args: dict[str, Any] = {}
            if event.tool_call and hasattr(event.tool_call, "function"):
                raw_args = getattr(event.tool_call.function, "arguments", None)
                if isinstance(raw_args, str):
                    try:
                        tool_call_args = json.loads(raw_args)
                    except json.JSONDecodeError:
                        tool_call_args = {"raw": raw_args}
                elif isinstance(raw_args, dict):
                    tool_call_args = raw_args
            if not tool_call_args and event.action:
                try:
                    action_dict = (
                        event.action.model_dump()
                        if hasattr(event.action, "model_dump")
                        else vars(event.action)
                    )
                    tool_call_args = {
                        k: v
                        for k, v in action_dict.items()
                        if k != "kind" and v is not None
                    }
                except Exception:
                    pass
            entry = {
                "type": "assistant_message",
                "content": "",
                "timestamp": event.timestamp,
                "tool_calls": [
                    {
                        "id": event.tool_call_id,
                        "name": event.tool_name,
                        "arguments": tool_call_args,
                    }
                ],
            }
            events_list.append(entry)
            last_agent_timestamp = event.timestamp
        elif isinstance(event, ObservationEvent):
            obs_content = ""
            if event.observation:
                obs_raw = getattr(event.observation, "content", None)
                if isinstance(obs_raw, list):
                    obs_content = "\n".join(
                        getattr(c, "text", str(c))
                        for c in obs_raw
                        if getattr(c, "text", None)
                    )
                elif obs_raw:
                    obs_content = str(obs_raw)
                else:
                    obs_content = str(event.observation)
            events_list.append(
                {
                    "type": "tool_result",
                    "tool_call_id": event.tool_call_id,
                    "content": obs_content,
                    "timestamp": event.timestamp,
                }
            )
        elif isinstance(event, TokenEvent):
            if last_agent_timestamp and events_list:
                for ev in reversed(events_list):
                    if ev.get("timestamp") == last_agent_timestamp:
                        ev["token_ids"] = {
                            "prompt_token_ids": getattr(event, "prompt_token_ids", []),
                            "response_token_ids": getattr(
                                event, "response_token_ids", []
                            ),
                        }
                        break

    return events_list, metrics, system_prompt, tool_definitions


def main():
    parser = argparse.ArgumentParser(description="Run OpenHands SDK agent")
    parser.add_argument("--instruction", help="Task instruction")
    parser.add_argument("--instruction-file", help="File holding the task instruction")
    parser.add_argument("--logs-dir", required=True, help="Directory for logs")
    parser.add_argument(
        "--trajectory-path", required=True, help="Path to save trajectory"
    )
    args = parser.parse_args()
    if args.instruction_file:
        args.instruction = Path(args.instruction_file).read_text()
    if args.instruction is None:
        parser.error("--instruction or --instruction-file is required")

    # Get configuration from environment
    model = os.environ.get("LLM_MODEL", "anthropic/claude-sonnet-4-5-20250929")
    api_key = os.environ.get("LLM_API_KEY")
    base_url = os.environ.get("LLM_BASE_URL")

    if not api_key:
        print("Error: LLM_API_KEY environment variable not set", file=sys.stderr)
        sys.exit(1)

    # Create logs directory
    logs_dir = Path(args.logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)

    # Parse optional litellm extra body (for token ID collection with SGLang/vLLM)
    litellm_extra_body: dict[str, Any] = {}
    extra_body_raw = os.environ.get("LITELLM_EXTRA_BODY")
    if extra_body_raw:
        litellm_extra_body = json.loads(extra_body_raw)
        logger.debug(f"LiteLLM extra body: {litellm_extra_body}")

    # anubis patch 6: zero-cost Bedrock DNS/TLS readiness. This runs inside
    # the task container's real egress-controlled network namespace and must
    # succeed before Conversation can issue the first paid model request.
    if model.startswith("bedrock/arn:"):
        import socket
        import ssl

        _arn_parts = model.removeprefix("bedrock/").split(":", 5)
        if len(_arn_parts) != 6 or not _arn_parts[3]:
            raise ValueError("Bedrock runtime model has no ARN region")
        _region = os.environ.get("AWS_REGION_NAME") or os.environ.get("AWS_REGION")
        if _region and _region != _arn_parts[3]:
            raise ValueError("Bedrock runtime model region does not match AWS region")
        _host = f"bedrock-runtime.{_region or _arn_parts[3]}.amazonaws.com"
        # anubis patch 11: retry Bedrock readiness check with backoff.
        # Rationale (empirical, Nov 17 6d65cb68 three consecutive failures):
        # When the task's env.network_mode is 'no-network' and agent.network_mode
        # is 'allowlist', the egress sidecar's network-policy reloads allow-list
        # + gost config at agent phase start. During that transition (typically
        # 1-3s but can spike to 10s on cold Docker Desktop), the container's
        # resolver fails getaddrinfo for allow-listed hosts with [Errno -3]
        # Temporary failure in name resolution. The original single-shot
        # readiness check (timeout=10) aborted the whole trial on this
        # transient. Retrying 6 times with 5s backoff tolerates up to 30s of
        # DNS/egress instability without masking a real misconfiguration.
        _last_exc: Optional[OSError] = None
        for _attempt in range(1, 7):
            try:
                with socket.create_connection((_host, 443), timeout=10) as _tcp:
                    with ssl.create_default_context().wrap_socket(
                        _tcp, server_hostname=_host
                    ):
                        pass
                _last_exc = None
                break
            except OSError as exc:
                _last_exc = exc
                print(
                    f"[bedrock-readiness] attempt {_attempt}/6 failed for "
                    f"{_host}: {type(exc).__name__}: {exc}; retrying in 5s",
                    flush=True,
                )
                import time as _time

                _time.sleep(5)
        if _last_exc is not None:
            raise RuntimeError(
                f"Bedrock readiness check failed for {_host} after 6 attempts: "
                f"{_last_exc}"
            ) from _last_exc
        print(f"Bedrock readiness check passed: {_host}")

    # Configure LLM
    llm_kwargs: dict[str, Any] = {
        "model": model,
        "api_key": api_key,
        "base_url": base_url,
    }
    if litellm_extra_body:
        llm_kwargs["litellm_extra_body"] = litellm_extra_body
    reasoning_effort_raw = os.environ.get("LLM_REASONING_EFFORT")
    if reasoning_effort_raw:
        llm_kwargs["reasoning_effort"] = reasoning_effort_raw
    temperature_raw = os.environ.get("LLM_TEMPERATURE")
    if temperature_raw:
        llm_kwargs["temperature"] = float(temperature_raw)
    # anubis patch 3: this runner only ever forwarded model/api_key/base_url/
    # temperature, so every other LLM_* the wrapper injects was silently
    # dropped and the SDK defaults applied (num_retries=5, stream=False,
    # extended_thinking_budget=200000). stream=True is the load-bearing one:
    # the OAuth bridge has a keepalive streaming path, while non-streaming
    # Opus turns get cut with httpx.RemoteProtocolError (connection closed,
    # no response). Set LLM_STREAM=0 to fall back to non-streaming.
    if os.environ.get("LLM_STREAM", "1") == "1":
        llm_kwargs["stream"] = True
    for _env, _key in (
        ("LLM_NUM_RETRIES", "num_retries"),
        ("LLM_MAX_OUTPUT_TOKENS", "max_output_tokens"),
        ("LLM_EXTENDED_THINKING_BUDGET", "extended_thinking_budget"),
    ):
        _raw = os.environ.get(_env)
        if _raw:
            llm_kwargs[_key] = int(_raw)
    llm = LLM(**llm_kwargs)

    # Configure tools
    tools = [
        Tool(name=TerminalTool.name),
        Tool(name=FileEditorTool.name),
        Tool(name=TaskTrackerTool.name),
    ]

    # Load skills if enabled
    skills: list[Skill] = []
    if os.environ.get("LOAD_SKILLS", "1") == "1":
        skill_paths_str = os.environ.get("SKILL_PATHS", "")
        if skill_paths_str:
            skill_paths = skill_paths_str.split(":")
            skills = discover_skills(skill_paths)
            logger.debug(f"Loaded {len(skills)} skills")

    # Create agent context with skills
    agent_context = AgentContext(skills=skills)

    # Parse MCP server config from environment (serialized by openhands_sdk.py).
    # OpenHands SDK >=1.35 expects a flat dict[str, MCPServer], not the older
    # Claude-style {"mcpServers": {...}} wrapper.
    mcp_config = None
    mcp_servers_raw = os.environ.get("MCP_SERVERS_JSON")
    if mcp_servers_raw:
        mcp_servers = json.loads(mcp_servers_raw)
        mcp_config = {}
        for mcp in mcp_servers:
            server_name = mcp.get("name", "mcp-server")
            transport = mcp.get("transport", "stdio")
            server_cfg: dict[str, Any] = {}
            if transport == "stdio":
                if mcp.get("command"):
                    server_cfg["command"] = mcp["command"]
                if mcp.get("args"):
                    server_cfg["args"] = mcp["args"]
            else:
                if mcp.get("url"):
                    server_cfg["url"] = mcp["url"]
                # Harbor transports (http, streamable-http, sse) match the SDK.
                server_cfg["transport"] = transport
            mcp_config[server_name] = server_cfg
        logger.debug(f"MCP config: {json.dumps(mcp_config, indent=2)}")

    # Create agent (with optional MCP config)
    agent_kwargs: dict[str, Any] = {
        "llm": llm,
        "tools": tools,
        "agent_context": agent_context,
    }
    if mcp_config:
        agent_kwargs["mcp_config"] = mcp_config
    agent = Agent(**agent_kwargs)

    # Run conversation
    # Use the container's current working directory (set by Dockerfile WORKDIR)
    workspace = os.getcwd()
    conv_kwargs: dict[str, Any] = {"agent": agent, "workspace": workspace}
    max_iter_raw = os.environ.get("MAX_ITERATIONS")
    if max_iter_raw:
        conv_kwargs["max_iteration_per_run"] = int(max_iter_raw)
        logger.debug(f"Max iterations per run: {max_iter_raw}")
    # anubis patch 3 (cont.): LLM.stream is silently discarded unless an
    # on_token callback reaches llm.completion (sdk/llm/llm.py: 'Streaming
    # requested without an on_token callback'). Conversation.token_callbacks
    # is the only public route: it becomes _on_token -> agent.step(on_token=)
    # -> StreamContext.token_callback -> llm.completion(on_token=). Verified:
    # without this the wire body carries stream=None, with it stream=True.
    # Non-streaming matters because a sealed task proxies all container TCP
    # through gost, which drops a connection that sits silent for minutes
    # while Opus thinks -- surfacing as RemoteProtocolError/ApiOverloadedError.
    if llm_kwargs.get("stream"):
        conv_kwargs["token_callbacks"] = [lambda _chunk: None]

    # anubis patch 6: override OpenHands SDK stuck detection for weaker models
    # (GLM-5.3 blows its output budget on reasoning tokens and emits empty
    # responses, hitting the default monologue_threshold=3 at step 12/1000;
    # evidence: Nov 10 a78eb6ed run at local_conversation.py:770). The only
    # SDK knobs are Conversation kwargs stuck_detection: bool and
    # stuck_detection_thresholds: Mapping[str,int]; neither has an env var
    # upstream. Source: openhands/sdk/conversation/types.py StuckDetectionThresholds.
    stuck_detection_raw = os.environ.get("OH_STUCK_DETECTION")
    if stuck_detection_raw is not None:
        conv_kwargs["stuck_detection"] = stuck_detection_raw.lower() not in ("0", "false", "off", "no")
    threshold_overrides: dict[str, int] = {}
    for key, env_name in (
        ("monologue", "OH_STUCK_MONOLOGUE_THRESHOLD"),
        ("action_observation", "OH_STUCK_ACTION_OBS_THRESHOLD"),
        ("action_error", "OH_STUCK_ACTION_ERROR_THRESHOLD"),
        ("alternating_pattern", "OH_STUCK_ALTERNATING_THRESHOLD"),
    ):
        raw = os.environ.get(env_name)
        if raw:
            try:
                threshold_overrides[key] = int(raw)
            except ValueError:
                logger.warning(f"ignoring non-integer {env_name}={raw!r}")
    if threshold_overrides:
        conv_kwargs["stuck_detection_thresholds"] = threshold_overrides
        logger.info(f"stuck detection thresholds overridden: {threshold_overrides}")

    conversation = Conversation(**conv_kwargs)

    print(f"Starting agent with instruction: {args.instruction[:200]}...")
    print(f"Using model: {model}")
    if temperature_raw:
        print(f"Temperature: {temperature_raw}")
    if max_iter_raw:
        print(f"Max iterations per run: {max_iter_raw}")
    print(f"Loaded {len(skills)} skills")
    if mcp_config:
        print(f"MCP servers: {list(mcp_config.keys())}")

    # anubis patch 7: persist a trajectory snapshot before the SDK conversation
    # starts, and re-snapshot on every signal/atexit, so a Harbor-side stdio
    # pipe drop (process.communicate BrokenPipe in docker.py:_collect_buffered_output)
    # that kills the host trial ALSO downloads a trajectory.json via trial.py's
    # finally:_sync_agent_output. Without this, SIGPIPE from closed host pipe
    # kills the container runner mid-`conversation.run()` and the end-of-run
    # serializer at lines 513-525 of this file never executes. Observed on
    # Nov 5 (97288d62, a5a61f0d) and Nov 10 (f885672a).
    import atexit
    import signal as _signal
    import tempfile
    _trajectory_path = Path(args.trajectory_path)
    _trajectory_path.parent.mkdir(parents=True, exist_ok=True)
    _snapshot_in_progress = {"flag": False}

    def _snapshot_trajectory() -> None:
        if _snapshot_in_progress["flag"]:
            return
        _snapshot_in_progress["flag"] = True
        try:
            events_snapshot, metrics_snapshot, sp_snapshot, td_snapshot = _build_events_snapshot(
                conversation, llm, agent
            )
            traj_snapshot = build_trajectory(
                events_snapshot, metrics_snapshot, model,
                system_prompt=sp_snapshot, tool_definitions=td_snapshot,
            )
            tmp_fd, tmp_path = tempfile.mkstemp(
                prefix=".trajectory.", suffix=".tmp", dir=str(_trajectory_path.parent)
            )
            try:
                with os.fdopen(tmp_fd, "w") as f:
                    json.dump(traj_snapshot, f, indent=2)
                os.replace(tmp_path, _trajectory_path)
            except Exception:
                try:
                    os.unlink(tmp_path)
                except FileNotFoundError:
                    pass
                raise
        except Exception as exc:
            logger.debug(f"trajectory snapshot failed: {exc!r}")
        finally:
            _snapshot_in_progress["flag"] = False

    def _signal_handler(signum, _frame):
        logger.warning(f"received signal {signum}; flushing trajectory snapshot")
        _snapshot_trajectory()
        _signal.signal(signum, _signal.SIG_DFL)
        os.kill(os.getpid(), signum)

    for _sig in (_signal.SIGTERM, _signal.SIGINT, _signal.SIGHUP):
        try:
            _signal.signal(_sig, _signal_handler)
        except (ValueError, OSError):
            pass
    atexit.register(_snapshot_trajectory)

    # anubis patch 10: periodic background flusher thread.
    # Rationale (empirical, Nov 15 2tarun batch 2fc5720e + f2800006):
    # Harbor's agent-phase timeout cancels the awaited docker-compose exec
    # from OUTSIDE the container (via SIGTERM->SIGKILL to the docker CLI, not
    # via a signal inside the container's Python process). Neither patch 7's
    # signal handlers nor atexit nor the finally block get a chance to run;
    # the container's filesystem is captured by Harbor at kill-time and
    # trajectory.json remains as the startup skeleton. A daemon thread that
    # flushes every 30s keeps trajectory.json within 30s of the latest state
    # regardless of how the process is killed.
    import threading
    _flush_stop = threading.Event()
    def _periodic_flush() -> None:
        # Wait with timeout so we can exit promptly when main thread signals.
        while not _flush_stop.wait(timeout=30.0):
            try:
                _snapshot_trajectory()
            except Exception as exc:
                logger.debug(f"periodic flush failed: {exc!r}")
    _flusher = threading.Thread(target=_periodic_flush, daemon=True, name="trajectory-flusher")
    _flusher.start()

    # Send instruction and run
    conversation.send_message(args.instruction)
    _snapshot_trajectory()
    try:
        conversation.run()
    finally:
        # Stop the periodic flusher first so our final snapshot is uncontended.
        _flush_stop.set()
        # Flush one more time in case the loop exited via exception
        # and before atexit has a chance to run its ordered handlers.
        _snapshot_trajectory()

    events_list, metrics, system_prompt, tool_definitions = _build_events_snapshot(
        conversation, llm, agent
    )
    if system_prompt:
        print(f"Captured system prompt ({len(system_prompt)} chars)")
    print(f"Captured {len(tool_definitions)} tool definitions")

    # Build and save trajectory
    trajectory = build_trajectory(
        events_list,
        metrics,
        model,
        system_prompt=system_prompt,
        tool_definitions=tool_definitions,
    )

    trajectory_path = Path(args.trajectory_path)
    trajectory_path.parent.mkdir(parents=True, exist_ok=True)
    with open(trajectory_path, "w") as f:
        json.dump(trajectory, f, indent=2)

    print(f"Agent completed. Trajectory saved to {trajectory_path}")
    print(f"Total cost: ${metrics['cost_usd']:.4f}")


if __name__ == "__main__":
    main()
