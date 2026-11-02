#!/usr/bin/env bash
# patches/apply.sh — re-apply required patches to the installed harbor tool.
#
# Harbor is installed via `uv tool install harbor` and lives outside this
# repository, so its source is not tracked. Several of its files need small
# fixes for openhands-based smoke tests to complete without infrastructure
# errors. This script is invoked from scripts/anubis-run before every run so
# a fresh git clone + `uv tool install harbor` + `scripts/anubis-run ...`
# just works. Each patch is idempotent (checked via a unique sentinel) and
# aborts loudly if the pristine harbor source has drifted from what we
# know how to patch.
#
# Patches applied:
#
#   1. harbor/agents/installed/openhands.py
#      Pin the default `openhands-ai` install to 1.6.0. Versions >=1.7.0
#      silently removed `openhands/core/main.py`, which is what harbor's
#      version probe imports; the unpinned install picks up 1.11.x and
#      the trial dies during agent setup with ModuleNotFoundError.
#
#   2. harbor/verifier/verifier.py::_parse_reward_json
#      Tolerate string/None metadata fields (e.g. `zero_score_reason`)
#      written alongside the numeric reward by terminal-bench verifiers,
#      and strip them before returning so pydantic's typed VerifierResult
#      doesn't reject the dict. Without this a legitimate 0.0 reward with
#      a diagnostic message crashes the trial with VerifierOutputParseError.
#
#   3. harbor/agents/installed/openhands_sdk_runner.py
#      Forward the LLM retry/output/thinking/stream knobs that the installed
#      runner otherwise drops before constructing the SDK LLM.
#
#   4. harbor/agents/installed/{openhands,openhands_sdk}.py
#      Prefer LLM_RUNTIME_MODEL over the durable Harbor metadata label. This
#      lets Bedrock use a provider-qualified inference-profile ARN at runtime
#      while trajectory metadata remains the human-readable model name.
#
#   5. harbor/environments/docker/.../bin/network-policy
#      Permit Docker embedded DNS to reach its exact ExtServers upstreams.
#
#   6. harbor/agents/installed/openhands_sdk_runner.py
#      Verify Bedrock DNS and TLS from the actual task network namespace before
#      the first paid model request.
#
#   7. harbor/agents/installed/{openhands.py,openhands_sdk_runner.py}
#      Record the cache-read/cache-write split in trajectory final metrics.
#      Bedrock bills cache writes far above cache reads, so collapsing both
#      into total_cached_tokens makes trajectory costs understate real spend.
#
# Exit codes:
#   0  — all patches present (already applied or applied just now)
#   1  — harbor not installed / cannot be located
#   2  — a target file is missing from the harbor tree
#   3  — openhands.py has drifted from the known pristine form
#   4  — verifier.py has drifted from the known pristine form
#   5  — openhands_sdk_runner.py has drifted from the known pristine form
#   6  — an OpenHands runtime-model block has drifted
#   7  — the egress-sidecar DNS policy block has drifted
#   8  — the OpenHands SDK Bedrock readiness insertion point has drifted
#   9  — an OpenHands cache-usage metrics block has drifted

set -euo pipefail

_err() { printf '\033[31m[patches]\033[0m %s\n' "$*" >&2; }
_ok()  { printf '\033[32m[patches]\033[0m %s\n' "$*"; }

# --- locate harbor ---------------------------------------------------------
# Prefer importing it (works with any Python that has harbor on its path,
# including the caller's active env). Fall back to the canonical uv tool
# install layout, which is what `uv tool install harbor` produces.
HARBOR_DIR=""
if command -v python3 >/dev/null 2>&1; then
    HARBOR_DIR="$(python3 - <<'PY' 2>/dev/null || true
import importlib.util, os
spec = importlib.util.find_spec("harbor")
if spec and spec.origin:
    print(os.path.dirname(spec.origin))
