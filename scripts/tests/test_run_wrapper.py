"""Tests for scripts/run-with-subscription.sh — argument composition.

The wrapper decides three things that silently change what a pilot bills and
how it is graded: which agent runs, which model it runs, and whether the rubric
judge is routed through the bridge. Each is invisible in the output of a
successful run, so a regression here would spend real subscription tokens
against the wrong model before anyone noticed. These tests pin them.

Everything runs through `--dry-run`, so no bridge starts and no trial executes.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "run-with-subscription.sh"
SCRIPTS_DIR = SCRIPT.parent
HARNESS_ROOT = SCRIPTS_DIR.parent


def _bridge_python() -> Path | None:
    """The interpreter the wrapper itself would pick, in its own order.

    run-with-subscription.sh prefers scripts/.venv, then the harness venv one
    level up. Gating only on scripts/.venv made this whole module skip on a
    standard `uv sync` checkout -- where the wrapper works fine -- so the
    tests silently never ran.
    """
    for cand in (SCRIPTS_DIR / ".venv" / "bin" / "python3",
                 HARNESS_ROOT / ".venv" / "bin" / "python3"):
        if cand.exists():
            return cand
    return None


BRIDGE_PYTHON = _bridge_python()


@pytest.fixture
def creds(tmp_path: Path) -> Path:
    """A credential pool file good enough for the wrapper's preflight."""
    pool = tmp_path / "account.json"
    pool.write_text('{"claudeAiOauth": {"accessToken": "sk-ant-oat01-TEST"}}')
    return pool


def _run(
    creds: Path,
    *args: str,
    secret: str = "test-secret",
    zai_key: str | None = None,
    glm_model: str | None = None,
) -> str:
    env = dict(os.environ)
    env.update(
        {
            "ANUBIS_CC_ACCOUNT_POOL": str(creds),
            "HARBOR_BIN": "/usr/bin/true",
            # A python that can import fastapi/uvicorn/httpx; the wrapper
            # refuses to run without one.
            "PATH": f"{BRIDGE_PYTHON.parent}:{env.get('PATH', '')}",
            # Point the config lookup at an empty tmp dir. Without this the
            # wrapper falls back to the developer's real ~/.anubis/subscription.env,
            # so whether "GLM with no key" fails would depend on whose laptop
            # ran the suite.
            "ANUBIS_HOME": str(creds.parent),
        }
    )
    if secret:
        env["ANUBIS_CC_BRIDGE_SECRET"] = secret
    else:
        env.pop("ANUBIS_CC_BRIDGE_SECRET", None)
    env.pop("ANTHROPIC_BASE_URL", None)
    env.pop("REWARDKIT_FORCE_OAUTH", None)
    # Same reason as ANUBIS_HOME: never inherit the caller's GLM settings.
    env.pop("ANUBIS_ZAI_API_KEY", None)
    env.pop("ANUBIS_GLM_MODEL", None)
    if zai_key:
        env["ANUBIS_ZAI_API_KEY"] = zai_key
    if glm_model:
        env["ANUBIS_GLM_MODEL"] = glm_model

    result = subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    return result.stdout + result.stderr


pytestmark = pytest.mark.skipif(
    BRIDGE_PYTHON is None or shutil.which("docker") is None,
    reason="needs a venv with fastapi/uvicorn/httpx and a docker daemon "
           "(the wrapper preflights both)",
)


class TestDefaults:
    def test_agent_defaults_to_claude_code(self, creds):
        assert "--agent claude-code" in _norm(_run(creds, "-p", "T"))

    def test_model_defaults_to_opus_5(self, creds):
        out = _norm(_run(creds, "-p", "T"))
        assert "--model claude-opus-5" in out

    def test_explicit_model_is_not_overridden(self, creds):
        out = _norm(_run(creds, "-p", "T", "-m", "claude-opus-5"))
        assert "-m claude-opus-5" in out
        assert "claude-opus-4-8" not in out

    def test_literal_legacy_model_still_passes_through(self, creds):
        """A literal Anthropic string predates the alias layer and must survive
        it: the alias table is additive, not a whitelist that narrows what runs."""
        out = _norm(_run(creds, "-p", "T", "--model", "claude-opus-4-8"))
        assert "--model claude-opus-4-8" in out


