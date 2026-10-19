"""ACP (Agent Client Protocol) session wrapper for kiro-cli acp.

Implements the real ACP JSON-RPC protocol as spoken by `kiro-cli acp`:

- `initialize` -> returns agent capabilities
- `session/new` {cwd, mcpServers} -> returns {sessionId, modes}
- `session/prompt` {sessionId, prompt:[{type:"text",text:"..."}]} ->
    streams `session/update` notifications with
    `update.sessionUpdate == "agent_message_chunk"` and
    `update.content == {type:"text", text:"..."}`;
    final response for the request id carries `{stopReason:"end_turn"|...}`.

Everything prefixed with `_kiro.dev/` is a notification we ignore.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator, Optional

logger = logging.getLogger(__name__)

# kiro-cli acp emits large JSON-RPC payloads (session/update with full agent
# messages); asyncio's default 64KB StreamReader limit is far too small.
_STDOUT_BUFFER_LIMIT = 10 * 1024 * 1024  # 10MB


class SessionState(Enum):
    IDLE = "idle"
    STARTING = "starting"
    READY = "ready"
    PROMPTING = "prompting"
    CLOSED = "closed"


@dataclass
class PromptChunk:
    """A piece of streamed output from the agent."""
    kind: str  # "text" | "thought" | "tool_call" | "stop"
    text: str = ""
    stop_reason: Optional[str] = None
    raw: dict = field(default_factory=dict)


class ACPSession:
    """One `kiro-cli acp` subprocess, one ACP session.

    Lifecycle: start() -> prompt() ... prompt() -> close().
    Not thread-safe. Serialize prompt() calls through an asyncio.Lock.
    """

    def __init__(
        self,
        model: str,
        kiro_cli_path: str = "/opt/homebrew/bin/kiro-cli",
        cwd: Optional[str] = None,
        trust_all_tools: bool = True,
        agent: Optional[str] = None,
    ) -> None:
        self.model = model
        self.kiro_cli_path = kiro_cli_path
        self.cwd = cwd or os.getcwd()
        self.trust_all_tools = trust_all_tools
        self.agent = agent

        self.process: Optional[asyncio.subprocess.Process] = None
        self.state = SessionState.IDLE
        self.session_id: Optional[str] = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._update_queue: Optional[asyncio.Queue] = None
        self._reader_task: Optional[asyncio.Task] = None
        self._stderr_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()

    # ---------- lifecycle ----------

    async def start(self) -> None:
        if self.state != SessionState.IDLE:
            raise RuntimeError(f"start() in state {self.state}")
        self.state = SessionState.STARTING

        argv = [self.kiro_cli_path, "acp", "--model", self.model]
        if self.trust_all_tools:
            argv.append("--trust-all-tools")
        if self.agent:
            argv.extend(["--agent", self.agent])

        logger.info("spawning: %s", " ".join(argv))
        self.process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=_STDOUT_BUFFER_LIMIT,
            cwd=self.cwd,
        )

        self._update_queue = asyncio.Queue()
        self._reader_task = asyncio.create_task(self._read_stdout())
        self._stderr_task = asyncio.create_task(self._drain_stderr())

        # 1) initialize
        await self._request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {
                    "fs": {"readTextFile": False, "writeTextFile": False},
                    "terminal": False,
                },
            },
            timeout=15,
        )

        # 2) session/new
        new_resp = await self._request(
            "session/new",
            {"cwd": self.cwd, "mcpServers": []},
            timeout=30,
        )
        self.session_id = new_resp.get("sessionId")
        if not self.session_id:
            raise RuntimeError(f"session/new returned no sessionId: {new_resp}")

        self.state = SessionState.READY
        logger.info("ACP session ready id=%s model=%s", self.session_id, self.model)

    async def close(self) -> None:
        if self.state == SessionState.CLOSED:
            return
        self.state = SessionState.CLOSED
        if self.process:
            try:
                if self.process.stdin and not self.process.stdin.is_closing():
                    self.process.stdin.close()
            except Exception:
                pass
            try:
                self.process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(self.process.wait(), timeout=3)
            except asyncio.TimeoutError:
                try:
                    self.process.kill()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(self.process.wait(), timeout=2)
                except asyncio.TimeoutError:
                    pass
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(RuntimeError("session closed"))
        self._pending.clear()
        for t in (self._reader_task, self._stderr_task):
            if t and not t.done():
                t.cancel()

    # ---------- prompting ----------

    async def prompt(self, text: str, timeout: float = 300.0) -> AsyncIterator[PromptChunk]:
        """Send one user turn, async-yield chunks until end_turn / stop."""
        if self.state != SessionState.READY:
            raise RuntimeError(f"prompt() in state {self.state}")
        async with self._lock:
            self.state = SessionState.PROMPTING
            try:
                async for chunk in self._prompt_once(text, timeout):
                    yield chunk
            finally:
                self.state = SessionState.READY

    async def _prompt_once(self, text: str, timeout: float) -> AsyncIterator[PromptChunk]:
        req_id = self._alloc_id()
        req_fut: asyncio.Future = asyncio.get_event_loop().create_future()
        self._pending[req_id] = req_fut

        # fresh queue so we only get updates for THIS turn
        self._update_queue = asyncio.Queue()

        payload = {
            "sessionId": self.session_id,
            "prompt": [{"type": "text", "text": text}],
        }
        await self._write({"jsonrpc": "2.0", "method": "session/prompt", "params": payload, "id": req_id})

        async def wait_done():
            try:
                return await req_fut
            except Exception as e:
                return {"error": str(e)}

        done_task = asyncio.create_task(wait_done())
        try:
            while True:
                queue_get = asyncio.create_task(self._update_queue.get())
                done, pending = await asyncio.wait(
                    [queue_get, done_task],
                    return_when=asyncio.FIRST_COMPLETED,
                    timeout=timeout,
                )
                if not done:
                    queue_get.cancel()
                    raise asyncio.TimeoutError(f"session/prompt timed out after {timeout}s")

                if queue_get in done:
                    update = queue_get.result()
                    chunk = _parse_session_update(update)
                    if chunk is not None:
                        yield chunk
                else:
                    queue_get.cancel()

                if done_task in done:
                    result = done_task.result()
                    if isinstance(result, dict) and "error" in result and len(result) == 1:
                        raise RuntimeError(str(result["error"]))
                    stop_reason = (
                        result.get("stopReason") if isinstance(result, dict) else None
                    )
                    # Drain any buffered updates before stopping.
                    while not self._update_queue.empty():
                        u = self._update_queue.get_nowait()
                        chunk = _parse_session_update(u)
                        if chunk is not None:
                            yield chunk
                    yield PromptChunk(kind="stop", stop_reason=stop_reason or "end_turn", raw=result or {})
                    return
        finally:
            self._pending.pop(req_id, None)

    # ---------- low-level I/O ----------

    def _alloc_id(self) -> int:
        self._next_id += 1
        return self._next_id

    async def _write(self, obj: dict) -> None:
        if not self.process or not self.process.stdin:
            raise RuntimeError("process not running")
        line = (json.dumps(obj) + "\n").encode("utf-8")
        self.process.stdin.write(line)
        await self.process.stdin.drain()

    async def _request(self, method: str, params: dict, timeout: float = 30.0) -> dict:
        req_id = self._alloc_id()
        fut: asyncio.Future = asyncio.get_event_loop().create_future()
        self._pending[req_id] = fut
        try:
            await self._write({"jsonrpc": "2.0", "method": method, "params": params, "id": req_id})
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending.pop(req_id, None)

    async def _read_stdout(self) -> None:
        assert self.process and self.process.stdout
        try:
            while True:
                line = await self.process.stdout.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    logger.warning("non-JSON line from kiro-cli: %r", line[:200])
                    continue
                await self._dispatch(msg)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.exception("reader task crashed: %s", e)
        finally:
            # Fail any outstanding requests
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_exception(RuntimeError("kiro-cli acp stdout closed"))

    async def _drain_stderr(self) -> None:
        assert self.process and self.process.stderr
        try:
            while True:
                line = await self.process.stderr.readline()
                if not line:
                    break
                logger.debug("kiro-cli stderr: %s", line.decode("utf-8", errors="replace").rstrip())
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    async def _dispatch(self, msg: dict) -> None:
        # Response to one of our requests
        if "id" in msg and ("result" in msg or "error" in msg):
            fut = self._pending.get(msg["id"])
            if fut and not fut.done():
                if "error" in msg:
                    fut.set_exception(RuntimeError(f"ACP error: {msg['error']}"))
                else:
                    fut.set_result(msg.get("result") or {})
            return

        # Notification
        method = msg.get("method", "")
        if method == "session/update":
            if self._update_queue is not None:
                await self._update_queue.put(msg.get("params") or {})
            return

        # kiro-cli-specific notifications - ignored
        if method.startswith("_kiro.dev/"):
            return

        # Request FROM agent. Tool permission requests are always refused so
        # kiro-cli's built-in tools never execute on the host.
        if "method" in msg and "id" in msg:
            if method == "session/request_permission":
                logger.warning("refusing kiro-cli tool permission request")
                await self._write({
                    "jsonrpc": "2.0",
                    "id": msg["id"],
                    "result": {"outcome": {"outcome": "cancelled"}},
                })
            else:
                await self._write({
                    "jsonrpc": "2.0",
                    "id": msg["id"],
                    "error": {"code": -32601, "message": f"method not supported: {method}"},
                })


def _parse_session_update(params: dict) -> Optional[PromptChunk]:
    """Translate a `session/update` notification payload into a PromptChunk.

    Payload shape:
        {sessionId, update: {sessionUpdate: "...", content?: {type, text}, ...}}
    """
    update = params.get("update") or {}
    kind = update.get("sessionUpdate", "")
    content = update.get("content") or {}
    if kind == "agent_message_chunk":
        if content.get("type") == "text":
            return PromptChunk(kind="text", text=content.get("text", ""), raw=update)
        return None
    if kind == "agent_thought_chunk":
        if content.get("type") == "text":
            return PromptChunk(kind="thought", text=content.get("text", ""), raw=update)
        return None
    # tool_call / tool_call_update / plan / etc. - surfaced as raw for callers
    return PromptChunk(kind=kind or "unknown", raw=update)
