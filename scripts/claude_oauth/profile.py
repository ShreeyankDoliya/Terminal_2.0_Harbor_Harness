"""Resolve *which Claude account* a subscription OAuth token belongs to.

The bridge already knows how to obtain an access token for one account (or for
each slot of a pooled set -- see ``credentials.MultiAccountCredentialProvider``).
What it cannot do is say *whose* account that token is. This module answers
that, so a trajectory can be tagged with the subscription that produced it.

It calls Claude Code's own profile endpoint::

    GET https://api.anthropic.com/api/oauth/profile
    Authorization: Bearer <access_token>

    {"account":      {"uuid", "full_name", "display_name", "email",
                      "has_claude_max", "has_claude_pro", ...},
     "organization": {"uuid", "name", "subscription_status", "rate_limit_tier"},
     "application":  {"name", "slug"}}

Three properties are deliberate, and callers should not undo them:

*Best-effort.* This endpoint is undocumented -- it is what the ``claude`` CLI's
``/status`` uses internally, not a contractual API. Prefer
``try_fetch_account_info`` / ``AccountInfoResolver``, which return ``None``
rather than raising, so a 404 the day Anthropic reshapes it degrades to
"trajectory has no account tag" instead of killing a run. ``fetch_account_info``
raises and exists for the CLI and for callers that genuinely want the error.

*UUID-first.* ``full_name`` and ``email`` are personal data, and trajectory
metadata flows into ``Output/``, the registry sync, and published datasets.
``AccountInfo.to_metadata()`` therefore emits the opaque ``account_uuid`` only.
Name and email require opting in per call, or globally via
``ANUBIS_ACCOUNT_INFO_PII=1``.

*Read-only with respect to pool state.* A profile lookup never marks a slot
invalid or exhausted. Identity resolution failing must not remove an account
from rotation -- only the bridge's own upstream classification does that.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Iterable, Optional, Protocol
from urllib.parse import urlparse

import httpx

from .credentials import (
    CredentialProvider,
    CredentialsError,
    MultiAccountCredentialProvider,
    load_account_pool,
)

_LOG = logging.getLogger(__name__)

DEFAULT_PROFILE_URL = "https://api.anthropic.com/api/oauth/profile"

#: Hosts the bearer token may be sent to. The token is a live credential for a
#: paid subscription, so the endpoint override below cannot be used to point it
#: at an arbitrary server.
_ALLOWED_PROFILE_HOSTS = ("api.anthropic.com", "console.anthropic.com")


def _resolve_profile_url() -> str:
    """Endpoint URL, refusing any override that would leak the token.

    ``ANUBIS_CC_PROFILE_URL`` exists for staging hosts, but an env var is
    attacker-controllable in a harness that runs untrusted task code, and this
    request carries a subscription bearer token. An override that is not HTTPS
    on a known Anthropic host is ignored with a warning rather than honored.
    """
    override = os.environ.get("ANUBIS_CC_PROFILE_URL", "").strip()
    if not override:
        return DEFAULT_PROFILE_URL
    parsed = urlparse(override)
    if parsed.scheme == "https" and parsed.hostname in _ALLOWED_PROFILE_HOSTS:
        return override
    _LOG.warning(
        "Ignoring ANUBIS_CC_PROFILE_URL=%r: the profile request carries an OAuth "
        "token and may only be sent over HTTPS to %s. Using the default endpoint.",
        override,
        " or ".join(_ALLOWED_PROFILE_HOSTS),
    )
    return DEFAULT_PROFILE_URL


#: Resolved once at import, like the bridge's own upstream constant.
PROFILE_URL = _resolve_profile_url()

DEFAULT_TIMEOUT_SECONDS = 10.0

#: How long a failed lookup is remembered before another attempt is made. Stops
#: a dead endpoint from costing one HTTP round-trip per trajectory, while still
#: letting a transient outage heal without a process restart.
NEGATIVE_CACHE_SECONDS = 300.0

_PII_ENV_VAR = "ANUBIS_ACCOUNT_INFO_PII"


class ProfileError(RuntimeError):
    """Raised when the profile endpoint could not be read."""


class ProfileAuthError(ProfileError):
    """Raised on 401/403 -- the token is expired, revoked, or lacks the scope."""


class _TokenSource(Protocol):
    """Structural type for the bit of ``CredentialProvider`` used here."""

    def get_access_token(self) -> str: ...


@dataclass(frozen=True)
class AccountInfo:
    """Identity of the Claude subscription behind one access token."""

    account_uuid: str
    name: Optional[str] = None
    email: Optional[str] = None
    organization_uuid: Optional[str] = None
    organization_name: Optional[str] = None
    subscription_status: Optional[str] = None
    rate_limit_tier: Optional[str] = None
    has_claude_max: Optional[bool] = None
    has_claude_pro: Optional[bool] = None

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> "AccountInfo":
        if not isinstance(data, dict):
            raise ProfileError(
                f"profile response is not a JSON object: {type(data).__name__}"
            )
        account = data.get("account")
        if not isinstance(account, dict):
            raise ProfileError("profile response has no 'account' object")
        uuid = account.get("uuid")
        if not uuid or not isinstance(uuid, str):
            raise ProfileError("profile response has no 'account.uuid'")
        org = data.get("organization")
        org = org if isinstance(org, dict) else {}
        return cls(
            account_uuid=uuid,
            name=account.get("full_name") or account.get("display_name"),
            email=account.get("email"),
            organization_uuid=org.get("uuid"),
            organization_name=org.get("name"),
            subscription_status=org.get("subscription_status"),
            rate_limit_tier=org.get("rate_limit_tier"),
            has_claude_max=account.get("has_claude_max"),
            has_claude_pro=account.get("has_claude_pro"),
        )

    def to_metadata(self, *, include_pii: Optional[bool] = None) -> dict[str, Any]:
        """Serializable tag for a trajectory.

        Without ``include_pii`` the result carries the opaque ``account_uuid``
        and org/plan context but no name or email -- safe to persist into
        artifacts that may be uploaded or published. Pass ``include_pii=True``
        (or set ``ANUBIS_ACCOUNT_INFO_PII=1``) to add them.
        """
        meta: dict[str, Any] = {
            "account_uuid": self.account_uuid,
            "organization_uuid": self.organization_uuid,
            "subscription_status": self.subscription_status,
            "rate_limit_tier": self.rate_limit_tier,
        }
        want_pii = pii_enabled() if include_pii is None else include_pii
        if want_pii:
            meta["name"] = self.name
            meta["email"] = self.email
        return meta

    def redacted(self) -> dict[str, Any]:
        """Every field, with personal data masked. For logs and CLI output."""
        d = asdict(self)
        d["name"] = _mask(self.name)
        d["email"] = _mask_email(self.email)
        # On personal plans the org name is literally "<email>'s Organization",
        # so masking only the email field would still print the address.
        d["organization_name"] = _scrub_emails(self.organization_name)
        return d


def pii_enabled() -> bool:
    """Whether name/email may be included in metadata by default."""
    return os.environ.get(_PII_ENV_VAR, "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _mask(value: Optional[str]) -> Optional[str]:
    if not value:
        return value
    return value[0] + "*" * (len(value) - 1) if len(value) > 1 else "*"


def _mask_email(value: Optional[str]) -> Optional[str]:
    if not value or "@" not in value:
        return _mask(value)
    local, _, domain = value.partition("@")
    return f"{_mask(local)}@{domain}"


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _scrub_emails(value: Optional[str]) -> Optional[str]:
    """Mask any email address embedded in free text."""
    if not value:
        return value
    return _EMAIL_RE.sub(lambda m: _mask_email(m.group(0)) or "", value)


def fetch_account_info(
    token_or_source: str | _TokenSource,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_attempts: int = 2,
    backoff_base: float = 0.5,
    client: httpx.Client | None = None,
) -> AccountInfo:
    """Read the profile for one access token. Raises ``ProfileError`` on failure.

    Accepts a raw token or anything with ``get_access_token()`` (a
    ``CredentialProvider``), in which case token refresh is handled by the
    provider. Retries transient network errors and 5xx; 4xx is returned
    immediately since retrying an auth failure never helps.

    ``client`` is an injection point for tests; when omitted a short-lived
    ``httpx.Client`` is created per call.
    """
    if isinstance(token_or_source, str):
        token = token_or_source
    else:
        try:
            token = token_or_source.get_access_token()
        except CredentialsError as e:
            raise ProfileError(f"could not obtain an access token: {e}") from e
    if not token:
        raise ProfileError("empty access token")

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    owns_client = client is None
    http = client if client is not None else httpx.Client(timeout=timeout)
    try:
        last_error: Optional[Exception] = None
        response: httpx.Response | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                # follow_redirects is pinned off: httpx replays headers on a
                # redirect, so a 302 would hand the bearer token to whatever
                # host the response names.
                response = http.get(
                    PROFILE_URL, headers=headers, follow_redirects=False
                )
            except (httpx.HTTPError, OSError) as e:
                last_error = e
                if attempt >= max_attempts:
                    raise ProfileError(
                        f"profile request failed after {attempt} attempts: {e}"
                    ) from e
                time.sleep(backoff_base * (2 ** (attempt - 1)))
                continue

            if response.status_code == 200:
                break
            if response.status_code in (401, 403):
                raise ProfileAuthError(
                    f"profile request rejected (HTTP {response.status_code}); the "
                    "subscription token is expired, revoked, or lacks the "
                    "'user:profile' scope -- sign in again with `claude`"
                )
            if 400 <= response.status_code < 500:
                raise ProfileError(
                    f"profile request failed (non-retryable): HTTP "
                    f"{response.status_code} {response.text[:200]}"
                )
            last_error = ProfileError(
                f"profile request failed: HTTP {response.status_code} {response.text[:200]}"
            )
            if attempt >= max_attempts:
                raise last_error
            time.sleep(backoff_base * (2 ** (attempt - 1)))

        if response is None:  # pragma: no cover - loop always sets or raises
            raise ProfileError(f"profile request failed: {last_error}")

        try:
            payload = response.json()
        except ValueError as e:
            raise ProfileError(f"profile response is not JSON: {e}") from e
        return AccountInfo.from_payload(payload)
    finally:
        if owns_client:
            http.close()


def try_fetch_account_info(
    token_or_source: str | _TokenSource,
    **kwargs: Any,
) -> Optional[AccountInfo]:
    """``fetch_account_info`` that returns ``None`` instead of raising.

    The fail-soft entry point: account tagging is a nice-to-have, so no failure
    here -- network, auth, or a reshaped response -- may interrupt a run.
    """
    try:
        return fetch_account_info(token_or_source, **kwargs)
    except ProfileError as e:
        _LOG.debug("account profile lookup failed: %s", e)
    except Exception as e:  # noqa: BLE001 - never let identity lookup break a run
        _LOG.debug("account profile lookup raised unexpectedly: %s", e)
    return None


@dataclass
class _CacheEntry:
    info: Optional[AccountInfo]
    fetched_at: float


class AccountInfoResolver:
    """Caches account identity per credential slot, resolving lazily.

    Identity is a property of a *credential*, not of a run, so with a pooled
    set of subscriptions there is no single answer for the whole process --
    ``resolve`` is keyed by slot label and each slot is looked up at most once
    (successes cached for the process lifetime, failures for
    ``NEGATIVE_CACHE_SECONDS``).

    Resolution is lazy on purpose: eagerly walking every slot at startup would
    load and possibly refresh every pooled credential file at once, which is
    exactly the refresh storm the per-file flock in ``_FileCredentialProvider``
    exists to avoid. Ask for a slot when a trajectory actually uses it.
    """

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        negative_cache_seconds: float = NEGATIVE_CACHE_SECONDS,
        max_attempts: int = 2,
        backoff_base: float = 0.5,
        client: httpx.Client | None = None,
    ) -> None:
        self._timeout = timeout
        self._negative_cache_seconds = negative_cache_seconds
        self._max_attempts = max_attempts
        self._backoff_base = backoff_base
        self._client = client
        self._lock = threading.Lock()
        self._cache: dict[str, _CacheEntry] = {}

    def resolve(
        self, source: _TokenSource, label: str = "default"
    ) -> Optional[AccountInfo]:
        """Account behind one provider, cached by ``label``. Never raises."""
        now = time.time()
        with self._lock:
            entry = self._cache.get(label)
            if entry is not None and (
                entry.info is not None
                or now - entry.fetched_at < self._negative_cache_seconds
            ):
                return entry.info

        # Outside the lock: an HTTP round-trip must not block other labels. A
        # concurrent duplicate lookup for the same label is harmless.
        info = try_fetch_account_info(
            source,
            timeout=self._timeout,
            max_attempts=self._max_attempts,
            backoff_base=self._backoff_base,
            client=self._client,
        )

        with self._lock:
            self._cache[label] = _CacheEntry(info=info, fetched_at=time.time())
        return info

    def resolve_current(
        self, provider: CredentialProvider | MultiAccountCredentialProvider
    ) -> Optional[AccountInfo]:
        """Account behind the slot a pool would hand out right now.

        For a single provider this is just that account. For a pool it reflects
        current rotation state, so call it at the point of use -- the answer
        changes as slots become exhausted.

        A pool with nothing available returns ``None`` without consulting or
        writing the cache. Resolving it under a fallback label would collide
        with the slot ``load_account_pool`` names ``"default"``, poisoning that
        slot's entry with a negative result it would keep serving after the
        account recovered.
        """
        if _is_pool(provider):
            slot = _current_slot(provider)
            if slot is None:
                _LOG.debug(
                    "no account slot currently available; skipping profile lookup"
                )
                return None
            source, label = slot
            return self.resolve(source, label)
        return self.resolve(provider, "default")

    def resolve_pool(
        self, pool: MultiAccountCredentialProvider, *, skip_unavailable: bool = True
    ) -> dict[str, Optional[AccountInfo]]:
        """Resolve every slot in a pool. Never raises.

        ``skip_unavailable`` leaves out slots already marked invalid or
        exhausted, so a rate-limited account is not woken up just to name it.
        """
        out: dict[str, Optional[AccountInfo]] = {}
        for slot in _iter_slots(pool):
            if skip_unavailable and not slot.is_available():
                continue
            out[slot.label] = self.resolve(slot.provider, slot.label)
        return out

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()


def _is_pool(provider: Any) -> bool:
    """Whether ``provider`` rotates over slots, rather than being one account."""
    return isinstance(getattr(provider, "_slots", None), list)


def _iter_slots(pool: MultiAccountCredentialProvider) -> Iterable[Any]:
    """Slots of a pool, tolerating a future refactor of its internals."""
    slots = getattr(pool, "_slots", None)
    return list(slots) if isinstance(slots, list) else []


def _current_slot(provider: Any) -> Optional[tuple[_TokenSource, str]]:
    """``(provider, label)`` for the slot a pool would select now, else ``None``."""
    slots = getattr(provider, "_slots", None)
    if not isinstance(slots, list) or not slots:
        return None
    for slot in slots:
        if slot.is_available():
            return slot.provider, slot.label
    return None


def resolve_provider_from_env() -> CredentialProvider | MultiAccountCredentialProvider:
    """Same provider selection the bridge uses, without importing the bridge.

    Mirrors ``bridge._resolve_provider`` deliberately: importing it here would
    pull FastAPI into callers that only want an account name.
    """
    pool_spec = os.environ.get("ANUBIS_CC_ACCOUNT_POOL", "").strip()
    if pool_spec:
        pool = load_account_pool(pool_spec)
        if pool is not None:
            return pool
    return CredentialProvider()


def get_account_info(**kwargs: Any) -> Optional[AccountInfo]:
    """One-shot lookup for the credentials this machine is configured with.

    Convenience for scripts; long-lived processes should keep an
    ``AccountInfoResolver`` so repeated lookups are cached.
    """
    resolver = AccountInfoResolver(**kwargs)
    return resolver.resolve_current(resolve_provider_from_env())


def main(argv: list[str] | None = None) -> int:
    """``python -m claude_oauth.profile [--all] [--pii] [--json]``."""
    p = argparse.ArgumentParser(prog="python -m claude_oauth.profile")
    p.add_argument(
        "--all",
        action="store_true",
        help="Resolve every slot in ANUBIS_CC_ACCOUNT_POOL, not just the active one.",
    )
    p.add_argument(
        "--pii",
        action="store_true",
        help="Show name and email unmasked (they are masked by default).",
    )
    p.add_argument("--json", action="store_true", help="Emit JSON.")
    p.add_argument("--log-level", default="warning")
    args = p.parse_args(argv)

    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    resolver = AccountInfoResolver()
    provider = resolve_provider_from_env()

    def render(info: Optional[AccountInfo]) -> Any:
        if info is None:
            return None
        return asdict(info) if args.pii else info.redacted()

    if args.all and isinstance(provider, MultiAccountCredentialProvider):
        results = {
            label: render(info)
            for label, info in resolver.resolve_pool(provider).items()
        }
        resolved = any(v is not None for v in results.values())
        payload: Any = results
    else:
        info = resolver.resolve_current(provider)
        resolved = info is not None
        payload = render(info)

    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif payload is None:
        print("account: unresolved (see --log-level debug)")
    elif isinstance(payload, dict) and args.all:
        for label, info_dict in payload.items():
            print(f"{label}: {info_dict}")
    else:
        for k, v in payload.items():
            print(f"{k:22} {v}")

    if not args.pii and resolved and not args.json:
        print("\n(name/email masked; pass --pii to show)")
    return 0 if resolved else 1


if __name__ == "__main__":
    raise SystemExit(main())
