"""Kiro credential validation.

Unlike Anthropic / ChatGPT subscriptions, Kiro's OAuth token is sealed inside
the ``kiro-cli`` Rust binary and is NOT extractable as a bearer. The only
sanctioned way to use the subscription is to spawn ``kiro-cli acp`` as a
subprocess and let it manage auth internally.

So "credentials" here is a sentinel: we verify ``kiro-cli`` is installed and
logged in (``kiro-cli whoami`` succeeds), and return a provider object that
other parts of the bridge can call ``get_access_token()`` on -- it returns an
opaque marker string, mirroring the Claude/Codex provider API shape so the
bridge code paths line up, but the string itself is never sent anywhere.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional

_LOG = logging.getLogger(__name__)


class CredentialsError(RuntimeError):
    """Raised when kiro-cli is not installed or not logged in."""


# Opaque marker returned by get_access_token(). kiro-cli owns the real token;
# the bridge only needs *something* to pass through the provider API so the
# code shape matches claude_oauth / codex_oauth.
KIRO_SENTINEL_TOKEN = "kiro-cli-session"


@dataclass
class KiroIdentity:
    """What ``kiro-cli whoami`` tells us about the current session."""

    raw: str
    email: Optional[str] = None
    profile: Optional[str] = None


def _resolve_kiro_cli() -> str:
    """Find the ``kiro-cli`` binary, honoring an env override."""
    override = os.environ.get("KIRO_CLI_PATH", "").strip()
    if override:
        if not os.path.isfile(override) or not os.access(override, os.X_OK):
            raise CredentialsError(
                f"KIRO_CLI_PATH={override} is set but is not an executable file."
            )
        return override
    found = shutil.which("kiro-cli")
    if found:
        return found
    for candidate in (
        "/opt/homebrew/bin/kiro-cli",
        "/usr/local/bin/kiro-cli",
        os.path.expanduser("~/.local/bin/kiro-cli"),
    ):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise CredentialsError(
        "kiro-cli not found on PATH. Install Kiro CLI first "
        "(see https://kiro.dev/) or set KIRO_CLI_PATH=<absolute path>."
    )


def _parse_whoami(output: str) -> KiroIdentity:
    """Extract email + profile from ``kiro-cli whoami`` output.

    The format is informal: a blank-line-separated block, e.g.::

        Logged in with IAM Identity Center (https://ethara.awsapps.com/start/)
        Email: rahul.k@ethara.ai

        Profile:
        KiroProfile-us-east-1
        arn:aws:codewhisperer:...
    """
    email: Optional[str] = None
    profile: Optional[str] = None
    lines = [ln.strip() for ln in output.splitlines()]
    for i, line in enumerate(lines):
        low = line.lower()
        if low.startswith("email:"):
            email = line.split(":", 1)[1].strip() or None
        elif low.startswith("profile:"):
            tail = line.split(":", 1)[1].strip()
            if tail:
                profile = tail
            else:
                # Profile value is on the next non-empty line.
                for ln in lines[i + 1 :]:
                    if ln:
                        profile = ln
                        break
    return KiroIdentity(raw=output.strip(), email=email, profile=profile)


def check_whoami(kiro_cli_path: Optional[str] = None, timeout: float = 15.0) -> KiroIdentity:
    """Run ``kiro-cli whoami`` and parse the result; raise CredentialsError on failure."""
    cli = kiro_cli_path or _resolve_kiro_cli()
    try:
        result = subprocess.run(
            [cli, "whoami"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as e:
        raise CredentialsError(f"kiro-cli not executable: {e}") from e
    except subprocess.TimeoutExpired as e:
        raise CredentialsError(
            f"kiro-cli whoami timed out after {timeout:.0f}s; the CLI may be hung."
        ) from e

    if result.returncode != 0:
        stderr = (result.stderr or "").strip() or (result.stdout or "").strip() or "(no output)"
        if "not logged in" in stderr.lower() or "login" in stderr.lower():
            raise CredentialsError(
                "kiro-cli is not logged in. Run `kiro-cli login` on this host first.\n"
                f"kiro-cli whoami said: {stderr}"
            )
        raise CredentialsError(
            f"kiro-cli whoami failed (exit {result.returncode}): {stderr}"
        )

    out = (result.stdout or "").strip()
    if not out:
        raise CredentialsError("kiro-cli whoami returned empty output.")
    return _parse_whoami(out)


class CredentialProvider:
    """Single-account Kiro credential provider.

    Mirrors the surface of ``claude_oauth.CredentialProvider`` so bridge code
    using the same shape works unchanged. The ``access_token`` here is the
    opaque sentinel ``KIRO_SENTINEL_TOKEN``; the real OAuth bearer lives
    inside the ``kiro-cli`` subprocess the bridge spawns.
    """

    def __init__(self, kiro_cli_path: Optional[str] = None) -> None:
        self._kiro_cli_path = kiro_cli_path
        self._identity: Optional[KiroIdentity] = None

    @property
    def kiro_cli_path(self) -> str:
        if self._kiro_cli_path is None:
            self._kiro_cli_path = _resolve_kiro_cli()
        return self._kiro_cli_path

    @property
    def identity(self) -> KiroIdentity:
        if self._identity is None:
            self._identity = check_whoami(self.kiro_cli_path)
        return self._identity

    def get_access_token(self) -> str:
        # Force a whoami on first call so startup fails fast on a bad config.
        _ = self.identity
        return KIRO_SENTINEL_TOKEN

    def force_reload(self) -> None:
        """Drop cached identity so the next access re-runs ``kiro-cli whoami``."""
        self._identity = None


def load_credentials(kiro_cli_path: Optional[str] = None) -> KiroIdentity:
    """Convenience: resolve + validate in one call. Raises on failure."""
    return check_whoami(kiro_cli_path or _resolve_kiro_cli())
