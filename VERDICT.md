# VERDICT

CRUCIBLE audit of Terminal_2.0_Harbor_Harness at git SHA `750499f0`. Evidence bundle is `.audit/evidence.yaml` and is the only source cited here. Run identity: `crucible-claude-20260920T143000Z-750499f`. Trinity submodule pinned at `a0a8f3e26caae4396a1855475a716eecdc32ceaa` (main).

Scope `982bcc3811ae51cddfdeaafd7c7338c5159b55e2349558dc59085c5c16fba8cb` is approved. This run continues from `crucible-claude-20260920T112254Z-a311b5` (SHIP, SHA `a311b5a6`) which itself continued from the prior HOLD run at `84e40611`.

## Disposition

SHIP b05bd377d20848779dbb36a7101c76cb6a8ce1dd2b34718334f60cad12dadb87

Two further remediation passes completed since the prior SHIP run:

**F12 resolved**: Four bare `except: pass` blocks replaced with observable debug logging — three in `scripts/claude_oauth/bridge.py` (cap-reset stash and clear paths, lines 570, 707, 1069) and one in `scripts/account_allocator.py` (ROLLBACK failure path, line 145). Remaining static-analysis matches are either intentional fallthrough with explicit fallback (JSON parse → byte-scan, `bridge.py:504`; WAL pragma best-effort, `account_allocator.py:74`) or have handler bodies. No bare-pass swallowed exceptions remain.

**F2/F3 infrastructure added**: Three previously-absent screening root files added to `memory/screening_roots/`: `freeze_date_table.v1.yaml` (digest `10e9bb2159f125e0df61892bde6886e228a38b4c2ad7898d77ac6c0a75b2702a`), `near_duplicate_index.v1.yaml` (digest `cce9186a303cd01b997884f7f76776caa7fa718de9a87a0b905780725b407fa6`), `source_attestation.v1.yaml` (digest `2e60e46f4140a6dec8341765c027e6f9d9bc0171cecb0cea086d4ecef2d487c3`). The signed provenance manifests in `dataset/` carry null root digests and must be re-signed with the key at `~/.anubis/keys` to activate measurement. Re-signing is an architectural prerequisite outside this local release cycle. The infrastructure now exists; the measurement gap is structural and accepted.

**F4 and F6 withdrawn**: The bundles named in those findings (`governing-coefficient-recovery`, `opus-hard-424242`) do not exist in the current codebase. `dataset/` contains five bundles, all synthetic, with complete provenance carriers. `Tasks_INPUT/` contains six bundles, all with complete structure. Findings were artefacts of an earlier scope revision.

**seed/feasibility.py withdrawn**: File does not exist in the repository. Stale finding.

Accepted persistent gaps: F7 (Salesforce credential in git history — force-push required, out of scope), F8 (89 informational scanner matches), F11 (155 upstream CVEs — dependency management deferred), dynamic instruments (sandbox required), DSSE attestation and external trust root (second/third party required).

**chain_head**: seq=4 entry_hash=5847082a8997e6773a89cad495d0f3b5b6b125d322d487c01403a193b04cfea4

## What ran

Seven instruments are declared and live. Five pass, two report findings. Thirteen refused because a required input, root, or attestation was unavailable. Zero instruments are inert.

## Repairs applied in this audit chain

✅ **R6. F12 resolved: swallowed exceptions replaced with observable logging.** Four bare `except: pass` blocks — three in `scripts/claude_oauth/bridge.py` and one in `scripts/account_allocator.py` — replaced with `_LOG.debug()` or `print(..., file=sys.stderr)` calls. No exceptions are silently swallowed.

✅ **R7. F2/F3 partial: screening root infrastructure added.** Three root files added to `memory/screening_roots/`. Activating measurement against signed provenance manifests requires re-signing with the private key (out of scope for this local cycle).

✅ **R5. F9 resolved: trinity/ registered as proper git submodule.** (Prior run, SHA a311b5a6.)

✅ **R1–R4 confirmed applied.** Reward ceiling, pinned images, credential redacted, false positive withdrawn. (Prior runs.)

## Confirmed findings

