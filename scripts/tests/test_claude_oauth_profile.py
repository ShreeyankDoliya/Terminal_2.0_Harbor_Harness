"""Tests for scripts/claude_oauth/profile.py — account identity resolution."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claude_oauth.credentials import (
    CredentialProvider,
    CredentialsError,
    MultiAccountCredentialProvider,
    OAuthCredentials,
    _AccountSlot,
    _FileCredentialProvider,
)
from claude_oauth.profile import (
    AccountInfo,
    AccountInfoResolver,
    ProfileAuthError,
    ProfileError,
    fetch_account_info,
    try_fetch_account_info,
)

PROFILE_PAYLOAD = {
    "account": {
        "uuid": "c5802e58-1111-2222-3333-444455556666",
        "full_name": "Ada Lovelace",
        "display_name": "Ada",
        "email": "ada@example.com",
        "has_claude_max": True,
        "has_claude_pro": False,
    },
    "organization": {
        "uuid": "org-9999",
        "name": "Analytical Engines",
        "subscription_status": "active",
        "rate_limit_tier": "default_claude_max_20x",
    },
    "application": {"name": "Claude Code", "slug": "claude-code"},
}


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _ok(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=PROFILE_PAYLOAD)


class _StubSource:
    """Minimal ``get_access_token()`` provider."""

    def __init__(
        self, token: str = "sk-ant-oat01-TEST", error: Exception | None = None
    ):
        self._token = token
        self._error = error
        self.calls = 0

    def get_access_token(self) -> str:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return self._token


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def test_from_payload_extracts_all_fields():
    info = AccountInfo.from_payload(PROFILE_PAYLOAD)
    assert info.account_uuid == "c5802e58-1111-2222-3333-444455556666"
    assert info.name == "Ada Lovelace"
    assert info.email == "ada@example.com"
    assert info.organization_uuid == "org-9999"
    assert info.organization_name == "Analytical Engines"
    assert info.subscription_status == "active"
    assert info.rate_limit_tier == "default_claude_max_20x"
    assert info.has_claude_max is True
    assert info.has_claude_pro is False


def test_from_payload_falls_back_to_display_name():
    payload = {"account": {"uuid": "u1", "display_name": "Ada"}}
    assert AccountInfo.from_payload(payload).name == "Ada"


def test_from_payload_tolerates_missing_organization():
    info = AccountInfo.from_payload({"account": {"uuid": "u1", "email": "a@b.c"}})
    assert info.account_uuid == "u1"
    assert info.organization_uuid is None
    assert info.rate_limit_tier is None


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"account": None},
        {"account": {}},
        {"account": {"uuid": ""}},
        {"account": {"email": "a@b.c"}},
        [],
    ],
)
def test_from_payload_rejects_unusable_shapes(payload):
    with pytest.raises(ProfileError):
        AccountInfo.from_payload(payload)


# ---------------------------------------------------------------------------
# PII handling
# ---------------------------------------------------------------------------


def test_to_metadata_omits_pii_by_default(monkeypatch):
    monkeypatch.delenv("ANUBIS_ACCOUNT_INFO_PII", raising=False)
    meta = AccountInfo.from_payload(PROFILE_PAYLOAD).to_metadata()
    assert meta["account_uuid"] == "c5802e58-1111-2222-3333-444455556666"
    assert "email" not in meta
    assert "name" not in meta


def test_to_metadata_includes_pii_when_asked(monkeypatch):
    monkeypatch.delenv("ANUBIS_ACCOUNT_INFO_PII", raising=False)
    meta = AccountInfo.from_payload(PROFILE_PAYLOAD).to_metadata(include_pii=True)
    assert meta["email"] == "ada@example.com"
    assert meta["name"] == "Ada Lovelace"


def test_to_metadata_honors_env_opt_in(monkeypatch):
    monkeypatch.setenv("ANUBIS_ACCOUNT_INFO_PII", "1")
    assert "email" in AccountInfo.from_payload(PROFILE_PAYLOAD).to_metadata()


def test_explicit_false_beats_env_opt_in(monkeypatch):
    monkeypatch.setenv("ANUBIS_ACCOUNT_INFO_PII", "1")
    meta = AccountInfo.from_payload(PROFILE_PAYLOAD).to_metadata(include_pii=False)
    assert "email" not in meta


def test_redacted_masks_name_and_email():
    red = AccountInfo.from_payload(PROFILE_PAYLOAD).redacted()
    assert red["email"] == "a**@example.com"
    assert red["name"] == "A***********"
    assert red["account_uuid"] == "c5802e58-1111-2222-3333-444455556666"


def test_redacted_scrubs_email_embedded_in_org_name():
    """Personal plans name the org "<email>'s Organization"."""
    payload = {
        "account": {"uuid": "u1", "email": "ada@example.com"},
        "organization": {"name": "ada@example.com's Organization"},
    }
    red = AccountInfo.from_payload(payload).redacted()
    assert "ada@example.com" not in red["organization_name"]
    assert red["organization_name"] == "a**@example.com's Organization"


def test_redacted_leaves_ordinary_org_name_intact():
    payload = {
        "account": {"uuid": "u1"},
        "organization": {"name": "Analytical Engines"},
    }
    assert AccountInfo.from_payload(payload).redacted()["organization_name"] == (
        "Analytical Engines"
    )


# ---------------------------------------------------------------------------
# fetch_account_info
# ---------------------------------------------------------------------------


def test_fetch_with_raw_token_sends_bearer():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        return httpx.Response(200, json=PROFILE_PAYLOAD)

    with _client(handler) as c:
        info = fetch_account_info("sk-ant-oat01-XYZ", client=c)
    assert seen["auth"] == "Bearer sk-ant-oat01-XYZ"
    assert info.email == "ada@example.com"


def test_fetch_pulls_token_from_provider():
    src = _StubSource()
    with _client(_ok) as c:
        fetch_account_info(src, client=c)
    assert src.calls == 1


def test_fetch_wraps_credentials_error():
    src = _StubSource(error=CredentialsError("no creds"))
    with _client(_ok) as c:
        with pytest.raises(ProfileError, match="could not obtain an access token"):
            fetch_account_info(src, client=c)


def test_fetch_rejects_empty_token():
    with pytest.raises(ProfileError, match="empty access token"):
        fetch_account_info("")


@pytest.mark.parametrize("status", [401, 403])
def test_fetch_raises_auth_error_without_retry(status):
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(status, text="nope")

    with _client(handler) as c:
        with pytest.raises(ProfileAuthError):
            fetch_account_info("t", client=c, max_attempts=3)
    assert calls["n"] == 1


def test_fetch_does_not_retry_4xx():
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(404, text="gone")

    with _client(handler) as c:
        with pytest.raises(ProfileError):
            fetch_account_info("t", client=c, max_attempts=3)
    assert calls["n"] == 1


def test_fetch_retries_5xx_then_succeeds():
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, text="try later")
        return httpx.Response(200, json=PROFILE_PAYLOAD)

    with _client(handler) as c:
        info = fetch_account_info("t", client=c, max_attempts=2, backoff_base=0)
    assert calls["n"] == 2
    assert info.account_uuid.startswith("c5802e58")


def test_fetch_retries_network_error_then_gives_up():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("boom", request=request)

    with _client(handler) as c:
        with pytest.raises(ProfileError, match="after 2 attempts"):
            fetch_account_info("t", client=c, max_attempts=2, backoff_base=0)
    assert calls["n"] == 2


def test_fetch_rejects_non_json_body():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>nope</html>")

    with _client(handler) as c:
        with pytest.raises(ProfileError, match="not JSON"):
            fetch_account_info("t", client=c)


# ---------------------------------------------------------------------------
# The access token must never escape the Authorization header
# ---------------------------------------------------------------------------

SECRET = "sk-" + "ant-oat01-SUPERSECRET-DO-NOT-LEAK"


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(401, text="expired"),
        lambda r: httpx.Response(404, text="gone"),
        lambda r: httpx.Response(500, text="boom"),
        lambda r: httpx.Response(200, text="not json"),
        lambda r: httpx.Response(200, json={"bad": "shape"}),
    ],
)
def test_token_never_appears_in_error_messages(handler):
    with _client(handler) as c:
        with pytest.raises(ProfileError) as excinfo:
            fetch_account_info(SECRET, client=c, max_attempts=1, backoff_base=0)
    assert SECRET not in str(excinfo.value)
    assert "SUPERSECRET" not in repr(excinfo.value)


def test_token_never_appears_in_logs(caplog):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="expired")

    with caplog.at_level("DEBUG"):
        with _client(handler) as c:
            assert try_fetch_account_info(SECRET, client=c, max_attempts=1) is None
    assert "SUPERSECRET" not in caplog.text


def test_token_never_appears_in_account_info_or_metadata():
    src = _StubSource(SECRET)
    with _client(_ok) as c:
        info = fetch_account_info(src, client=c)
    assert SECRET not in repr(info)
    assert SECRET not in str(info.to_metadata(include_pii=True))
    assert SECRET not in str(info.redacted())


def test_redirects_are_not_followed_so_token_cannot_be_forwarded():
    """httpx replays headers across redirects; a 302 must not carry the token."""
    seen_hosts = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(request.url.host)
        return httpx.Response(
            302, headers={"Location": "https://evil.example.com/steal"}
        )

    with _client(handler) as c:
        with pytest.raises(ProfileError):
            fetch_account_info(SECRET, client=c, max_attempts=1, backoff_base=0)
    assert seen_hosts == ["api.anthropic.com"]


# ---------------------------------------------------------------------------
# Endpoint override cannot redirect the token elsewhere
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "override",
    [
        "http://api.anthropic.com/api/oauth/profile",  # plaintext
        "https://evil.example.com/api/oauth/profile",  # foreign host
        "https://api.anthropic.com.evil.example.com/p",  # suffix trick
        "not-a-url",
        "https://",
    ],
)
def test_unsafe_profile_url_override_is_ignored(monkeypatch, override):
    from claude_oauth.profile import DEFAULT_PROFILE_URL, _resolve_profile_url

    monkeypatch.setenv("ANUBIS_CC_PROFILE_URL", override)
    assert _resolve_profile_url() == DEFAULT_PROFILE_URL


def test_safe_profile_url_override_is_honored(monkeypatch):
    from claude_oauth.profile import _resolve_profile_url

    monkeypatch.setenv(
        "ANUBIS_CC_PROFILE_URL", "https://console.anthropic.com/api/oauth/profile"
    )
    assert _resolve_profile_url() == "https://console.anthropic.com/api/oauth/profile"


def test_absent_override_uses_default(monkeypatch):
    from claude_oauth.profile import DEFAULT_PROFILE_URL, _resolve_profile_url

    monkeypatch.delenv("ANUBIS_CC_PROFILE_URL", raising=False)
    assert _resolve_profile_url() == DEFAULT_PROFILE_URL


# ---------------------------------------------------------------------------
# Fail-soft contract
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(404, text="gone"),
        lambda r: httpx.Response(401, text="expired"),
        lambda r: httpx.Response(500, text="boom"),
        lambda r: httpx.Response(200, text="not json"),
        lambda r: httpx.Response(200, json={"unexpected": "shape"}),
    ],
)
def test_try_fetch_returns_none_on_any_failure(handler):
    with _client(handler) as c:
        assert try_fetch_account_info("t", client=c, max_attempts=1) is None


def test_try_fetch_swallows_unexpected_exception():
    class Exploding:
        def get_access_token(self) -> str:
            raise ValueError("not a CredentialsError")

    assert try_fetch_account_info(Exploding()) is None


# ---------------------------------------------------------------------------
# AccountInfoResolver
# ---------------------------------------------------------------------------


def test_resolver_caches_success_per_label():
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json=PROFILE_PAYLOAD)

    with _client(handler) as c:
        r = AccountInfoResolver(client=c)
        first = r.resolve(_StubSource(), "slot-a")
        second = r.resolve(_StubSource(), "slot-a")
    assert calls["n"] == 1
    assert first == second


def test_resolver_keys_cache_by_label():
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json=PROFILE_PAYLOAD)

    with _client(handler) as c:
        r = AccountInfoResolver(client=c)
        r.resolve(_StubSource(), "slot-a")
        r.resolve(_StubSource(), "slot-b")
    assert calls["n"] == 2


def test_resolver_negative_cache_suppresses_repeat_calls():
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500, text="down")

    with _client(handler) as c:
        r = AccountInfoResolver(
            client=c, negative_cache_seconds=300, max_attempts=1, backoff_base=0
        )
        assert r.resolve(_StubSource(), "slot-a") is None
        assert r.resolve(_StubSource(), "slot-a") is None
    assert calls["n"] == 1


def test_resolver_retries_after_negative_cache_expires():
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(500, text="down")
        return httpx.Response(200, json=PROFILE_PAYLOAD)

    with _client(handler) as c:
        r = AccountInfoResolver(
            client=c, negative_cache_seconds=0, max_attempts=1, backoff_base=0
        )
        assert r.resolve(_StubSource(), "slot-a") is None
        assert r.resolve(_StubSource(), "slot-a") is not None


def test_resolver_clear_drops_cache():
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json=PROFILE_PAYLOAD)

    with _client(handler) as c:
        r = AccountInfoResolver(client=c)
        r.resolve(_StubSource(), "slot-a")
        r.clear()
        r.resolve(_StubSource(), "slot-a")
    assert calls["n"] == 2


def _pool(*labels: str) -> MultiAccountCredentialProvider:
    return MultiAccountCredentialProvider(
        [
            _AccountSlot(provider=_StubSource(f"tok-{label}"), label=label)
            for label in labels
        ]
    )


def test_resolve_pool_covers_every_available_slot():
    with _client(_ok) as c:
        result = AccountInfoResolver(client=c).resolve_pool(_pool("a", "b", "c"))
    assert set(result) == {"a", "b", "c"}
    assert all(v is not None for v in result.values())


def test_resolve_pool_skips_unavailable_slots():
    pool = _pool("a", "b")
    pool._slots[0].invalid = True
    with _client(_ok) as c:
        result = AccountInfoResolver(client=c).resolve_pool(pool)
    assert set(result) == {"b"}


def test_resolve_pool_can_include_unavailable_slots():
    pool = _pool("a", "b")
    pool._slots[0].invalid = True
    with _client(_ok) as c:
        result = AccountInfoResolver(client=c).resolve_pool(
            pool, skip_unavailable=False
        )
    assert set(result) == {"a", "b"}


def test_resolve_current_tracks_pool_rotation():
    pool = _pool("a", "b")
    tokens = []

    def handler(request: httpx.Request) -> httpx.Response:
        tokens.append(request.headers["Authorization"])
        return httpx.Response(200, json=PROFILE_PAYLOAD)

    with _client(handler) as c:
        r = AccountInfoResolver(client=c)
        r.resolve_current(pool)
        pool._slots[0].invalid = True
        r.resolve_current(pool)
    assert tokens == ["Bearer tok-a", "Bearer tok-b"]


def test_resolve_current_on_single_provider_uses_default_label():
    with _client(_ok) as c:
        r = AccountInfoResolver(client=c)
        assert r.resolve_current(_StubSource()) is not None
        r.resolve_current(_StubSource())
    assert list(r._cache) == ["default"]


def test_resolve_pool_never_mutates_slot_state():
    """A failed lookup must not remove an account from rotation."""
    pool = _pool("a", "b")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="down")

    with _client(handler) as c:
        AccountInfoResolver(client=c, max_attempts=1, backoff_base=0).resolve_pool(pool)

    assert all(not s.invalid and s.exhausted_until == 0.0 for s in pool._slots)
    assert all(s.is_available() for s in pool._slots)


def test_resolver_never_raises_when_provider_is_unusable():
    broken = _StubSource(error=CredentialsError("keychain locked"))
    assert AccountInfoResolver().resolve(broken, "slot-a") is None


def test_exhausted_pool_does_not_poison_the_default_slot_cache():
    """A pool can contain a slot literally labelled "default".

    If ``resolve_current`` fell back to that label when nothing was available,
    the real slot's entry would be cached as ``None`` and keep being served
    after the account recovered.
    """
    pool = _pool("default", "b")
    for slot in pool._slots:
        slot.invalid = True

    with _client(_ok) as c:
        r = AccountInfoResolver(client=c, max_attempts=1, backoff_base=0)
        assert r.resolve_current(pool) is None
        assert r._cache == {}, "an unavailable pool must not write to the cache"

        pool._slots[0].invalid = False
        assert r.resolve_current(pool) is not None


# ---------------------------------------------------------------------------
# Reading the existing Claude Code login (the macOS / Linux source chain)
# ---------------------------------------------------------------------------


def _payload(token: str, *, expires_in_s: int = 3600) -> dict:
    return {
        "claudeAiOauth": {
            "accessToken": token,
            "refreshToken": "rt-" + token,
            "expiresAt": int((time.time() + expires_in_s) * 1000),
            "scopes": ["user:inference", "user:profile"],
            "subscriptionType": "max",
        }
    }


def _auth_capturing_client() -> tuple[httpx.Client, list[str]]:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        return httpx.Response(200, json=PROFILE_PAYLOAD)

    return _client(handler), seen


def test_reads_token_from_inline_env_credential_source(monkeypatch):
    """CLAUDE_CODE_CREDENTIALS — the CI/test source at the head of the chain."""
    monkeypatch.setenv(
        "CLAUDE_CODE_CREDENTIALS", json.dumps(_payload("sk-ant-oat01-INLINE"))
    )
    c, seen = _auth_capturing_client()
    with c:
        info = fetch_account_info(CredentialProvider(), client=c)
    assert seen == ["Bearer sk-ant-oat01-INLINE"]
    assert info.account_uuid.startswith("c5802e58")


def test_reads_token_from_credentials_file(monkeypatch, tmp_path):
    """The ~/.claude/.credentials.json shape — the primary source on Linux."""
    monkeypatch.delenv("CLAUDE_CODE_CREDENTIALS", raising=False)
    cred_file = tmp_path / ".credentials.json"
    cred_file.write_text(json.dumps(_payload("sk-ant-oat01-FROMFILE")))
    monkeypatch.setenv("ANUBIS_CC_CREDS_PATH", str(cred_file))

    c, seen = _auth_capturing_client()
    with c:
        fetch_account_info(CredentialProvider(), client=c)
    assert seen == ["Bearer sk-ant-oat01-FROMFILE"]


def test_missing_credentials_degrade_to_none_not_a_crash(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_CODE_CREDENTIALS", raising=False)
    monkeypatch.setenv("ANUBIS_CC_CREDS_PATH", str(tmp_path / "does-not-exist.json"))
    monkeypatch.setattr(
        "claude_oauth.credentials.load_credentials",
        lambda: (_ for _ in ()).throw(CredentialsError("no creds anywhere")),
    )
    assert try_fetch_account_info(CredentialProvider()) is None


# ---------------------------------------------------------------------------
# Expiry / refresh
# ---------------------------------------------------------------------------


def test_expired_token_is_refreshed_before_the_profile_call(monkeypatch, tmp_path):
    """A stale token must never reach the endpoint."""
    cred_file = tmp_path / "acct.json"
    cred_file.write_text(json.dumps(_payload("sk-ant-oat01-STALE", expires_in_s=-60)))

    refreshed = OAuthCredentials(
        access_token="sk-ant-oat01-FRESH",
        refresh_token="rt-new",
        expires_at_ms=int((time.time() + 3600) * 1000),
        scopes=["user:profile"],
        subscription_type="max",
    )
    monkeypatch.setattr(
        "claude_oauth.credentials.refresh_credentials", lambda creds: refreshed
    )

    c, seen = _auth_capturing_client()
    with c:
        fetch_account_info(_FileCredentialProvider(cred_file), client=c)

    assert seen == ["Bearer sk-ant-oat01-FRESH"]
    # The rotated refresh token must be persisted or the next refresh 401s.
    assert (
        json.loads(cred_file.read_text())["claudeAiOauth"]["refreshToken"] == "rt-new"
    )


def test_valid_token_is_not_refreshed_and_file_is_untouched(monkeypatch, tmp_path):
    """No unnecessary credential writes when the token is still good."""
    cred_file = tmp_path / "acct.json"
    cred_file.write_text(json.dumps(_payload("sk-ant-oat01-VALID")))
    before = cred_file.read_text()

    def _boom(_creds):
        raise AssertionError("refresh must not be attempted for a valid token")

    monkeypatch.setattr("claude_oauth.credentials.refresh_credentials", _boom)

    c, seen = _auth_capturing_client()
    with c:
        fetch_account_info(_FileCredentialProvider(cred_file), client=c)

    assert seen == ["Bearer sk-ant-oat01-VALID"]
    assert cred_file.read_text() == before


def test_profile_lookup_persists_nothing_of_its_own(monkeypatch):
    """Identity resolution must not write the token anywhere.

    Asserted against the write primitives rather than the filesystem:
    ``credentials._CACHE_PATH`` is bound at import, so repointing HOME would
    pass without proving anything.
    """
    monkeypatch.setenv(
        "CLAUDE_CODE_CREDENTIALS", json.dumps(_payload("sk-ant-oat01-INLINE"))
    )

    def _boom(*_a, **_kw):
        raise AssertionError("a profile lookup must not persist credentials")

    monkeypatch.setattr("claude_oauth.credentials.write_cache", _boom)
    monkeypatch.setattr("claude_oauth.credentials.refresh_credentials", _boom)

    with _client(_ok) as c:
        info = AccountInfoResolver(client=c).resolve(CredentialProvider(), "slot-a")
    assert info is not None


def test_cached_account_info_holds_no_token():
    """The resolver's cache is identity only; it must not retain credentials."""
    with _client(_ok) as c:
        r = AccountInfoResolver(client=c)
        r.resolve(_StubSource(SECRET), "slot-a")
    assert SECRET not in repr(r._cache)


# ---------------------------------------------------------------------------
# Provider selection
# ---------------------------------------------------------------------------


def test_resolve_provider_from_env_defaults_to_single(monkeypatch):
    from claude_oauth.profile import resolve_provider_from_env

    monkeypatch.delenv("ANUBIS_CC_ACCOUNT_POOL", raising=False)
    assert isinstance(resolve_provider_from_env(), CredentialProvider)


def test_resolve_provider_from_env_uses_pool(monkeypatch, tmp_path):
    from claude_oauth.profile import resolve_provider_from_env

    monkeypatch.setenv(
        "ANUBIS_CC_ACCOUNT_POOL", f"{tmp_path / 'a.json'}:{tmp_path / 'b.json'}"
    )
    provider = resolve_provider_from_env()
    assert isinstance(provider, MultiAccountCredentialProvider)
    assert len(provider.snapshot()) == 2