PY
)"
fi
if [ -z "$HARBOR_DIR" ] || [ ! -d "$HARBOR_DIR" ]; then
    _cand="$(ls -d "$HOME/.local/share/uv/tools/harbor/lib/python"*/site-packages/harbor 2>/dev/null | head -n1 || true)"
    if [ -n "$_cand" ] && [ -d "$_cand" ]; then
        HARBOR_DIR="$_cand"
    else
        _err "harbor not found. Install it first: uv tool install harbor"
        exit 1
    fi
fi
_ok "harbor: $HARBOR_DIR"

# --- apply -----------------------------------------------------------------
# The patches are declared inside Python so the multi-line verifier
# replacement is unambiguous (no bash quoting hazards, no sed multiline
# heartburn). Python does the read / sentinel check / literal-replace /
# write, and exits non-zero with a specific code on drift.
HARBOR_DIR="$HARBOR_DIR" python3 <<'PY'
import os
import sys
from pathlib import Path

harbor = Path(os.environ["HARBOR_DIR"])

def load(rel: str, missing_code: int) -> tuple[Path, str]:
    p = harbor / rel
    if not p.exists():
        print(f"[patches] MISSING: {p}", file=sys.stderr)
        sys.exit(missing_code)
    return p, p.read_text()

# ---- 1. openhands.py: pin openhands-ai==1.6.0 -----------------------------
p1, src1 = load("agents/installed/openhands.py", 2)
sentinel1 = 'install_cmd = "uv pip install openhands-ai==1.6.0"'
original1 = 'install_cmd = "uv pip install openhands-ai"'
if sentinel1 in src1:
    print("[patches] openhands.py: already patched")
elif original1 in src1:
    p1.write_text(src1.replace(original1, sentinel1, 1))
    print("[patches] openhands.py: patched (pinned openhands-ai==1.6.0)")
else:
    print(
        "[patches] openhands.py: pristine line not found — harbor upstream "
        "has changed the install_cmd default. Refusing to guess.",
        file=sys.stderr,
    )
    print(f"[patches]   Expected to find: {original1}", file=sys.stderr)
    sys.exit(3)

# ---- 2. verifier.py: tolerate string metadata in reward.json --------------
p2, src2 = load("verifier/verifier.py", 2)
sentinel2 = "Tolerate string/None metadata fields"
if sentinel2 in src2:
    print("[patches] verifier.py: already patched")
else:
    original2 = (
        "        values = rewards.values() if isinstance(rewards, dict) else [rewards]\n"
        "        for value in values:\n"
        "            if not isinstance(value, (int, float)):\n"
        "                raise VerifierOutputParseError(\n"
        "                    f\"Non-numeric reward {value!r} in JSON file {\n"
        "                        self.trial_paths.reward_json_path\n"
        "                    }\"\n"
        "                )\n"
        "            if isinstance(value, float) and not math.isfinite(value):\n"
        "                raise VerifierOutputParseError(\n"
        "                    f\"Non-finite reward {value!r} in JSON file {\n"
        "                        self.trial_paths.reward_json_path\n"
        "                    }\"\n"
        "                )\n"
        "        return rewards\n"
    )
    replacement2 = (
        "        values = rewards.values() if isinstance(rewards, dict) else [rewards]\n"
        "        has_numeric = False\n"
        "        for value in values:\n"
        "            if not isinstance(value, (int, float)):\n"
        "                # Tolerate string/None metadata fields (e.g., zero_score_reason)\n"
        "                # written alongside the numeric reward by terminal-bench verifiers.\n"
        "                continue\n"
        "            has_numeric = True\n"
        "            if isinstance(value, float) and not math.isfinite(value):\n"
        "                raise VerifierOutputParseError(\n"
        "                    f\"Non-finite reward {value!r} in JSON file {\n"
        "                        self.trial_paths.reward_json_path\n"
        "                    }\"\n"
        "                )\n"
        "        if not has_numeric:\n"
        "            raise VerifierOutputParseError(\n"
        "                f\"No numeric reward found in JSON file {\n"
        "                    self.trial_paths.reward_json_path\n"
        "                }\"\n"
        "            )\n"
        "        # Strip non-numeric metadata fields before returning; VerifierResult.rewards\n"
        "        # is typed dict[str, float | int] and pydantic rejects string values.\n"
        "        if isinstance(rewards, dict):\n"
        "            return {k: v for k, v in rewards.items() if isinstance(v, (int, float))}\n"
        "        return rewards\n"
    )
    if original2 not in src2:
        print(
            "[patches] verifier.py: pristine _parse_reward_json body not found — "
            "harbor upstream has changed the verifier. Refusing to guess.",
            file=sys.stderr,
        )
        sys.exit(4)
    p2.write_text(src2.replace(original2, replacement2, 1))
    print("[patches] verifier.py: patched (tolerates non-numeric metadata fields)")

