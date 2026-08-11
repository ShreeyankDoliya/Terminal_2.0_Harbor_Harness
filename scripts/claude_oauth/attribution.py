"""Record which subscription accounts actually served a run.

The bridge picks an account per request; nothing downstream could previously
tell *which* one paid for a given job, so a pooled setup had to leave
``subscription_id`` blank rather than guess.

This records it. When ``ANUBIS_CC_ACCOUNT_LOG`` names a file, the bridge calls
``record_account_use()`` with the token prefix it just used, and the first
sighting of each distinct account is appended there. ``finalize`` then reads
the file: exactly one account means the whole job is attributable to it.

Three properties make this safe to call from the bridge's request path:

*Never raises.* Every entry point swallows everything. A failure to record
provenance must not fail the request that was about to be billed.

*At most one write per account, not per request.* Prefixes already seen are
dropped in memory, so a 10,000-request run does at most N disk writes for N
accounts. The hot path after the first sighting is a set lookup.

*Inert by default.* With ``ANUBIS_CC_ACCOUNT_LOG`` unset -- every existing
setup -- the call returns immediately and touches nothing.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Optional

_LOG = logging.getLogger(__name__)

ACCOUNT_LOG_ENV = "ANUBIS_CC_ACCOUNT_LOG"


_lock = threading.Lock()
_seen: set[str] = set()


def _log_path() -> Optional[Path]:
    raw = os.environ.get(ACCOUNT_LOG_ENV, "").strip()
    return Path(raw) if raw else None


def record_account_use(token_prefix: Optional[str]) -> None:
    """Note that ``token_prefix`` served a request. Never raises.

    ``token_prefix`` is the leading fragment of an access token -- enough to
    match a pool slot, far too little to authenticate with.
    """
    try:
        if not token_prefix:
            return
        path = _log_path()
        if path is None:
            return

        prefix = token_prefix[:20]
        with _lock:
            if prefix in _seen:
                return
            _seen.add(prefix)
            existing = _read(path)
            if prefix in existing:
                return
            existing.append(prefix)
            _write(path, existing)
    except Exception as e:  # noqa: BLE001 - provenance must never break a request
        _LOG.debug("could not record account use: %s", e)


def _read(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    used = data.get("accounts_used") if isinstance(data, dict) else None
    return [str(x) for x in used] if isinstance(used, list) else []


def _write(path: Path, prefixes: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"accounts_used": prefixes}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def read_accounts_used(path: str | Path) -> list[str]:
    """Token prefixes that served the run this log belongs to. ``[]`` if absent."""
    return _read(Path(path))


def reset_for_tests() -> None:
    """Clear the in-process dedupe set."""
    with _lock:
        _seen.clear()
