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
ANUBIS_RUN = SCRIPTS_DIR / "anubis-run"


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
    bedrock_key: str | None = None,
    bedrock_arn: str | None = None,
    bedrock_region: str | None = None,
    judge_provider: str | None = None,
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
                 "ANUBIS_ZAI_BASE_URL", "ANUBIS_JUDGE_PROVIDER",
                 "ANUBIS_CODEX_JUDGE_MODEL", "ANUBIS_CODEX_BRIDGE_SECRET",
                 "ANUBIS_CODEX_BRIDGE_HOST_ALIAS", "ANUBIS_CODEX_BRIDGE_BIND"):
        env.pop(var, None)
    for var in (
        "ANUBIS_BEDROCK_API_KEY",
        "ANUBIS_BEDROCK_MODEL_ARN",
        "ANUBIS_BEDROCK_REGION",
        "AWS_BEARER_TOKEN_BEDROCK",
        "AWS_REGION_NAME",
        "AWS_REGION",
        "CLAUDE_CODE_USE_BEDROCK",
    ):
        env.pop(var, None)
    # Wrapper unit tests exercise command composition, not Docker Desktop host
    # discovery. Pin a documentation-only container IP so the suite stays
    # hermetic even when the local Docker daemon is busy or unavailable.
    env["ANUBIS_CODEX_BRIDGE_HOST_ALIAS"] = "192.0.2.1"
    if judge_provider is not None:
        env["ANUBIS_JUDGE_PROVIDER"] = judge_provider
    if zai_key is not None:
        env["ANUBIS_ZAI_API_KEY"] = zai_key
    if glm_model is not None:
        env["ANUBIS_GLM_MODEL"] = glm_model
    if bedrock_key is not None:
        env["ANUBIS_BEDROCK_API_KEY"] = bedrock_key
    if bedrock_arn is not None:
        env["ANUBIS_BEDROCK_MODEL_ARN"] = bedrock_arn
    if bedrock_region is not None:
        env["ANUBIS_BEDROCK_REGION"] = bedrock_region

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
    def test_agent_defaults_to_openhands(self, creds):
        assert "--agent openhands" in _norm(_run(creds, "-p", "T"))

    def test_model_defaults_to_opus_5(self, creds):
        out = _norm(_run(creds, "-p", "T"))
        assert "--model claude-opus-5" in out

    def test_explicit_model_is_not_overridden(self, creds):
        out = _norm(_run(creds, "-p", "T", "-m", "claude-opus-5"))
        assert "-m claude-opus-5" in out
        assert "--model claude-opus-5" not in out

    def test_no_empty_argument_leaks_through(self, creds):
        """An empty bash array expands to a stray '' on macOS bash 3.2, which
        harbor would reject as an unknown argument."""
        assert "''" not in _run(creds, "-p", "T")

    def test_agent_trajectory_is_declared_for_separate_verifiers(self, creds):
        out = _norm(_run(creds, "-p", "T"))
        assert "--artifact /logs/agent/trajectory.json" in out

    @pytest.mark.parametrize(
        "artifact_args",
        [
            ("--artifact", "/logs/agent/trajectory.json"),
            ("--artifact=/logs/agent/trajectory.json",),
        ],
    )
    def test_explicit_agent_trajectory_artifact_is_not_duplicated(
        self, creds, artifact_args
    ):
        out = _norm(_run(creds, "-p", "T", *artifact_args))
        assert out.count("/logs/agent/trajectory.json") == 1


class TestAnubisRun:
    def test_macos_runs_are_guarded_against_sleep(self):
        source = ANUBIS_RUN.read_text()
        assert '"$(uname -s)" = "Darwin"' in source
        assert "command -v caffeinate" in source
        assert 'exec caffeinate -dimsu "$_dir/run-with-subscription.sh"' in source
        assert 'exec "$_dir/run-with-subscription.sh" "${_run_args[@]}"' in source


