#!/usr/bin/env bash
# patches/apply.sh — re-apply required patches to the installed harbor tool.
#
# Harbor is installed via `uv tool install harbor` and lives outside this
# repository, so its source is not tracked. Two of its files need small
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
# Exit codes:
#   0  — all patches present (already applied or applied just now)
#   1  — harbor not installed / cannot be located
#   2  — a target file is missing from the harbor tree
#   3  — openhands.py has drifted from the known pristine form
#   4  — verifier.py has drifted from the known pristine form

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

print("[patches] all patches applied")
PY
