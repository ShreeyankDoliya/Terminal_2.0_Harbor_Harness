"""Tests for the Codex/OpenAI judge path in judge_trajectory.py and finalize_outputs.sh.

The judge provider is invisible in a successful run: report.json looks the same
either way. These pin the parts that would otherwise fail silently -- the usage
key mapping (which feeds billing), the credential selection (which decides which
bridge is called), and the finalize dispatch (which picks the launcher).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
FINALIZE = SCRIPTS_DIR / "finalize_outputs.sh"
VENV_PY = SCRIPTS_DIR / ".venv" / "bin" / "python3"

sys.path.insert(0, str(SCRIPTS_DIR))
import judge_trajectory as jt  # noqa: E402
from codex_oauth import launcher  # noqa: E402


class TestCodexBridgeContainerRouting:
    def test_explicit_host_override_wins(self, monkeypatch):
        monkeypatch.setenv(launcher.ENV_HOST_ALIAS, "10.1.2.3")
        assert launcher.default_container_host() == "10.1.2.3"

    def test_docker_desktop_alias_is_used_when_it_resolves(self, monkeypatch):
        monkeypatch.delenv(launcher.ENV_HOST_ALIAS, raising=False)
        monkeypatch.setattr(launcher.platform, "system", lambda: "Darwin")
        monkeypatch.setattr(launcher, "_container_resolves", lambda host: True)
        assert launcher.default_container_host() == launcher.DESKTOP_HOST_ALIAS

    def test_docker_desktop_proxy_is_used_when_alias_does_not_resolve(
        self, monkeypatch
    ):
        monkeypatch.delenv(launcher.ENV_HOST_ALIAS, raising=False)
        monkeypatch.setattr(launcher.platform, "system", lambda: "Darwin")
        monkeypatch.setattr(launcher, "_container_resolves", lambda host: False)
        assert launcher.default_container_host() == launcher.DESKTOP_HOST_PROXY

    def test_proxy_route_binds_all_interfaces(self, monkeypatch):
        monkeypatch.delenv(launcher.ENV_BIND, raising=False)
        monkeypatch.setattr(launcher.platform, "system", lambda: "Darwin")
        assert launcher.default_bind_host(launcher.DESKTOP_HOST_PROXY) == "0.0.0.0"

    def test_desktop_alias_keeps_loopback_binding(self, monkeypatch):
        monkeypatch.delenv(launcher.ENV_BIND, raising=False)
        monkeypatch.setattr(launcher.platform, "system", lambda: "Darwin")
        assert launcher.default_bind_host(launcher.DESKTOP_HOST_ALIAS) == "127.0.0.1"

    def test_bridge_checks_container_health_when_requested(self, monkeypatch):
        checked = []
        bridge = launcher.CodexBridge(
            port=12345,
            host="127.0.0.1",
            container_host="bridge.test",
            bridge_secret="secret",
            check_container=True,
        )
        monkeypatch.setattr(bridge, "preflight", lambda: None)
        monkeypatch.setattr(bridge, "_await_health", lambda: None)
        monkeypatch.setattr(
            launcher, "_check_container_health", lambda url: checked.append(url)
        )

        class Process:
            def poll(self):
                return 0

        monkeypatch.setattr(launcher.subprocess, "Popen", lambda *a, **k: Process())
        bridge.start()
        assert checked == ["http://bridge.test:12345/healthz"]


class TestOpenAIUsageMapping:
    """build_trajectory_usage reads Anthropic key names only.

    Emitting OpenAI's own names would produce a judge line of nulls in the usage
    record -- no exception, just missing billing data.
    """

    def test_maps_openai_names_onto_anthropic_names(self):
        got = jt._openai_usage_to_anthropic(
            {"prompt_tokens": 1200, "completion_tokens": 340}
        )
        assert got["input_tokens"] == 1200
        assert got["output_tokens"] == 340

    def test_cached_tokens_map_to_cache_read(self):
        got = jt._openai_usage_to_anthropic(
            {"prompt_tokens": 900, "completion_tokens": 10,
             "prompt_tokens_details": {"cached_tokens": 512}}
        )
        assert got["cache_read_input_tokens"] == 512

    def test_cache_creation_is_zero_not_invented(self):
        """OpenAI has no cache-write counter; the slot must be 0, not guessed."""
        got = jt._openai_usage_to_anthropic({"prompt_tokens": 5, "completion_tokens": 5})
        assert got["cache_creation_input_tokens"] == 0

    def test_missing_and_malformed_usage_are_safe(self):
        assert jt._openai_usage_to_anthropic({}) == {
            "input_tokens": 0, "output_tokens": 0,
            "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
        }
        assert jt._openai_usage_to_anthropic(cast(dict, None)) == {}


class TestBlocksToText:
    def test_plain_string_passes_through(self):
        assert jt._blocks_to_text("hello") == "hello"

    def test_text_blocks_are_concatenated(self):
        blocks = [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]
        assert jt._blocks_to_text(blocks) == "a\nb"

    def test_non_text_blocks_are_skipped_not_stringified(self):
        """A repr of an image block is noise to a judge, not evidence."""
        blocks = [
            {"type": "text", "text": "keep"},
            {"type": "image", "source": {"data": "BASE64PAYLOAD"}},
        ]
        out = jt._blocks_to_text(blocks)
        assert out == "keep"
        assert "BASE64PAYLOAD" not in out

    def test_cache_control_blocks_still_yield_their_text(self):
        blocks = [{"type": "text", "text": "x", "cache_control": {"type": "ephemeral"}}]
        assert jt._blocks_to_text(blocks) == "x"


class TestProviderDispatch:
    def test_openai_provider_routes_to_the_openai_transport(self, monkeypatch):
        called = {}

        def fake(system, user, model, base_url, api_key, max_retries=3):
            called["hit"] = (model, base_url)
            return "ok", {}

        monkeypatch.setattr(jt, "_call_judge_openai", fake)
        text, _ = jt.call_judge_api(
            "sys", "usr", "gpt-5.6-sol", "http://x", "k", provider="openai"
        )
        assert text == "ok"
        assert called["hit"] == ("gpt-5.6-sol", "http://x")

    def test_anthropic_is_the_default_and_does_not_use_the_openai_transport(
        self, monkeypatch
    ):
        monkeypatch.setattr(
            jt, "_call_judge_openai",
            lambda *a, **k: pytest.fail("anthropic path must not call the openai transport"),
        )
        # No network: a connection failure proves it took the Anthropic branch.
        with pytest.raises(RuntimeError):
            jt.call_judge_api("s", "u", "claude-sonnet-4-6",
                              "http://127.0.0.1:1", "k", max_retries=1)


@pytest.mark.skipif(not VENV_PY.exists(), reason="needs scripts/.venv")
class TestCredentialSelection:
    """An openai run must never pick up a Claude bridge URL: it would 404 on
    /v1/chat/completions only after a full transcript had been built."""

    def _run(self, *args, env_extra=None):
        env = dict(os.environ)
        for v in ("OPENAI_BASE_URL", "OPENAI_API_KEY",
                  "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY",
                  "ANUBIS_JUDGE_PROVIDER"):
            env.pop(v, None)
        env.update(env_extra or {})
        return subprocess.run(
            [str(VENV_PY), str(SCRIPTS_DIR / "judge_trajectory.py"), *args, "/tmp"],
            capture_output=True, text=True, env=env, timeout=60,
        )

    def test_openai_provider_demands_openai_vars(self):
        r = self._run("--provider", "openai")
        assert r.returncode == 2
        assert "OPENAI_BASE_URL" in (r.stdout + r.stderr)

    def test_codex_is_accepted_as_an_alias(self):
        """The reference implementation argparse-errored on its own env default."""
        r = self._run("--provider", "codex")
        assert r.returncode == 2
        assert "OPENAI_BASE_URL" in (r.stdout + r.stderr)

    def test_anthropic_provider_demands_anthropic_vars(self):
        r = self._run("--provider", "anthropic")
        assert r.returncode == 2
        assert "ANTHROPIC_BASE_URL" in (r.stdout + r.stderr)


class TestFinalizeDispatch:
    def _run(self, *args, env_extra=None):
        env = dict(os.environ)
        env.pop("ANUBIS_JUDGE_PROVIDER", None)
        env.update(env_extra or {})
        return subprocess.run(
            ["bash", str(FINALIZE), *args],
            capture_output=True, text=True, env=env, timeout=120,
        )

    def test_unknown_provider_is_refused(self, tmp_path):
        r = self._run("--judge-provider", "bogus", str(tmp_path))
        assert r.returncode == 3
        assert "unknown --judge-provider" in (r.stdout + r.stderr)

    def test_codex_is_the_default(self, tmp_path):
        out = self._run(str(tmp_path)).stdout
        assert "gpt-5.6-sol via codex" in out
        assert "codex_oauth.launcher" in out

    def test_anthropic_rollback_selects_the_claude_launcher(self, tmp_path):
        out = self._run("--judge-provider", "anthropic", str(tmp_path)).stdout
        assert "claude-sonnet-4-6 via anthropic" in out
        assert "claude_oauth.launcher" in out

    def test_explicit_anthropic_is_not_overridden_by_the_environment(self, tmp_path):
        """The reference conflated 'default' with 'explicitly passed', so
        subscription.env silently won over the flag."""
        out = self._run("--judge-provider", "anthropic", str(tmp_path),
                        env_extra={"ANUBIS_JUDGE_PROVIDER": "codex"}).stdout
        assert "via anthropic" in out