class TestPendingSweepLock:
    def test_both_sweeps_go_through_the_locked_helper(self):
        source = SCRIPT.read_text()
        assert "_sweep_pending pre-sweep" in source
        assert "_sweep_pending post-sweep" in source
        assert source.count("finalize_pending.sh") == 3

    def test_lock_is_exclusive_and_reclaims_dead_holders(self):
        source = SCRIPT.read_text()
        assert 'lock="$_jobs_root/.finalize-sweep.lock"' in source
        assert 'if ! mkdir "$lock" 2>/dev/null; then' in source
        assert 'kill -0 "$holder"' in source
        assert "reclaiming stale sweep lock" in source

    def test_managed_operators_can_skip_each_sweep_independently(self):
        source = SCRIPT.read_text()
        assert '"${ANUBIS_SKIP_PRE_SWEEP:-0}" = "1"' in source
        assert '"${ANUBIS_SKIP_POST_SWEEP:-0}" = "1"' in source
        assert '"$label" = "pre-sweep"' in source
        assert '"$label" = "post-sweep"' in source
        assert "_sweep_pending post-sweep" in source


class TestJudgeRouting:
    """The Anthropic judge route.

    The harness default judge is now Codex (see TestCodexJudgeRouting), so every
    test here pins `judge_provider="anthropic"` on purpose: this is the
    documented one-line rollback, and it must keep composing exactly as it did
    before the Codex provider existed.
    """

    ANTHROPIC = {"judge_provider": "anthropic"}

    def test_judge_off_by_default(self, creds):
        out = _run(creds, "-p", "T")
        assert "REWARDKIT_JUDGE" not in out
        assert "codex_oauth.launcher" not in out

    def test_judge_with_defaults_to_sonnet_4_6(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with", **self.ANTHROPIC))
        assert "--ve REWARDKIT_JUDGE=claude-sonnet-4-6" in out

    def test_judge_model_can_be_pinned(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with", "claude-sonnet-5", **self.ANTHROPIC))
        assert "--ve REWARDKIT_JUDGE=claude-sonnet-5" in out

    def test_judge_model_equals_form(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with=claude-sonnet-5", **self.ANTHROPIC))
        assert "--ve REWARDKIT_JUDGE=claude-sonnet-5" in out

    def test_judge_flag_does_not_swallow_the_next_flag(self, creds):
        """`--judge-with -p T` must take the default, not treat '-p' as a model."""
        out = _norm(_run(creds, "--judge-with", "-p", "T", **self.ANTHROPIC))
        assert "--ve REWARDKIT_JUDGE=claude-sonnet-4-6" in out
        assert "-p T" in out

    def test_bridge_port_is_pinned_and_matches_the_judge_url(self, creds):
        """The verifier is told a URL; the bridge must actually listen there."""
        out = _norm(_run(creds, "-p", "T", "--judge-with", **self.ANTHROPIC))
        port = re.search(r"--port (\d+)", out)
        url = re.search(r"ANTHROPIC_API_BASE=http://[^:]+:(\d+)", out)
        assert port and url, out
        assert port.group(1) == url.group(1)

    def test_judge_gets_the_bridge_secret(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with", secret="s3cr3t", **self.ANTHROPIC))
        assert "--ve ANTHROPIC_API_KEY=REDACTED" in out
        assert "s3cr3t" not in out

    def test_judge_url_uses_a_container_reachable_host(self, creds):
        """127.0.0.1 inside the verifier container is the container itself."""
        out = _norm(_run(creds, "-p", "T", "--judge-with", **self.ANTHROPIC))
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
        assert "ANTHROPIC_API_KEY=REDACTED" in out
        assert "ANTHROPIC_AUTH_TOKEN=REDACTED" in out
        assert self.KEY not in out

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
            _run(creds, "-p", "T", "-m", "glm", "--judge-with", zai_key=self.KEY,
                 judge_provider="anthropic")
        )
        assert "--ve REWARDKIT_JUDGE=claude-sonnet-4-6" in out
        assert "--ve ANTHROPIC_API_BASE=http://" in out

    def test_no_empty_argument_leaks_on_the_glm_route(self, creds):
        assert "''" not in _run(creds, "-p", "T", "-m", "glm", zai_key=self.KEY)


class TestBedrockModelRouting:
    KEY = "bedrock-secret-sentinel"
    ARN = (
        "arn:aws:bedrock:ap-south-1:123456789012:"
        "application-inference-profile/glm-5-3-test"
    )

    @pytest.mark.parametrize("alias", ["bedrock", "glm/bedrock", "glm-5.3/bedrock"])
    def test_aliases_record_glm_label_and_route_runtime_to_arn(self, creds, alias):
        out = _norm(
            _run(
                creds,
                "-p",
                "T",
                "-m",
                alias,
                bedrock_key=self.KEY,
                bedrock_arn=self.ARN,
            )
        )
        assert "-m glm-5.3" in out
        assert f"--ae LLM_RUNTIME_MODEL=bedrock/{self.ARN}" in out
        assert "via AWS Bedrock profile (ap-south-1)" in out

    def test_openhands_receives_bedrock_configuration(self, creds):
        out = _norm(
            _run(
                creds,
                "-p",
                "T",
                "-m",
                "bedrock",
                bedrock_key=self.KEY,
                bedrock_arn=self.ARN,
            )
        )
        assert f"--ae LLM_RUNTIME_MODEL=bedrock/{self.ARN}" in out
        assert "--ae LLM_API_KEY=REDACTED" in out
        assert "--ae AWS_BEARER_TOKEN_BEDROCK=REDACTED" in out
        assert "--ae AWS_REGION_NAME=ap-south-1" in out
        assert "--ae AWS_REGION=ap-south-1" in out
        assert "--ae LITELLM_LOCAL_MODEL_COST_MAP=True" in out
        assert "--allow-agent-host bedrock-runtime.ap-south-1.amazonaws.com" in out
        assert "LLM_BASE_URL=" not in out
        assert "--ae LLM_EXTENDED_THINKING_BUDGET=" not in out
        assert self.KEY not in out

    def test_bedrock_does_not_enter_zai_preflight(self):
        source = SCRIPT.read_text()
        zai_preflight = source.split("# Z.ai side first.", 1)[1].split(
            '_ok "pre-flight: checking subscription quota"', 1
        )[0]
        assert '[ "$MODEL_ROUTE" = "bedrock" ]' not in zai_preflight

    def test_bedrock_quota_probe_uses_judge_model(self):
        source = SCRIPT.read_text()
        quota_preflight = source.split(
            '_ok "pre-flight: checking subscription quota"', 1
        )[1].split("set +e", 1)[0]
        assert '[ "$MODEL_ROUTE" = "bedrock" ]' in quota_preflight

    def test_installed_openhands_agents_receive_runtime_model_patch(self):
        source = (SCRIPTS_DIR.parent / "patches" / "apply.sh").read_text()
        assert '"agents/installed/openhands.py"' in source
        assert '"agents/installed/openhands_sdk.py"' in source
        assert 'runtime_model = self._get_env(\\"LLM_RUNTIME_MODEL\\")' in source

    def test_installed_egress_sidecar_receives_embedded_dns_patch(self):
        source = (SCRIPTS_DIR.parent / "patches" / "apply.sh").read_text()
        assert "harbor-docker-egress-control-sidecar/bin/network-policy" in source
        assert "anubis patch 5: Docker embedded DNS" in source
        assert 'internal && /^# ExtServers: \\[/ {' in source

    def test_installed_sdk_runner_receives_zero_cost_bedrock_readiness_gate(self):
        source = (SCRIPTS_DIR.parent / "patches" / "apply.sh").read_text()
        assert "anubis patch 6: zero-cost Bedrock DNS/TLS readiness" in source
        assert "socket.create_connection((_host, 443), timeout=10)" in source
        assert "Bedrock readiness check passed" in source

        runner = (
            SCRIPTS_DIR.parent
            / "src/harbor/agents/installed/openhands_sdk_runner.py"
        ).read_text()
        check = runner.index("check_bedrock_connectivity(model)")
        configure = runner.index("# Configure LLM")
        conversation = runner.index("conversation.send_message")
        assert check < configure < conversation

    def test_bedrock_route_scrubs_inherited_provider_credentials(self, creds):
        out = _norm(
            _run(
                creds,
                "-p",
                "T",
                "-m",
                "bedrock",
                bedrock_key=self.KEY,
                bedrock_arn=self.ARN,
            )
        )
        assert "env -u CLAUDE_CODE_OAUTH_TOKEN" in out
        assert "-u ANTHROPIC_BASE_URL" in out
        assert "-u ANTHROPIC_API_KEY" in out
        assert "-u ANTHROPIC_AUTH_TOKEN" in out
        assert "-u CLAUDE_CODE_USE_BEDROCK" in out
        assert "-u AWS_BEARER_TOKEN_BEDROCK" in out
        assert "-u AWS_REGION_NAME" in out
        assert "-u AWS_REGION" in out

    def test_missing_key_fails_before_harbor(self, creds):
        result = _invoke(creds, "-p", "T", "-m", "bedrock", bedrock_arn=self.ARN)
        out = result.stdout + result.stderr
        assert result.returncode == 5
        assert "needs ANUBIS_BEDROCK_API_KEY" in out
        assert "/usr/bin/true" not in out

    def test_missing_arn_fails_before_harbor(self, creds):
        result = _invoke(creds, "-p", "T", "-m", "bedrock", bedrock_key=self.KEY)
        out = result.stdout + result.stderr
        assert result.returncode == 5
        assert "needs ANUBIS_BEDROCK_MODEL_ARN" in out
        assert self.KEY not in out
        assert "/usr/bin/true" not in out

    def test_invalid_arn_is_rejected(self, creds):
        result = _invoke(
            creds,
            "-p",
            "T",
            "-m",
            "bedrock",
            bedrock_key=self.KEY,
            bedrock_arn="arn:aws:bedrock:ap-south-1:bad:model/nope",
        )
        assert result.returncode == 5
        assert "not a supported Bedrock" in (result.stdout + result.stderr)

    def test_region_mismatch_is_rejected(self, creds):
        result = _invoke(
            creds,
            "-p",
            "T",
            "-m",
            "bedrock",
            bedrock_key=self.KEY,
            bedrock_arn=self.ARN,
            bedrock_region="us-east-1",
        )
        assert result.returncode == 5
        assert "Bedrock region mismatch" in (result.stdout + result.stderr)

    def test_claude_code_agent_is_rejected(self, creds):
        result = _invoke(
            creds,
            "-p",
            "T",
            "-a",
            "claude-code",
            "-m",
            "bedrock",
            bedrock_key=self.KEY,
            bedrock_arn=self.ARN,
        )
        assert result.returncode == 2
        assert "supports only the openhands" in (result.stdout + result.stderr)

    def test_codex_judge_composes_with_bedrock(self, creds):
        out = _norm(
            _run(
                creds,
                "-p",
                "T",
                "-m",
                "bedrock",
                "--judge-with",
                bedrock_key=self.KEY,
                bedrock_arn=self.ARN,
            )
        )
        assert f"--ae LLM_RUNTIME_MODEL=bedrock/{self.ARN}" in out
        assert "--ve REWARDKIT_JUDGE=gpt-5.6-sol" in out
        assert "codex_oauth.launcher" in out
        assert "claude_oauth.launcher" not in out
        assert self.KEY not in out

    def test_dry_run_redacts_all_secret_sentinels(self, creds):
        out = _run(
            creds,
            "-p",
            "T",
            "-m",
            "bedrock",
            "--judge-with",
            bedrock_key=self.KEY,
            bedrock_arn=self.ARN,
            secret="claude-bridge-secret-sentinel",
        )
        assert self.KEY not in out
        assert "claude-bridge-secret-sentinel" not in out
        assert "OPENAI_API_KEY=REDACTED" in _norm(out)


class TestCodexJudgeRouting:
    """The Codex judge route, which is the harness default.

    A regression here is expensive in a specific way: the judge silently falls
    back to the Anthropic wire and every rubric score is produced by a different
    model than the one the run claims to have used.
    """

    def test_codex_is_the_default_judge_provider(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with"))
        assert "--ve REWARDKIT_JUDGE=gpt-5.6-sol" in out
        assert "claude-sonnet-4-6" not in out

    def test_codex_route_injects_both_openai_base_names(self, creds):
        """litellm reads OPENAI_API_BASE, the OpenAI SDK reads OPENAI_BASE_URL."""
        out = _norm(_run(creds, "-p", "T", "--judge-with"))
        assert "--ve OPENAI_API_BASE=http://" in out
        assert "--ve OPENAI_BASE_URL=http://" in out
        assert "--ve OPENAI_API_KEY=" in out

    def test_codex_bridge_host_is_allowed_in_separate_verifier(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with"))
        bridge_host = re.search(r"OPENAI_API_BASE=http://([^:]+):", out)
        assert bridge_host, out
        assert f"--allow-environment-host {bridge_host.group(1)}" in out

    def test_codex_launcher_checks_container_reachability_before_harbor(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with"))
        assert "codex_oauth.launcher --port" in out
        assert "--check-container" in out

    def test_codex_route_does_not_inject_anthropic_judge_vars(self, creds):
        """A stray ANTHROPIC_API_KEY in the verifier is a credential leak."""
        out = _norm(_run(creds, "-p", "T", "--judge-with"))
        assert "--ve ANTHROPIC_API_BASE=" not in out
        assert "--ve ANTHROPIC_API_KEY=" not in out

    def test_codex_launcher_nests_inside_the_claude_launcher(self, creds):
        out = _norm(_run(creds, "-p", "T", "--judge-with"))
        cc = out.index("claude_oauth.launcher")
        codex = out.index("codex_oauth.launcher")
        harbor = out.index("harbor run") if "harbor run" in out else len(out)
        assert cc < codex < harbor, out

    def test_codex_bridge_port_matches_the_judge_url(self, creds):
        """The verifier is told a URL; that bridge must listen on that port."""
        out = _norm(_run(creds, "-p", "T", "--judge-with"))
        port = re.search(r"codex_oauth\.launcher --port (\d+)", out)
        url = re.search(r"OPENAI_API_BASE=http://[^:]+:(\d+)", out)
        assert port and url, out
        assert port.group(1) == url.group(1)

    def test_codex_judge_model_is_overridable(self, creds):
        env_extra = {"ANUBIS_CODEX_JUDGE_MODEL": "gpt-5.5"}
        result = _invoke(creds, "-p", "T", "--judge-with")
        # sanity: default first
        assert "gpt-5.6-sol" in _norm(result.stdout + result.stderr)
        import os as _os
        import subprocess as _sp
        env = dict(_os.environ)
        env.update({
            "ANUBIS_CC_ACCOUNT_POOL": str(creds),
            "HARBOR_BIN": "/usr/bin/true",
            "PATH": f"{SCRIPTS_DIR / '.venv' / 'bin'}:{env.get('PATH', '')}",
            "ANUBIS_HOME": str(creds.parent / "anubis_home"),
            "HOME": str(creds.parent / "home"),
            "ANUBIS_CC_BRIDGE_SECRET": "test-secret",
            **env_extra,
        })
        out = _norm(_sp.run(["bash", str(SCRIPT), "--dry-run", "-p", "T", "--judge-with"],
                            capture_output=True, text=True, env=env, timeout=120).stdout)
        assert "--ve REWARDKIT_JUDGE=gpt-5.5" in out

    def test_codex_and_glm_compose_together(self, creds):
        """Agent on Z.ai, judge on Codex: three layers, no interference."""
        out = _norm(_run(creds, "-p", "T", "-m", "glm", "--judge-with",
                         zai_key="test.fakekey123"))
        assert "-m glm-5.3" in out
        assert "--ve REWARDKIT_JUDGE=gpt-5.6-sol" in out
        assert "env -u CLAUDE_CODE_OAUTH_TOKEN" in out
        assert "codex_oauth.launcher" in out

    def test_no_empty_argument_leaks_on_the_codex_route(self, creds):
        assert "''" not in _run(creds, "-p", "T", "--judge-with")


def test_delivery_root_is_sibling_of_selected_jobs_root():
    source = SCRIPT.read_text()
    assert '$(dirname "$_jobs_root")/Output_RFP' in source
    assert '--jobs "$_jobs_root" --out "$_rfp_root"' in source


def test_installed_openhands_agents_record_cache_write_usage() -> None:
    patches = (SCRIPTS_DIR.parent / "patches" / "apply.sh").read_text()

    assert "anubis patch 7: cache-write usage" in patches
    assert "total_cache_read_input_tokens" in patches
    assert "total_cache_creation_input_tokens" in patches
    assert "agents/installed/openhands_sdk_runner.py" in patches
    assert "agents/installed/openhands.py" in patches
    assert "sys.exit(9)" in patches
