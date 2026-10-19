"""FastAPI bridge: OpenAI chat.completions -> kiro-cli acp subprocess."""

from __future__ import annotations

import logging
import os
import uuid
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .acp_session import ACPSession
from .credentials import CredentialProvider, CredentialsError
from .errors import ErrorKind, classify_kiro_error
from .translate import (
    acp_chunks_to_openai_stream,
    build_chat_completion,
    chat_messages_to_acp_text,
    collect_acp_chunks,
    new_request_id,
)

logger = logging.getLogger(__name__)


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

        request_id = new_request_id()
        prompt_text = chat_messages_to_acp_text(messages)

        session = ACPSession(model=model, cwd=os.getcwd())
        try:
            await session.start()
        except Exception as e:
            await session.close()
            kind = classify_kiro_error(str(e))
            logger.error("session start failed: kind=%s err=%s", kind, e)
            raise _http_from_kind(kind, str(e))

        if stream:
            async def stream_and_cleanup():
                try:
                    chunks = session.prompt(prompt_text)
                    async for sse_line in acp_chunks_to_openai_stream(chunks, model, request_id):
                        yield sse_line
                finally:
                    await session.close()

            return StreamingResponse(
                stream_and_cleanup(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Request-Id": request_id},
            )

        try:
            content, stop_reason = await collect_acp_chunks(session.prompt(prompt_text))
            return build_chat_completion(
                content=content,
                model=model,
                request_id=request_id,
                stop_reason=stop_reason,
                prompt_text=prompt_text,
            )
        except Exception as e:
            kind = classify_kiro_error(str(e))
            logger.error("prompt failed: kind=%s err=%s", kind, e)
            raise _http_from_kind(kind, str(e))
        finally:
            await session.close()

    return app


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


def _http_from_kind(kind: ErrorKind, detail: str) -> HTTPException:
    if kind in (ErrorKind.TRANSIENT_THROTTLE, ErrorKind.SUBSCRIPTION_CAP, ErrorKind.OVERLOADED):
        return HTTPException(status_code=429, detail=detail)
    if kind in (ErrorKind.OAUTH_TOKEN_INVALID, ErrorKind.ACCOUNT_RESTRICTED):
        return HTTPException(status_code=401, detail=detail)
    if kind == ErrorKind.MODEL_NOT_FOUND:
        return HTTPException(status_code=404, detail=detail)
    if kind == ErrorKind.INVALID_REQUEST:
        return HTTPException(status_code=400, detail=detail)
    if kind in (ErrorKind.SUBPROCESS_CRASHED, ErrorKind.SUBPROCESS_NOT_FOUND):
        return HTTPException(status_code=502, detail=detail)
    if kind == ErrorKind.NETWORK_ERROR:
        return HTTPException(status_code=503, detail=detail)
    return HTTPException(status_code=500, detail=detail)
