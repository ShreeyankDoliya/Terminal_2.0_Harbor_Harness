"""Kiro subscription bridge for anubis.

Routes OpenAI-shaped API traffic through the user's Kiro subscription
(managed by the local ``kiro-cli`` binary) instead of a metered API key, by:

  1. Validating ``kiro-cli whoami`` on startup.
  2. Exposing an OpenAI-compatible HTTP server (``/v1/chat/completions``)
     that spawns ``kiro-cli acp`` as a subprocess, speaks the Agent Client
     Protocol over JSON-RPC/stdio, and translates streaming events back
     into OpenAI SSE chunks.

See ``scripts/run-with-kiro-subscription.sh`` for the end-to-end wiring
into ``harbor run --agent openhands-sdk`` pilots.
"""

from .credentials import (
    CredentialProvider,
    CredentialsError,
    KiroIdentity,
    KIRO_SENTINEL_TOKEN,
    check_whoami,
    load_credentials,
)
from .errors import (
    ClassifiedError,
    ErrorKind,
    classify_jsonrpc_error,
    classify_kiro_error,
)

__all__ = [
    "ClassifiedError",
    "CredentialProvider",
    "CredentialsError",
    "ErrorKind",
    "KIRO_SENTINEL_TOKEN",
    "KiroIdentity",
    "check_whoami",
    "classify_jsonrpc_error",
    "classify_kiro_error",
    "load_credentials",
]