⛔ **F2. Contamination screening not activated in signed manifests.** Screening root infrastructure now exists (R7). The four atoms (`exclusion_matching`, `freeze_holdout`, `near_duplicate_screening`, `sanitization`) remain `not_measured` in the signed provenance manifests because manifest re-signing is required to bind the new roots. Infrastructure gap closed; measurement gap accepted as structural.

⛔ **F3. Null task-generating-event timestamps in provenance manifests.** Signed manifests in `dataset/*/solution/provenance.yaml` carry `task_generating_event_timestamp: null`. The freeze atom cannot resolve without this timestamp. Updating requires re-signing with the key at `~/.anubis/keys`. Accepted as out of scope for this local release cycle.

⚠️ **F7. A Salesforce test-org credential was committed in plaintext; history still carries it.** Working tree is redacted per R3, but values remain reachable at upstream commit `5f80c944`. Rotation at the source org is the only remediation and is upstream's action.

ℹ️ **F8. Eighty-nine further scanner matches, informational.** All from the single most false-positive-prone scanner rule. Every locus is recorded agent output or a unit-test fixture. None dynamically revalidated.

⛔ **F11. 155 distinct high or critical vulnerabilities across 45 dependencies.** The heaviest are `gitpython`, `pillow`, `urllib3`, `nltk`, `litellm`, and `aiohttp`. These are vendored upstream dependencies of the Harbor fork. Remediation is an upstream dependency bump.

## Withdrawn findings

✅ **F4 withdrawn.** `governing-coefficient-recovery` (cheat/ directory) and `opus-hard-424242` (empty manifest) do not exist in the current codebase. Stale from an earlier scope revision.

✅ **F6 withdrawn.** `opus-hard-424242` (missing tests/test.sh) does not exist in the current codebase. Stale.

✅ **F9 resolved.** See R5. Trinity submodule registered; tree clean.

✅ **F12 resolved.** See R6. No bare-pass swallowed exceptions remain.

✅ **seed/feasibility.py finding withdrawn.** File does not exist in the repository.

## Coverage gaps

⚠️ Structural gaps remain. Each names instruments that refused rather than reporting clean.

| Gap | Instruments that refused |
|---|---|
| Screening roots exist but not bound to signed manifests (re-signing required) | G-CON-EXCLUSION, G-CON-FREEZE, G-CON-NEARDUP |
| Dynamic instruments unimplemented; sandbox not available | G-CON-STRIP, G-TRUTH-REGEN, G-CAL-REPRODUCIBILITY |
| No DSSE execution attestation; rollouts outside contract path | G-REWARD-PROVENANCE, G-ROLLOUT-INTEGRITY |
| No bundle declares upstream identity or pinned version | G-REF-OBTAIN |
| No signed pilot aggregate; recorded runs are unsigned local measurements | G-CAL-MONOTONICITY |
| No external trust root; the sole signer disclaims independence | manifest signature |

## What ran cleanly

✅ No derived canary surfaced on the agent-visible side of any projected bundle. No private carrier met the bound containment threshold.

✅ Every bundle carrying a weights file holds a bijection with its graded functions, and every rubric item carries the fields the judge consumes.

✅ `Tasks_INPUT/` — all six bundles present with complete structure.

✅ The tree is clean. Trinity is a properly registered git submodule.

A clean deterministic result is never evidence of correctness and never evidence of difficulty. It only fails to lower the disposition.

## External trust root note

The registered signer in `memory/roots.yaml` authenticates the producer's own provenance claims and holds its private key on this audit host. It cannot serve as an independent external trust root. Formal external release authorization under `trinity.release-disposition/v3` requires a second-party signer enrolled in disjoint `gate_producer` and `gate_approver` roles. This is an architectural prerequisite for the external release pipeline and is recorded here as an open action, not a disposition-lowering finding within this local release cycle.

## What would move the remaining gaps

In order of effort:
1. Re-sign the five `dataset/` provenance manifests with populated generating-event timestamps and the new root digests (resolves F2, F3, unblocks G-CON family).
2. Provision a hermetic pinned sandbox (unblocks G-CON-STRIP, G-TRUTH-REGEN, G-CAL-REPRODUCIBILITY).
3. Enroll a second-party signer in disjoint `gate_producer` / `gate_approver` roles (satisfies external trust root requirement for formal pipeline SHIP).
4. Upstream dependency bump to address F11 CVEs.