# ---- 3. openhands_sdk_runner.py: forward dropped LLM knobs ----------------
p3, src3 = load("agents/installed/openhands_sdk_runner.py", 2)
sentinel3 = "anubis patch 3"
if sentinel3 in src3:
    print("[patches] openhands_sdk_runner.py: already patched")
else:
    original3 = (
        '    temperature_raw = os.environ.get("LLM_TEMPERATURE")\n'
        "    if temperature_raw:\n"
        '        llm_kwargs["temperature"] = float(temperature_raw)\n'
        "    llm = LLM(**llm_kwargs)\n"
    )
    replacement3 = (
        '    temperature_raw = os.environ.get("LLM_TEMPERATURE")\n'
        "    if temperature_raw:\n"
        '        llm_kwargs["temperature"] = float(temperature_raw)\n'
        "    # anubis patch 3: this runner only ever forwarded model/api_key/base_url/\n"
        "    # temperature, so every other LLM_* the wrapper injects was silently\n"
        "    # dropped and the SDK defaults applied (num_retries=5, stream=False,\n"
        "    # extended_thinking_budget=200000). stream=True is the load-bearing one:\n"
        "    # the OAuth bridge has a keepalive streaming path, while non-streaming\n"
        "    # Opus turns get cut with httpx.RemoteProtocolError (connection closed,\n"
        "    # no response). Set LLM_STREAM=0 to fall back to non-streaming.\n"
        '    if os.environ.get("LLM_STREAM", "1") == "1":\n'
        '        llm_kwargs["stream"] = True\n'
        "    for _env, _key in (\n"
        '        ("LLM_NUM_RETRIES", "num_retries"),\n'
        '        ("LLM_MAX_OUTPUT_TOKENS", "max_output_tokens"),\n'
        '        ("LLM_EXTENDED_THINKING_BUDGET", "extended_thinking_budget"),\n'
        "    ):\n"
        "        _raw = os.environ.get(_env)\n"
        "        if _raw:\n"
        "            llm_kwargs[_key] = int(_raw)\n"
        "    llm = LLM(**llm_kwargs)\n"
    )
    original3b = (
        '    max_iter_raw = os.environ.get("MAX_ITERATIONS")\n'
        "    if max_iter_raw:\n"
        '        conv_kwargs["max_iteration_per_run"] = int(max_iter_raw)\n'
        '        logger.debug(f"Max iterations per run: {max_iter_raw}")\n'
        "    conversation = Conversation(**conv_kwargs)\n"
    )
    replacement3b = (
        '    max_iter_raw = os.environ.get("MAX_ITERATIONS")\n'
        "    if max_iter_raw:\n"
        '        conv_kwargs["max_iteration_per_run"] = int(max_iter_raw)\n'
        '        logger.debug(f"Max iterations per run: {max_iter_raw}")\n'
        "    # anubis patch 3 (cont.): LLM.stream is silently discarded unless an\n"
        "    # on_token callback reaches llm.completion (sdk/llm/llm.py: 'Streaming\n"
        "    # requested without an on_token callback'). Conversation.token_callbacks\n"
        "    # is the only public route: it becomes _on_token -> agent.step(on_token=)\n"
        "    # -> StreamContext.token_callback -> llm.completion(on_token=). Verified:\n"
        "    # without this the wire body carries stream=None, with it stream=True.\n"
        "    # Non-streaming matters because a sealed task proxies all container TCP\n"
        "    # through gost, which drops a connection that sits silent for minutes\n"
        "    # while Opus thinks -- surfacing as RemoteProtocolError/ApiOverloadedError.\n"
        '    if llm_kwargs.get("stream"):\n'
        '        conv_kwargs["token_callbacks"] = [lambda _chunk: None]\n'
        "    conversation = Conversation(**conv_kwargs)\n"
    )
    if original3b not in src3:
        print(
            "[patches] openhands_sdk_runner.py: pristine Conversation() block not "
            "found — harbor upstream has changed the SDK runner. Refusing to guess.",
            file=sys.stderr,
        )
        sys.exit(5)
    if original3 not in src3:
        print(
            "[patches] openhands_sdk_runner.py: pristine llm_kwargs block not "
            "found — harbor upstream has changed the SDK runner. Refusing to guess.",
            file=sys.stderr,
        )
        sys.exit(5)
    src3 = src3.replace(original3, replacement3, 1)
    src3 = src3.replace(original3b, replacement3b, 1)
    p3.write_text(src3)
    print("[patches] openhands_sdk_runner.py: patched (forwards stream + LLM_* knobs)")

