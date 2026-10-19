"""CLI entry: ``python -m kiro_oauth [--port 8766] [--check]``.

Starts the Kiro OpenAI-compat bridge (``bridge.build_app``) on the given
host/port, after validating that ``kiro-cli whoami`` succeeds. ``--check``
runs only the credential validation and exits.
"""

from __future__ import annotations

import argparse
import logging
import sys

import uvicorn

from .bridge import build_app
from .credentials import CredentialProvider, CredentialsError


def _resolve_provider() -> CredentialProvider:
    """Return a single-account Kiro credential provider.

    Shaped the same as ``claude_oauth._resolve_provider`` so the launcher can
    probe it. Multi-account failover is not supported for Kiro (the OAuth
    token lives inside ``kiro-cli`` and there's no pool semantics).
    """
    return CredentialProvider()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m kiro_oauth")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--log-level", default="info")
    p.add_argument(
        "--check",
        action="store_true",
        help="Verify kiro-cli is logged in, then exit.",
    )
    args = p.parse_args(argv)

    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    provider = _resolve_provider()
    try:
        _ = provider.get_access_token()
    except CredentialsError as e:
        print(f"[kiro-bridge] credentials error: {e}", file=sys.stderr)
        return 2

    identity = provider.identity
    tag = identity.email or identity.profile or "(unknown)"
    print(f"[kiro-bridge] credentials OK (kiro-cli session: {tag})")
    if args.check:
        return 0

    print(f"[kiro-bridge] listening on http://{args.host}:{args.port}")
    print("[kiro-bridge] point clients at:")
    print(f"           export OPENAI_API_BASE=http://{args.host}:{args.port}")
    print("           export OPENAI_API_KEY=$ANUBIS_KIRO_BRIDGE_SECRET")
    uvicorn.run(
        build_app(),
        host=args.host,
        port=args.port,
        log_level=args.log_level,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
