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


def _run(creds: Path, *args: str, secret: str = "test-secret") -> str:
    env = dict(os.environ)
    env.update(
        {
            "ANUBIS_CC_ACCOUNT_POOL": str(creds),
            "HARBOR_BIN": "/usr/bin/true",
            # A python that can import fastapi/uvicorn/httpx; the wrapper
            # refuses to run without one.
            "PATH": f"{SCRIPTS_DIR / '.venv' / 'bin'}:{env.get('PATH', '')}",
        }
    )
    if secret:
        env["ANUBIS_CC_BRIDGE_SECRET"] = secret
    else:
        env.pop("ANUBIS_CC_BRIDGE_SECRET", None)
    env.pop("ANTHROPIC_BASE_URL", None)
    env.pop("REWARDKIT_FORCE_OAUTH", None)

    result = subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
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