# ---- 4. OpenHands agents: separate runtime model from metadata label -------
runtime_patches = (
    (
        "agents/installed/openhands.py",
        "        # Set model name\n"
        "        if self.model_name:\n"
        "            env[\"LLM_MODEL\"] = self.model_name\n"
        "        elif llm_model := self._get_env(\"LLM_MODEL\"):\n",
        "        # anubis patch 4: keep the durable metadata label separate from a\n"
        "        # provider-specific runtime identifier such as a Bedrock profile ARN.\n"
        "        runtime_model = self._get_env(\"LLM_RUNTIME_MODEL\")\n"
        "        if runtime_model:\n"
        "            env[\"LLM_MODEL\"] = runtime_model\n"
        "        elif self.model_name:\n"
        "            env[\"LLM_MODEL\"] = self.model_name\n"
        "        elif llm_model := self._get_env(\"LLM_MODEL\"):\n",
    ),
    (
        "agents/installed/openhands_sdk.py",
        "        # Set model name\n"
        "        if self.model_name:\n"
        "            env[\"LLM_MODEL\"] = self.model_name\n"
        "        elif (llm_model := self._get_env(\"LLM_MODEL\")) is not None:\n",
        "        # anubis patch 4: keep the durable metadata label separate from a\n"
        "        # provider-specific runtime identifier such as a Bedrock profile ARN.\n"
        "        runtime_model = self._get_env(\"LLM_RUNTIME_MODEL\")\n"
        "        if runtime_model:\n"
        "            env[\"LLM_MODEL\"] = runtime_model\n"
        "        elif self.model_name:\n"
        "            env[\"LLM_MODEL\"] = self.model_name\n"
        "        elif (llm_model := self._get_env(\"LLM_MODEL\")) is not None:\n",
    ),
)
for rel, original, replacement in runtime_patches:
    path, source = load(rel, 2)
    if "anubis patch 4" in source:
        print(f"[patches] {path.name}: runtime model already patched")
    elif original in source:
        path.write_text(source.replace(original, replacement, 1))
        print(f"[patches] {path.name}: patched (runtime model override)")
    else:
        print(
            f"[patches] {path.name}: model-selection block has drifted. Refusing to guess.",
            file=sys.stderr,
        )
        sys.exit(6)

# ---- 5. egress sidecar: permit Docker embedded DNS upstreams ---------------
p5, src5 = load(
    "environments/docker/harbor-docker-egress-control-sidecar/bin/network-policy", 2
)
sentinel5 = "anubis patch 5: Docker embedded DNS"
if sentinel5 in src5:
    print("[patches] network-policy: embedded DNS already patched")
