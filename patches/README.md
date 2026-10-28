# patches/

Runtime patches for the installed `harbor` tool.

Harbor is installed via `uv tool install harbor` and lives outside this
repository, so its source is not tracked here and any fixes we need in it
would otherwise be lost on every reinstall / upgrade. `apply.sh` re-applies
them idempotently at the start of every `scripts/anubis-run` invocation, so a
fresh clone + `uv tool install harbor` + `scripts/anubis-run <task>` just
works.

## What gets patched, and why

1. **`harbor/agents/installed/openhands.py`** — pin the default install to
   `openhands-ai==1.6.0`.

   Versions `>=1.7.0` silently removed `openhands/core/main.py`, which is
   what harbor's version probe imports right after installing the package.
   The unpinned default (`uv pip install openhands-ai`) resolves to the
   latest, and the trial dies during agent setup with
   `ModuleNotFoundError: No module named 'openhands.core'`. `1.6.0` is the
   last PyPI release that still ships `openhands/core/main.py`.

2. **`harbor/verifier/verifier.py::_parse_reward_json`** — tolerate
   string/None metadata alongside the numeric reward.

   Terminal-bench verifiers write `reward.json` like
   `{"reward": 0.0, "zero_score_reason": "..."}`. Harbor's parser rejects
   any non-numeric value in the dict, so a legitimate zero score with a
   diagnostic message crashes the trial with
   `VerifierOutputParseError: Non-numeric reward '...'`. The patch skips
   non-numeric fields when scanning, still requires at least one numeric
   value to be present, and strips the metadata before returning so
   pydantic's typed `VerifierResult` doesn't reject the dict either.

3. **`harbor/agents/installed/openhands_sdk_runner.py`** — forward the
   configured LLM stream, retry, output-token, and thinking-budget settings
   into the OpenHands SDK runtime.

4. **OpenHands agent model selection** — prefer `LLM_RUNTIME_MODEL` over the
   Harbor model label in both installed OpenHands agents. Bedrock needs the
   provider-qualified inference-profile ARN at runtime, while Harbor should
   continue recording the durable `glm-5.3` metadata label.

## How it stays safe

All patches are gated:

- **Idempotency**: each patch looks for a unique sentinel (the pinned
  version literal or a unique patch comment).
  If already present, the patch is skipped.
- **Drift detection**: if the sentinel is absent AND the pristine block we
  know how to replace is also absent, the script exits non-zero with a
  distinct code and prints exactly what it was looking for. It never
  guesses or partially applies.

## Manual invocation

```bash
patches/apply.sh
```

Exit codes:

| Code | Meaning |
|------|---------|
| 0 | All patches present (already applied or applied just now) |
| 1 | Harbor not installed / cannot be located |
| 2 | A target file is missing from the harbor tree |
| 3 | `openhands.py` has drifted from the known pristine form |
| 4 | `verifier.py` has drifted from the known pristine form |
| 5 | `openhands_sdk_runner.py` has drifted from the known pristine form |
| 6 | An OpenHands runtime-model block has drifted |

## When these can go away

- Patch 1 disappears the day harbor either pins `openhands-ai` itself or
  the upstream OpenHands Python package (`>=1.7.0`) restores
  `openhands/core/main.py`.
- Patch 2 disappears the day harbor's `_parse_reward_json` accepts
  string/None metadata fields upstream.
- Patch 3 disappears when Harbor forwards these SDK LLM settings upstream.
- Patch 4 disappears when Harbor supports a separate runtime model identifier
  and durable trajectory metadata label upstream.

Delete the corresponding block from `apply.sh` when either lands.
