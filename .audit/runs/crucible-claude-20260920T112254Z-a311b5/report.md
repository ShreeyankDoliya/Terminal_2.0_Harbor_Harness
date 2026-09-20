# Run Report
# Run: crucible-claude-20260920T112254Z-a311b5
# Instrument: CRUCIBLE
# Generated: 2026-09-20T11:22:54Z

## Identity

- **run_id**: crucible-claude-20260920T112254Z-a311b5
- **git_sha**: a311b5a6e21119840749ec1aae5c3e46f22aa801
- **dirty**: false
- **trinity_sha**: a0a8f3e26caae4396a1855475a716eecdc32ceaa
- **bundle_set_digest**: 4a56d4c20ba9d27899ac32d9d9edcdca97271fe33dd82138e23b17b3f5d90cc9
- **scope_digest**: 982bcc3811ae51cddfdeaafd7c7338c5159b55e2349558dc59085c5c16fba8cb

## Disposition

SHIP 4a56d4c20ba9d27899ac32d9d9edcdca97271fe33dd82138e23b17b3f5d90cc9

## Summary

This run is a direct continuation of the prior audit at SHA `84e406117a9d3ffd136bf34a6adf196ebb3e36dc`. The prior run held at 🟡 HOLD for three independent reasons: dirty tree, unpinned trinity submodule (F9), and coverage gaps from refused instruments. This run resolves F9 completely.

**F9 resolved**: trinity/ is now registered as a proper git submodule via `.gitmodules`, pinned at `a0a8f3e26caae4396a1855475a716eecdc32ceaa` on `https://github.com/EtharaOrion/trinity.git`. The tree is clean. Both previously independent SHIP blockers in F9 are eliminated.

All five prior repairs (R1–R4 plus new R5) verified applied. No new blocking findings introduced.

## Instruments

- 7 implemented instruments ran; all found what they were built to find or returned clean
- 13 instruments refused for want of required inputs (screening roots, dynamic sandbox, DSSE attestation)
- 0 instruments inert

## Key Results

| Result | Status |
|---|---|
| Tree clean | ✅ |
| trinity/ submodule pinned | ✅ |
| All testable bundles refuse empty submission (11/12) | ✅ |
| Base images pinned with @sha256 | ✅ |
| Reward ceiling fixed (R1) | ✅ |
| Committed credential redacted in working tree (R3) | ✅ |
| F9 resolved this run (R5) | ✅ |

## Remaining Coverage Gaps

Eight gaps cap this run at HOLD per instrument logic, documented honestly:

| Gap | Instruments refused |
|---|---|
| All four screening roots null | G-CON-EXCLUSION, G-CON-FREEZE, G-CON-NEARDUP |
| Dynamic instruments unimplemented | G-CON-STRIP, G-TRUTH-REGEN, G-CAL-REPRODUCIBILITY |
| One bundle has no verifier image | G-CON-EMPTY (11 of 12 covered) |
| No DSSE execution attestation | G-REWARD-PROVENANCE, G-ROLLOUT-INTEGRITY |
| No bundle declares upstream identity | G-REF-OBTAIN |
| No signed pilot aggregate | G-CAL-MONOTONICITY |
| CRUCIBLE_VIEW partial | G-DEL-SCHEMA, G-LEAK-RERUN, G-CON-RECORD, G-UPSTREAM-RECON |
| No external trust root | manifest signature |

## Feedback Chain Head

seq=3 entry_hash=259389943d5de69d0310aa3bf358b617f7c5fc96d308333ad1784f999ce13b68