else:
    original5 = r'''# Docker DNATs queries to the compose gateway:53 onto 127.0.0.11, so
# `fib daddr type local` (re-evaluated after DNAT) already allows resolver
# traffic. Podman aardvark-dns / pasta listen on the network gateway
# (e.g. 10.89.x.1) with no such DNAT, and the filter chain would reject
# UDP/TCP 53 (`meta l4proto != tcp reject`). Permit DNS only to nameservers
# listed in resolv.conf — the same trust boundary Docker's embedded resolver
# has. Hostname allowlisting still happens in gost via SNI.
nft_dns_rules() {
  action="$1"
  awk -v action="$action" '
    /^nameserver[[:space:]]+/ {
      ns = $2
      sub(/%.*/, "", ns)
      if (ns ~ /^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$/) {
        printf "    ip daddr %s udp dport 53 %s\n", ns, action
        printf "    ip daddr %s tcp dport 53 %s\n", ns, action
      } else if (ns ~ /:/) {
        printf "    ip6 daddr %s udp dport 53 %s\n", ns, action
        printf "    ip6 daddr %s tcp dport 53 %s\n", ns, action
      }
    }
  ' /etc/resolv.conf
}
'''
    replacement5 = r'''# anubis patch 5: Docker embedded DNS forwards through upstream servers that
# appear only in an `ExtServers` resolv.conf comment on user-defined networks.
# Permit those exact servers when the configured resolver is loopback/internal.
nft_dns_rules() {
  action="$1"
  awk -v action="$action" '
    function emit(ns) {
      sub(/%.*/, "", ns)
      if (!ns || seen[ns]++) return
      if (ns ~ /^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$/) {
        printf "    ip daddr %s udp dport 53 %s\n", ns, action
        printf "    ip daddr %s tcp dport 53 %s\n", ns, action
      } else if (ns ~ /:/) {
        printf "    ip6 daddr %s udp dport 53 %s\n", ns, action
        printf "    ip6 daddr %s tcp dport 53 %s\n", ns, action
      }
    }
    /^nameserver[[:space:]]+/ {
      ns = $2
      emit(ns)
      if (ns ~ /^127\./ || ns == "::1") internal = 1
    }
    internal && /^# ExtServers: \[/ {
      line = $0
      sub(/^# ExtServers: \[/, "", line)
      sub(/\].*$/, "", line)
      count = split(line, servers, /[[:space:]]+/)
      for (i = 1; i <= count; i++) emit(servers[i])
    }
  ' /etc/resolv.conf
}
'''
    if original5 not in src5:
        print(
            "[patches] network-policy: DNS policy block has drifted. Refusing to guess.",
            file=sys.stderr,
        )
        sys.exit(7)
    p5.write_text(src5.replace(original5, replacement5, 1))
    print("[patches] network-policy: patched (Docker embedded DNS upstreams)")

# ---- 6. OpenHands SDK runner: zero-cost Bedrock network readiness gate ------
p6, src6 = load("agents/installed/openhands_sdk_runner.py", 2)
sentinel6 = "anubis patch 6: zero-cost Bedrock DNS/TLS readiness"
if sentinel6 in src6:
    print("[patches] openhands_sdk_runner.py: Bedrock readiness already patched")
else:
    original6 = "    # Configure LLM\n"
    replacement6 = '''    # anubis patch 6: zero-cost Bedrock DNS/TLS readiness. This runs inside
    # the task container's real egress-controlled network namespace and must
    # succeed before Conversation can issue the first paid model request.
    if model.startswith("bedrock/arn:"):
        import socket
        import ssl

        _arn_parts = model.removeprefix("bedrock/").split(":", 5)
        if len(_arn_parts) != 6 or not _arn_parts[3]:
            raise ValueError("Bedrock runtime model has no ARN region")
        _region = os.environ.get("AWS_REGION_NAME") or os.environ.get("AWS_REGION")
        if _region and _region != _arn_parts[3]:
            raise ValueError("Bedrock runtime model region does not match AWS region")
        _host = f"bedrock-runtime.{_region or _arn_parts[3]}.amazonaws.com"
        try:
            with socket.create_connection((_host, 443), timeout=10) as _tcp:
                with ssl.create_default_context().wrap_socket(
                    _tcp, server_hostname=_host
                ):
                    pass
        except OSError as exc:
            raise RuntimeError(
                f"Bedrock readiness check failed for {_host}: {exc}"
            ) from exc
        print(f"Bedrock readiness check passed: {_host}")

    # Configure LLM
'''
    if src6.count(original6) != 1:
        print(
            "[patches] openhands_sdk_runner.py: Bedrock readiness insertion point "
            "has drifted. Refusing to guess.",
            file=sys.stderr,
        )
        sys.exit(8)
    p6.write_text(src6.replace(original6, replacement6, 1))
    print("[patches] openhands_sdk_runner.py: patched (Bedrock readiness gate)")

