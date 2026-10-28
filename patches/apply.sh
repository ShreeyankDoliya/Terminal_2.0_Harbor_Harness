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
# Exit codes:
#   0  — all patches present (already applied or applied just now)
#   1  — harbor not installed / cannot be located
#   2  — a target file is missing from the harbor tree
#   3  — openhands.py has drifted from the known pristine form
#   4  — verifier.py has drifted from the known pristine form
#   5  — openhands_sdk_runner.py has drifted from the known pristine form
#   6  — an OpenHands runtime-model block has drifted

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

print("[patches] all patches applied")
PY
