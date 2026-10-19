"""FastAPI bridge: OpenAI chat.completions -> kiro-cli acp subprocess."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
import time
import uuid
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .acp_session import ACPSession
from .credentials import CredentialProvider, CredentialsError
from .errors import classify_kiro_error
from .translate import (
    acp_chunks_to_openai_stream,
    build_chat_completion,
    chat_messages_to_acp_text,
    collect_acp_chunks,
    completion_to_sse,
    needs_tool_repair,
    new_request_id,
    parse_tool_calls,
    tool_repair_prompt,
)

logger = logging.getLogger(__name__)

_MAX_TOOL_REPAIRS = 2
_MAX_ATTEMPTS = 2
_RETRY_DELAY_SECS = 3
_NON_RETRYABLE_STATUSES = {400, 401, 403, 404}
_KEEPALIVE_SECS = 10
_SSE_KEEPALIVE = ": keepalive\n\n"
_JSON_KEEPALIVE = " "


_MODEL_MAP = {
    "opus-5": "claude-opus-5",
    "opus5": "claude-opus-5",
    "claude-opus-5": "claude-opus-5",
    "glm-5": "glm-5",
    "glm5": "glm-5",
    "gpt-5.6-sol": "gpt-5.6-sol",
}


def _normalize_model(model: str) -> str:
    """Strip LiteLLM provider prefix (`openai/...`) and map aliases."""
    m = (model or "").strip()
    if "/" in m:
        m = m.split("/", 1)[1]
    return _MODEL_MAP.get(m, m)


_NO_TOOLS_AGENT = "anubis-bridge"


def _scratch_workspace() -> str:
    """Empty temp dir holding a kiro-cli agent config with no built-in tools."""
    workdir = tempfile.mkdtemp(prefix="kiro-acp-")
    agents_dir = os.path.join(workdir, ".kiro", "agents")
    os.makedirs(agents_dir)
    with open(os.path.join(agents_dir, f"{_NO_TOOLS_AGENT}.json"), "w") as f:
        json.dump({
            "name": _NO_TOOLS_AGENT,
            "description": "Text-only model endpoint for the anubis Kiro bridge",
            "tools": [],
            "allowedTools": [],
            "includeMcpJson": False,
            "mcpServers": {},
            "prompt": (
                "You have no built-in tools. When the request lists functions, "
                "call them only with the <tool_call> protocol it describes."
            ),
        }, f)
    return workdir


def build_app() -> FastAPI:
    app = FastAPI(title="Kiro OAuth Bridge", version="1.0.0")

    # Fail fast if kiro-cli isn't logged in; cache the provider.
    app.state.credential_provider = CredentialProvider()

    @app.get("/healthz")
    async def healthz():
        try:
            app.state.credential_provider.get_access_token()
            return {"status": "healthy"}
        except CredentialsError as e:
            return JSONResponse(
                status_code=503,
                content={"status": "unhealthy", "reason": str(e)},
            )

    @app.post("/v1/chat/completions")
    @app.post("/chat/completions")
    async def chat_completions(
        request: Request,
        authorization: Optional[str] = Header(None),
    ):
        _check_bearer(authorization)

        try:
            body = await request.json()
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid JSON: {e}")

        messages = body.get("messages") or []
        if not messages:
            raise HTTPException(status_code=400, detail="`messages` is required")

        raw_model = body.get("model", "opus-5")
        model = _normalize_model(raw_model)
        stream = bool(body.get("stream", False))

        tools = body.get("tools") or None
        tool_choice = body.get("tool_choice")
        with_tools = bool(tools) and tool_choice != "none"

        request_id = new_request_id()
        prompt_text = chat_messages_to_acp_text(
            messages,
            tools=tools,
            tool_choice=tool_choice,
            response_format=body.get("response_format"),
        )

        # kiro-cli runs with a no-tools agent, without --trust-all-tools, in an
        # empty scratch dir: its own tools must never act on the host
        # (see TOOL_CALLING_ISSUE.md). Client tools are emulated in the prompt.
        def new_session() -> tuple[ACPSession, str]:
            workdir = _scratch_workspace()
            return ACPSession(
                model=model,
                kiro_cli_path=app.state.credential_provider.kiro_cli_path,
                cwd=workdir,
                trust_all_tools=False,
                agent=_NO_TOOLS_AGENT,
            ), workdir

        async def close(session: ACPSession, workdir: str) -> None:
            await session.close()
            shutil.rmtree(workdir, ignore_errors=True)

        if stream and not with_tools:
            session, workdir = new_session()
            try:
                await session.start()
            except Exception as e:
                await close(session, workdir)
                logger.error("session start failed: %s", e)
                raise _http_error(e)

            async def stream_and_cleanup():
                try:
                    chunks = session.prompt(prompt_text)
                    async for sse_line in acp_chunks_to_openai_stream(
                        chunks, model, request_id, with_tools=False
                    ):
                        yield sse_line
                finally:
                    await close(session, workdir)

            return StreamingResponse(
                stream_and_cleanup(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Request-Id": request_id},
            )

        async def run_once() -> tuple[str, Optional[str]]:
            session, workdir = new_session()
            try:
                await session.start()
                content, stop_reason = await collect_acp_chunks(session.prompt(prompt_text))
                if with_tools:
                    for attempt in range(_MAX_TOOL_REPAIRS):
                        if parse_tool_calls(content, tools)[1] or not needs_tool_repair(content, tools):
                            break
                        logger.warning(
                            "reply had no parseable tool call; re-prompting (%d/%d)",
                            attempt + 1, _MAX_TOOL_REPAIRS,
                        )
                        content, stop_reason = await collect_acp_chunks(
                            session.prompt(tool_repair_prompt(tools))
                        )
                return content, stop_reason
            finally:
                await close(session, workdir)

        async def compute() -> tuple[str, Optional[str]]:
            for attempt in range(1, _MAX_ATTEMPTS + 1):
                try:
                    return await run_once()
                except Exception as e:
                    status = classify_kiro_error(str(e)).status_code or 500
                    if attempt == _MAX_ATTEMPTS or status in _NON_RETRYABLE_STATUSES:
                        raise
                    logger.warning("turn failed (%s); retrying with a fresh session (%d/%d)",
                                   e, attempt, _MAX_ATTEMPTS)
                    await asyncio.sleep(_RETRY_DELAY_SECS)
            raise RuntimeError("unreachable")

        def render(result: tuple[str, Optional[str]]) -> list[str]:
            content, stop_reason = result
            _record_usage(model, prompt_text, content)
            if stream:
                return completion_to_sse(content, stop_reason, model, request_id, tools)
            return [json.dumps(build_chat_completion(
                content=content,
                model=model,
                request_id=request_id,
                stop_reason=stop_reason,
                prompt_text=prompt_text,
                with_tools=with_tools,
                tools=tools,
            ))]

        # Responses start immediately and carry keepalive bytes while the
        # model works: connections to the bridge that receive no bytes for
        # a while are dropped (egress proxy / client read timeouts). A failure
        # that survives the retry aborts the connection, which OpenAI clients
        # treat as a retryable connection error - never a 200 whose text-only
        # content would end the agent's run.
        async def body_with_keepalive():
            task = asyncio.create_task(compute())
            try:
                while not task.done():
                    done, _ = await asyncio.wait({task}, timeout=_KEEPALIVE_SECS)
                    if not done:
                        yield _SSE_KEEPALIVE if stream else _JSON_KEEPALIVE
                try:
                    result = task.result()
                except Exception as e:
                    logger.error("prompt failed, aborting response: %s", e)
                    raise
                for chunk in render(result):
                    yield chunk
            finally:
                if not task.done():
                    task.cancel()

        return StreamingResponse(
            body_with_keepalive(),
            media_type="text/event-stream" if stream else "application/json",
            headers={"Cache-Control": "no-cache", "X-Request-Id": request_id},
        )

    return app


def _record_usage(model: str, prompt_text: str, content: str) -> None:
    """Append estimated usage to $ANUBIS_KIRO_USAGE_LEDGER (finalize attributes judge spend from it)."""
    ledger = os.getenv("ANUBIS_KIRO_USAGE_LEDGER")
    if not ledger:
        return
    row = {
        "ts": time.time(),
        "model": model,
        "prompt_tokens": len(prompt_text) // 4,
        "completion_tokens": len(content) // 4,
    }
    try:
        with open(ledger, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError as e:
        logger.warning("could not write usage ledger %s: %s", ledger, e)


def _check_bearer(authorization: Optional[str]) -> None:
    secret = os.getenv("ANUBIS_KIRO_BRIDGE_SECRET")
    if not secret:
        return
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid Authorization header")
    token = authorization[len("Bearer ") :].strip()
    if token != secret:
        raise HTTPException(status_code=401, detail="Invalid bearer token")


def _http_error(exc: Exception) -> HTTPException:
    """Map a Kiro/ACP failure to the HTTP status its classification assigns.

    Unclassified failures (timeouts, crashes) stay 5xx so OpenAI clients retry.
    """
    classified = classify_kiro_error(str(exc) or type(exc).__name__)
    return HTTPException(status_code=classified.status_code or 500, detail=classified.message or str(exc))