class TestModelRouting:
    """Aliases resolve to (model string, provider route).

    Opus rides the OAuth bridge; GLM is Zhipu and cannot, so it gets Z.ai via an
    `env` prefix on the harbor command. Confusing the two would either bill the
    wrong account or send a Claude bearer token to a third party.
    """

    def test_opus_alias_resolves_and_stays_on_the_bridge(self, creds):
        out = _norm(_run(creds, "-p", "T", "--model", "opus-5"))
        assert "--model claude-opus-5" in out
        assert "api.z.ai" not in out

    def test_glm_alias_routes_to_zai(self, creds):
        out = _norm(_run(creds, "-p", "T", "--model", "glm-5.3", zai_key="sk-zai-TEST"))
        assert "--model glm-5.3" in out
        assert "ANTHROPIC_BASE_URL=https://api.z.ai/api/anthropic" in out
        # The bridge must still be launched -- the judge needs it.
        assert "claude_oauth.launcher" in out

    def test_glm_does_not_leak_the_subscription_token(self, creds):
        out = _norm(_run(creds, "-p", "T", "--model", "glm-5.3", zai_key="sk-zai-TEST"))
        assert "-u CLAUDE_CODE_OAUTH_TOKEN" in out

    def test_glm_model_string_is_overridable(self, creds):
        """Z.ai's docs still list glm-4.7, so the 5.3 string is unverified. It
        must be correctable from config without touching the script."""
        out = _norm(
            _run(creds, "-p", "T", "--model", "glm-5.3",
                 zai_key="sk-zai-TEST", glm_model="glm-4.7")
        )
        assert "--model glm-4.7" in out

    def test_glm_without_a_key_fails_fast(self, creds):
        out = _run(creds, "-p", "T", "--model", "glm-5.3")
        assert "needs a Z.ai API key" in out
        assert "/usr/bin/true" not in out  # never reached the harbor command

    def test_unknown_alias_is_rejected(self, creds):
        """A typo must die here, not as a 404 forty minutes into a run."""
        out = _run(creds, "-p", "T", "--model", "gpt-9")
        assert "unknown --model" in out
        assert "/usr/bin/true" not in out

    def test_no_empty_argument_leaks_through(self, creds):
        """An empty bash array expands to a stray '' on macOS bash 3.2, which
        harbor would reject as an unknown argument."""
        assert "''" not in _run(creds, "-p", "T")


class TestJudgeRouting:
    def test_judge_off_by_default(self, creds):
        out = _run(creds, "-p", "T")
        assert "REWARDKIT_JUDGE" not in out
        assert "--port" not in out

    def test_judge_with_defaults_to_sonnet_4_6(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with"))
        assert "--ve REWARDKIT_JUDGE=claude-sonnet-4-6" in out

    def test_judge_model_can_be_pinned(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with", "claude-sonnet-5"))
        assert "--ve REWARDKIT_JUDGE=claude-sonnet-5" in out

    def test_judge_model_equals_form(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with=claude-sonnet-5"))
        assert "--ve REWARDKIT_JUDGE=claude-sonnet-5" in out

    def test_judge_flag_does_not_swallow_the_next_flag(self, creds):
        """`--judge-with -p T` must take the default, not treat '-p' as a model."""
        out = _norm(_run(creds, "--judge-with", "-p", "T"))
        assert "--ve REWARDKIT_JUDGE=claude-sonnet-4-6" in out
        assert "-p T" in out

    def test_bridge_port_is_pinned_and_matches_the_judge_url(self, creds):
        """The verifier is told a URL; the bridge must actually listen there."""
        out = _norm(_run(creds, "-p", "T", "--judge-with"))
        port = re.search(r"--port (\d+)", out)
        url = re.search(r"ANTHROPIC_API_BASE=http://[^:]+:(\d+)", out)
        assert port and url, out
        assert port.group(1) == url.group(1)

    def test_judge_gets_the_bridge_secret(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with", secret="s3cr3t"))
        assert "--ve ANTHROPIC_API_KEY=s3cr3t" in out

    def test_judge_url_uses_a_container_reachable_host(self, creds):
        """127.0.0.1 inside the verifier container is the container itself."""
        out = _norm(_run(creds, "-p", "T", "--judge-with"))
        host = re.search(r"ANTHROPIC_API_BASE=http://([^:]+):", out)
        assert host and host.group(1) not in ("127.0.0.1", "localhost", "0.0.0.0")

    def test_judging_without_a_secret_is_refused(self, creds, tmp_path):
        """Without a secret the verifier could not authenticate, and every
        rubric criterion would silently score zero. Fail loudly instead."""
        env_home = tmp_path / "home"
        (env_home).mkdir()
        env = dict(os.environ)
        env.update(
            {
                "ANUBIS_CC_ACCOUNT_POOL": str(creds),
                "HARBOR_BIN": "/usr/bin/true",
                "ANUBIS_HOME": str(env_home),  # no subscription.env to read
                "PATH": f"{BRIDGE_PYTHON.parent}:{env.get('PATH', '')}",
            }
        )
        env.pop("ANUBIS_CC_BRIDGE_SECRET", None)
        result = subprocess.run(
            ["bash", str(SCRIPT), "--dry-run", "-p", "T", "--judge-with"],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )
        assert result.returncode != 0
        assert "ANUBIS_CC_BRIDGE_SECRET" in (result.stdout + result.stderr)


def _norm(text: str) -> str:
    """The dry-run printer uses %q, which pads with double spaces."""
    return re.sub(r"\s+", " ", text)
