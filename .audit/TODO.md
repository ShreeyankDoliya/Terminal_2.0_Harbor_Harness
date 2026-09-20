# CRUCIBLE Augmentation Backlog
# Run: crucible-claude-20260920T112254Z-a311b5
# Generated: 2026-09-20T11:22:54Z
# Regenerated every run — do not hand-edit

## Pending items for human action

### HIGH: Pin ENGRAM screening roots (blocks G-CON-EXCLUSION, G-CON-FREEZE, G-CON-NEARDUP)
- **What**: Populate the four null ENGRAM-owned screening roots in `.memory/`
- **Why**: All contamination screening instruments refuse for want of these roots. Resolves F2, F3.
- **Action**: Run ENGRAM to populate exclusion-list root (must carry SWE-bench, SWE-bench Verified, Terminal-Bench, LiveCodeBench, Stack lineage), freeze-date table root, near-duplicate index root, and sanitization root.

### HIGH: Supply task-generating-event timestamps (blocks freeze-holdout atom)
- **What**: Every upstream provenance record must carry a non-null task-generating-event timestamp
- **Why**: Freeze atom cannot resolve without a timestamp strictly later than applicable freeze rows. This is F3.
- **Action**: Update provenance carriers for all 6 bundles with generator timestamps.

### HIGH: Obtain external trust root signature
- **What**: Detached manifest signature from a signer who is NOT the producer
- **Why**: Required for formal SHIP release authorization per Trinity external release authority
- **Action**: Engage a second-party signer to sign the manifest. The producer's own key cannot serve this role.

### MEDIUM: Resolve delivery layout non-conformances (F4)
- **governing-coefficient-recovery**: Define `cheat/` path in delivery standard or move to `tests/`
- **opus-hard-424242**: Either provide missing bundle (instruction.md, environment/, solution/, tests/) or formally deprecate the manifest

### MEDIUM: Fix opus-hard-424242 reward gap (F6)
- **What**: Add `tests/test.sh` that writes a reward
- **Why**: Bundle cannot be graded at all without a reward-writing verifier

### LOW: Upstream dependency bump for vulnerabilities (F11)
- **What**: Bump gitpython, pillow, urllib3, nltk, litellm, aiohttp
- **Why**: 155 high/critical CVEs in vendored upstream dependencies
- **Action**: File upstream issue or PR; local bump requires coordination with Harbor fork

### LOW: Fix swallowed exceptions (F12)
- **Files**: scripts/claude_oauth/bridge.py, scripts/account_allocator.py, seed/feasibility.py
- **Why**: Swallowed exceptions make failures indistinguishable from passes; one is in FORGE feasibility harness
- **Action**: Replace bare `except: pass` with explicit exception handling and logging

### ARCHITECTURAL: Implement dynamic instruments
- G-CON-STRIP, G-TRUTH-REGEN, G-CAL-REPRODUCIBILITY require hermetic pinned sandbox
- Once sandbox is available, these instruments can run and reduce coverage gaps

## Completed this run
- ✅ R5: Registered trinity/ as proper git submodule (resolves F9)
- ✅ Tree is clean at a311b5a6e21119840749ec1aae5c3e46f22aa801
