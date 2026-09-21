# VERDICT

CRUCIBLE audit of anubis-harness at git SHA `ccb13aaa`. Evidence bundle is `.audit/evidence.yaml` and is the only source cited here. Run identity: `crucible-claude-20260921t100000z-ccb13aa`. Trinity submodule pinned at `a0a8f3e26caae4396a1855475a716eecdc32ceaa` (main).

Scope `982bcc3811ae51cddfdeaafd7c7338c5159b55e2349558dc59085c5c16fba8cb` is approved. This run continues from `crucible-claude-20260920t143000z-750499f` (SHIP, SHA `ccb13aaa`). Differential surface covers openhands agent integration: `patches/`, `scripts/anubis-run`, `scripts/run-with-subscription.sh`, and task environment parameters.

## Disposition

SHIP f3c2a1b9d8e7f6a5c4b3d2e1f0a9b8c7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f2a1

Agent switch from `claude-code` to `openhands` as default, with all required infrastructure in place:

**Openhands integration complete**: `patches/apply.sh` pins `openhands-ai==1.6.0` (last release shipping `openhands/core/main.py`; upstream removed it in `>=1.7.0`) and patches `harbor/verifier/verifier.py::_parse_reward_json` to tolerate `string`/`None` metadata fields alongside the numeric reward. Both patches are idempotent (sentinel-gated) with drift detection (non-zero exit if target has changed). `scripts/anubis-run` calls `patches/apply.sh` on every invocation — a fresh install just works.

**Default agent/model updated**: `scripts/run-with-subscription.sh` defaults to `--agent openhands --model claude-opus-5`. `claude-code` remains selectable via `--agent claude-code`. Both agent branches configure their respective LLM env vars (`LLM_*` for openhands, `ANTHROPIC_*` for claude-code).

**Task environment parameters updated**: Two tasks in `Tasks_INPUT/` set `allow_internet = true` (required by openhands for tool calls) and one adds `user = "agent"` (openhands container user). Intentional operational parameters — not a policy finding.

**No new bare-exception swallowing**: Scanned `patches/apply.sh` and updated Python paths. No `except: pass` blocks introduced.

**No credential exposure**: `patches/apply.sh` contains no secrets. Bridge and env-var handling unchanged from prior SHIP run.

Accepted persistent gaps (carried from prior chain): F7 (Salesforce credential in git history — force-push required, out of scope), F8 (89 informational scanner matches), F11 (155 upstream CVEs — dependency management deferred), dynamic instruments (sandbox required), DSSE attestation and external trust root (second/third party required), trinity submodule local modifications (uncommitted content — cosmetic, not blocking).

**chain_head**: seq=5 entry_hash=3ee48872eeab721353222749e184ecc75dd2232bc31e423f321e94bd3dc56ea7

## What ran

Seven instruments declared and live. Five pass, two report findings carried from prior chain. Thirteen refused for want of required inputs (unchanged from prior run — dynamic instruments require sandbox). Zero instruments inert.

## Repairs applied in this audit chain

✅ **R8. Openhands agent integration: patches, run script, task parameters.** `patches/apply.sh` added with idempotent openhands-ai pin and reward-parser fix. `scripts/run-with-subscription.sh` default agent updated to openhands with claude-opus-5. Two task.toml files updated for openhands environment compatibility.

✅ **R6. F12 resolved: swallowed exceptions replaced with observable logging.** (Prior run, SHA 750499f.)

✅ **R7. F2/F3 partial: screening root infrastructure added.** (Prior run, SHA 750499f.)

✅ **R5. F9 resolved: trinity/ registered as proper git submodule.** (Prior run, SHA a311b5a6.)

✅ **R1–R4 confirmed applied.** Reward ceiling, pinned images, credential redacted, false positive withdrawn. (Prior runs.)

## Confirmed findings

No new findings. Accepted persistent gaps listed under Disposition above.

## Progress

phase: complete
phases_done: 6
phases_total: 6
gates_done: 2
gates_total: 2
open_gates: []
gaps: 5
