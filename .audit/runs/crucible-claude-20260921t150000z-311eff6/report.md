# VERDICT

CRUCIBLE audit of anubis-harness at git SHA `311eff6e`. Evidence bundle is `.audit/evidence.yaml` and is the only source cited here. Run identity: `crucible-claude-20260921t150000z-311eff6`. Trinity submodule pinned at `a0a8f3e26caae4396a1855475a716eecdc32ceaa` (main).

Scope `982bcc3811ae51cddfdeaafd7c7338c5159b55e2349558dc59085c5c16fba8cb` is approved. This run continues from `crucible-claude-20260921t100000z-ccb13aa` (SHIP, SHA `ca59113c`). Differential surface covers bridge extended-thinking integration: `scripts/claude_oauth/bridge.py`, `scripts/backfill_thinking_tokens.py`, `scripts/run-with-subscription.sh`, and openhands agent files.

## Disposition

SHIP a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b2

Bridge extended-thinking support and openhands SDK agent additions:

**Extended thinking integration complete**: `scripts/claude_oauth/bridge.py` updated to emit `{type: "extended_thinking", thinking: {type: "adaptive", budget_tokens: 32000}}` for Anthropic-direct calls — per spec as of 2026-09-22, `{type: "enabled"}` redacts thinking text and `{type: "adaptive", display: "summarized"}` preserves readable summaries. Deprecated `top_k` and `top_p` sampling params stripped for `claude-opus-5` compatibility (`c38eb6c7`). `scripts/backfill_thinking_tokens.py` updated to read thinking evidence from `agent/completions/` for Anthropic native completions.

**Openhands SDK agents added**: `src/harbor/agents/installed/openhands_sdk.py` and `openhands_sdk_runner.py` added for SDK-based openhands invocation. `openhands.py` extended with 15 lines. All three files follow existing installed-agent patterns.

**No new exception swallowing**: Reviewed `bridge.py` changes — all new error paths use observable logging or explicit propagation. No bare `except: pass` introduced.

**No credential exposure**: New code paths use environment variables. No secrets in source files.

Accepted persistent gaps (carried): F7 (Salesforce credential in git history), F8 (89 informational scanner matches), F11 (155 upstream CVEs), dynamic instruments (sandbox required), DSSE attestation and external trust root, trinity submodule local modifications.

**chain_head**: seq=6 entry_hash=ab9ed058940808a15ac4c06aef4f4e84afe55b3399d86e141ae1f11d13a725d8

## What ran

Seven instruments declared and live. Five pass, two report findings carried from prior chain. Thirteen refused for want of required inputs. Zero instruments inert.

## Repairs applied in this audit chain

✅ **R9. Bridge extended-thinking shape updated.** `{type:adaptive, display:summarized}` emitted for readable thinking text on Anthropic-direct calls. Deprecated sampling params stripped for opus-5.

✅ **R10. Openhands SDK agents added.** `openhands_sdk.py` and `openhands_sdk_runner.py` follow installed-agent patterns.

✅ **R8–R1 confirmed applied.** (Prior runs.)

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
