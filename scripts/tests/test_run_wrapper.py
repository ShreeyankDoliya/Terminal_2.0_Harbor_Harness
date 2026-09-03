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


@pytest.fixture
def creds(tmp_path: Path) -> Path:
    """A credential pool file good enough for the wrapper's preflight."""
    pool = tmp_path / "account.json"
    pool.write_text('{"claudeAiOauth": {"accessToken": "sk-ant-oat01-TEST"}}')
    return pool


def _invoke(
    creds: Path,
    *args: str,
    secret: str = "test-secret",
    zai_key: str | None = None,
    glm_model: str | None = None,
) -> subprocess.CompletedProcess:
    """Run the wrapper under --dry-run with a hermetic environment.

    ANUBIS_HOME and HOME are redirected into the test's tmp dir so the
    developer's real ~/.anubis/subscription.env and ~/.zai_api_key can never
    leak into an assertion — without that, a laptop configured for the GLM
    route would pass the "fails without a key" test.
    """
    sandbox = creds.parent
    (sandbox / "anubis_home").mkdir(exist_ok=True)
    (sandbox / "home").mkdir(exist_ok=True)

    env = dict(os.environ)
    env.update(
        {
            "ANUBIS_CC_ACCOUNT_POOL": str(creds),
            "HARBOR_BIN": "/usr/bin/true",
            # A python that can import fastapi/uvicorn/httpx; the wrapper
            # refuses to run without one.
            "PATH": f"{SCRIPTS_DIR / '.venv' / 'bin'}:{env.get('PATH', '')}",
            "ANUBIS_HOME": str(sandbox / "anubis_home"),
            "HOME": str(sandbox / "home"),
        }
    )
    if secret:
        env["ANUBIS_CC_BRIDGE_SECRET"] = secret
    else:
        env.pop("ANUBIS_CC_BRIDGE_SECRET", None)
    for var in ("ANTHROPIC_BASE_URL", "REWARDKIT_FORCE_OAUTH",
                "ANUBIS_ZAI_API_KEY", "ANUBIS_GLM_MODEL",
                "ANUBIS_ZAI_BASE_URL"):
        env.pop(var, None)
    if zai_key is not None:
        env["ANUBIS_ZAI_API_KEY"] = zai_key
    if glm_model is not None:
        env["ANUBIS_GLM_MODEL"] = glm_model

    return subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def _run(creds: Path, *args: str, **kwargs) -> str:
    result = _invoke(creds, *args, **kwargs)
    return result.stdout + result.stderr


pytestmark = pytest.mark.skipif(
    not (SCRIPTS_DIR / ".venv" / "bin" / "python3").exists()
    or shutil.which("docker") is None,
    reason="needs scripts/.venv and a docker daemon (the wrapper preflights both)",
)


class TestDefaults:
    def test_agent_defaults_to_claude_code(self, creds):
        assert "--agent claude-code" in _norm(_run(creds, "-p", "T"))

    def test_model_defaults_to_opus_4_8(self, creds):
        out = _norm(_run(creds, "-p", "T"))
        assert "--model claude-opus-4-8" in out

    def test_explicit_model_is_not_overridden(self, creds):
        out = _norm(_run(creds, "-p", "T", "-m", "claude-opus-5"))
        assert "-m claude-opus-5" in out
        assert "claude-opus-4-8" not in out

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
                "PATH": f"{SCRIPTS_DIR / '.venv' / 'bin'}:{env.get('PATH', '')}",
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


class TestModelRouting:
    """The GLM/Z.ai route.

    A regression here is expensive in a specific way: the agent would either
    run on the wrong provider, or a Claude subscription bearer would be sent to
    a third-party endpoint. Both are invisible in a successful run.
    """

    KEY = "test.fakekey123"

    def test_glm_alias_resolves_to_default_model(self, creds):
        out = _norm(_run(creds, "-p", "T", "-m", "glm", zai_key=self.KEY))
        assert "-m glm-5.3" in out
        assert "via Z.ai" in out

    def test_glm_route_points_agent_at_zai(self, creds):
        out = _norm(_run(creds, "-p", "T", "-m", "glm", zai_key=self.KEY))
        assert "ANTHROPIC_BASE_URL=https://api.z.ai/api/anthropic" in out
        # Both key vars: harbor forwards whichever it finds, Z.ai honours the
        # AUTH_TOKEN form.
        assert f"ANTHROPIC_API_KEY={self.KEY}" in out
        assert f"ANTHROPIC_AUTH_TOKEN={self.KEY}" in out

    def test_glm_route_strips_the_subscription_bearer(self, creds):
        """A Claude OAuth token must never reach a third-party endpoint."""
        out = _norm(_run(creds, "-p", "T", "-m", "glm", zai_key=self.KEY))
        assert "env -u CLAUDE_CODE_OAUTH_TOKEN" in out

    def test_literal_glm_model_passes_through(self, creds):
        """The requirements-pinned glm-5.2 must work without a code change."""
        out = _norm(_run(creds, "-p", "T", "-m", "glm-5.2", zai_key=self.KEY))
        assert "-m glm-5.2" in out
        assert "glm-5.3" not in out

    def test_anubis_glm_model_overrides_the_default(self, creds):
        out = _norm(
            _run(creds, "-p", "T", "-m", "glm", zai_key=self.KEY, glm_model="glm-4.7")
        )
        assert "-m glm-4.7" in out
        assert "glm-5.3" not in out

    def test_glm_without_a_key_fails_before_harbor(self, creds):
        result = _invoke(creds, "-p", "T", "-m", "glm")
        out = result.stdout + result.stderr
        assert result.returncode == 5
        assert "needs a Z.ai API key" in out
        # The harbor command must never have been composed.
        assert "/usr/bin/true" not in out

    def test_unknown_model_is_rejected(self, creds):
        result = _invoke(creds, "-p", "T", "-m", "gpt-4")
        assert result.returncode == 2
        assert "unknown --model" in (result.stdout + result.stderr)
        assert "/usr/bin/true" not in (result.stdout + result.stderr)

    def test_opus5_alias_resolves(self, creds):
        out = _norm(_run(creds, "-p", "T", "-m", "opus-5"))
        assert "-m claude-opus-5" in out

    def test_anthropic_route_adds_no_env_prefix(self, creds):
        """The default path must compose exactly as it did before GLM existed."""
        out = _norm(_run(creds, "-p", "T"))
        assert "env -u" not in out
        assert "api.z.ai" not in out

    def test_judge_stays_on_the_subscription_over_glm(self, creds):
        """Scores must stay comparable across agent cohorts."""
        out = _norm(
            _run(creds, "-p", "T", "-m", "glm", "--judge-with", zai_key=self.KEY)
        )
        assert "--ve REWARDKIT_JUDGE=claude-sonnet-4-6" in out
        assert "--ve ANTHROPIC_API_BASE=http://" in out

    def test_no_empty_argument_leaks_on_the_glm_route(self, creds):
        assert "''" not in _run(creds, "-p", "T", "-m", "glm", zai_key=self.KEY)