# ---- 7. OpenHands agents: persist the cache-read/cache-write split ----------
CACHE_ALIASES = (
    "cache_write_tokens",
    "cache_creation_tokens",
    "cache_creation_input_tokens",
    "cache_write_input_tokens",
)

sentinel7 = "anubis patch 7: cache-write usage"


def patch7(rel: str, edits: list[tuple[str, str]], label: str) -> None:
    path, src = load(rel, 2)
    if sentinel7 in src:
        print(f"[patches] {rel}: cache-write usage already patched")
        return
    for original, replacement in edits:
        if src.count(original) != 1:
            print(
                f"[patches] {rel}: cache-usage insertion point has drifted. "
                "Refusing to guess.",
                file=sys.stderr,
            )
            sys.exit(9)
        src = src.replace(original, replacement, 1)
    path.write_text(src)
    print(f"[patches] {rel}: patched ({label})")


_helper7 = """def _anubis_cache_write_tokens(usage):
    # anubis patch 7: cache-write usage. Bedrock bills cache writes well above
    # cache reads, and the counter name moves between OpenHands releases.
    getter = usage.get if hasattr(usage, "get") else lambda k: getattr(usage, k, None)
    for key in %r:
        value = getter(key)
        if isinstance(value, int):
            return value
    return 0


""" % (CACHE_ALIASES,)

patch7(
    "agents/installed/openhands_sdk_runner.py",
    [
        ("def build_trajectory(\n", _helper7 + "def build_trajectory(\n"),
        (
            '        "cached_tokens": token_usage.cache_read_tokens if token_usage else 0,\n',
            '        "cached_tokens": token_usage.cache_read_tokens if token_usage else 0,\n'
            '        "cache_write_tokens": _anubis_cache_write_tokens(token_usage),\n',
        ),
        (
            '            "total_cached_tokens": llm_metrics.get("cached_tokens", 0),\n',
            '            "total_cached_tokens": llm_metrics.get("cached_tokens", 0),\n'
            '            "extra": {\n'
            '                "total_cache_read_input_tokens": llm_metrics.get(\n'
            '                    "cached_tokens", 0\n'
            '                ),\n'
            '                "total_cache_creation_input_tokens": llm_metrics.get(\n'
            '                    "cache_write_tokens", 0\n'
            '                ),\n'
            '            },\n',
        ),
    ],
    "cache-write usage",
)

patch7(
    "agents/installed/openhands.py",
    [
        ("class OpenHands(BaseInstalledAgent):\n", _helper7 + "class OpenHands(BaseInstalledAgent):\n"),
        (
            '                total_cached_tokens = accumulated_usage.get("cache_read_tokens", 0)\n',
            '                total_cached_tokens = accumulated_usage.get("cache_read_tokens", 0)\n'
            '                total_cache_write_tokens = _anubis_cache_write_tokens(\n'
            '                    accumulated_usage\n'
            '                )\n',
        ),
        (
            "                    total_cost_usd=total_cost_usd if total_cost_usd > 0 else None,\n"
            "                )\n"
            "                break\n",
            "                    total_cost_usd=total_cost_usd if total_cost_usd > 0 else None,\n"
            "                    extra={\n"
            '                        "total_cache_read_input_tokens": total_cached_tokens,\n'
            '                        "total_cache_creation_input_tokens": (\n'
            "                            total_cache_write_tokens\n"
            "                        ),\n"
            "                    }\n"
            "                    if (total_cached_tokens > 0)\n"
            "                    or (total_cache_write_tokens > 0)\n"
            "                    else None,\n"
            "                )\n"
            "                break\n",
        ),
    ],
    "cache-write usage",
)

print("[patches] all patches applied")
PY
