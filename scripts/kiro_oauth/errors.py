"""Classify Kiro ACP / kiro-cli errors so the bridge can react sensibly.

Kiro's "upstream" is a locally-spawned ``kiro-cli acp`` subprocess speaking
JSON-RPC over stdio to AWS Bedrock. There is no HTTP status code to key off,
so errors arrive as one of:

  - A JSON-RPC error object from ``session/prompt`` or ``session/new``.
  - A ``session/update`` event with ``sessionUpdate = "agent_message_chunk"``
    carrying an error payload.
  - A subprocess exit (crash, auth required, OOM) with a stderr blob.
  - A subprocess startup failure (``kiro-cli`` not on PATH, not logged in).

This module converts each shape into an ``ErrorKind`` plus a recommended
retry hint, mirroring the ``ClassifiedError`` contract of
``claude_oauth/errors.py``.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

_LOG = logging.getLogger(__name__)


class ErrorKind(str, Enum):
    """Coarse classification of a Kiro / ACP error."""

    TRANSIENT_THROTTLE = "transient_throttle"
    SUBSCRIPTION_CAP = "subscription_cap"
    OAUTH_TOKEN_INVALID = "oauth_token_invalid"
    ACCOUNT_RESTRICTED = "account_restricted"
    OVERLOADED = "overloaded"
    INVALID_REQUEST = "invalid_request"
    MODEL_NOT_FOUND = "model_not_found"
    SUBPROCESS_CRASHED = "subprocess_crashed"
    SUBPROCESS_NOT_FOUND = "subprocess_not_found"
    PROTOCOL_ERROR = "protocol_error"
    NETWORK_ERROR = "network_error"
    UNKNOWN = "unknown"

    @property
    def is_retryable(self) -> bool:
        return self in {
            ErrorKind.TRANSIENT_THROTTLE,
            ErrorKind.OVERLOADED,
            ErrorKind.NETWORK_ERROR,
            ErrorKind.SUBPROCESS_CRASHED,
        }

    @property
    def is_account_problem(self) -> bool:
        return self in {
            ErrorKind.SUBSCRIPTION_CAP,
            ErrorKind.OAUTH_TOKEN_INVALID,
            ErrorKind.ACCOUNT_RESTRICTED,
        }


@dataclass
class ClassifiedError:
    kind: ErrorKind
    status_code: int
    retry_after_seconds: Optional[int]
    message: str
    raw_error_type: Optional[str] = None
    request_id: Optional[str] = None


# Patterns we look for in stderr / error-message bodies. Kiro's error strings
# are not stable, so matching is loose and defensive -- a miss here just maps
# to UNKNOWN, which the bridge still surfaces to the client as a 500.
_PAT_NOT_LOGGED_IN = ("not logged in", "please run `kiro-cli login`", "login required", "unauthorized")
_PAT_CAP = ("quota", "exhausted", "too many requests", "cap reached", "rate limit")
_PAT_INVALID_MODEL = ("model not found", "unknown model", "unsupported model", "invalid model")
_PAT_INVALID_REQUEST = ("invalid request", "bad request", "validation failed", "schema")
_PAT_OVERLOADED = ("overloaded", "service unavailable", "temporarily unavailable")
_PAT_RESTRICTED = ("forbidden", "access denied", "account suspended", "disabled")


def _contains_any(text: str, needles: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(n in low for n in needles)


def classify_kiro_error(
    message: str,
    *,
    jsonrpc_code: Optional[int] = None,
    stderr: Optional[str] = None,
    exit_code: Optional[int] = None,
) -> ClassifiedError:
    """Classify an error coming from kiro-cli or the ACP channel.

    ``message`` is the primary human-readable string. ``jsonrpc_code`` is the
    numeric code from a JSON-RPC error object (if any). ``stderr`` is the
    aggregated stderr buffer from the subprocess. ``exit_code`` is the
    subprocess exit status when the error was triggered by a crash.
    """
    combined = " ".join(filter(None, [message, stderr or ""]))

    if exit_code is not None and exit_code != 0 and not combined.strip():
        return ClassifiedError(
            kind=ErrorKind.SUBPROCESS_CRASHED,
            status_code=502,
            retry_after_seconds=1,
            message=f"kiro-cli acp exited with code {exit_code}",
            raw_error_type="subprocess_exit",
        )

    if _contains_any(combined, _PAT_NOT_LOGGED_IN):
        return ClassifiedError(
            kind=ErrorKind.OAUTH_TOKEN_INVALID,
            status_code=401,
            retry_after_seconds=None,
            message="kiro-cli is not logged in; run `kiro-cli login` on this host.",
            raw_error_type="not_logged_in",
        )
    if _contains_any(combined, _PAT_RESTRICTED):
        return ClassifiedError(
            kind=ErrorKind.ACCOUNT_RESTRICTED,
            status_code=403,
            retry_after_seconds=None,
            message=message or "Kiro account is restricted.",
            raw_error_type="account_restricted",
        )
    if _contains_any(combined, _PAT_CAP):
        return ClassifiedError(
            kind=ErrorKind.SUBSCRIPTION_CAP,
            status_code=429,
            retry_after_seconds=300,
            message=message or "Kiro subscription cap reached.",
            raw_error_type="cap",
        )
    if _contains_any(combined, _PAT_INVALID_MODEL):
        return ClassifiedError(
            kind=ErrorKind.MODEL_NOT_FOUND,
            status_code=404,
            retry_after_seconds=None,
            message=message or "Model not available on Kiro.",
            raw_error_type="model_not_found",
        )
    if _contains_any(combined, _PAT_INVALID_REQUEST):
        return ClassifiedError(
            kind=ErrorKind.INVALID_REQUEST,
            status_code=400,
            retry_after_seconds=None,
            message=message or "Invalid request.",
            raw_error_type="invalid_request",
        )
    if _contains_any(combined, _PAT_OVERLOADED):
        return ClassifiedError(
            kind=ErrorKind.OVERLOADED,
            status_code=529,
            retry_after_seconds=5,
            message=message or "Kiro upstream is overloaded.",
            raw_error_type="overloaded",
        )

    # JSON-RPC code 2600..2700 is reserved for ACP protocol errors in some
    # implementations; everything else we hand off as UNKNOWN with a 500.
    if jsonrpc_code is not None and -32099 <= jsonrpc_code <= -32000:
        return ClassifiedError(
            kind=ErrorKind.PROTOCOL_ERROR,
            status_code=500,
            retry_after_seconds=None,
            message=message or f"ACP protocol error (code {jsonrpc_code}).",
            raw_error_type="protocol_error",
        )

    return ClassifiedError(
        kind=ErrorKind.UNKNOWN,
        status_code=500,
        retry_after_seconds=None,
        message=message or "Unknown Kiro error",
        raw_error_type="unknown",
    )


def classify_jsonrpc_error(err: dict[str, Any]) -> ClassifiedError:
    """Classify a JSON-RPC error object: ``{"code": int, "message": str, "data": ...}``."""
    code = err.get("code")
    msg = err.get("message", "")
    data = err.get("data")
    stderr = ""
    if isinstance(data, dict):
        stderr = str(data.get("stderr", "")) or str(data.get("details", ""))
    elif isinstance(data, str):
        stderr = data
    return classify_kiro_error(
        msg,
        jsonrpc_code=int(code) if isinstance(code, int) else None,
        stderr=stderr or None,
    )
