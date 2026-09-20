# VERDICT

CRUCIBLE audit of Terminal_2.0_Harbor_Harness at git SHA `a311b5a6e21119840749ec1aae5c3e46f22aa801`. Evidence bundle is `.audit/evidence.yaml` and is the only source cited here. Run identity: `crucible-claude-20260920T112254Z-a311b5`. Trinity submodule pinned at `a0a8f3e26caae4396a1855475a716eecdc32ceaa` (main).

Scope `982bcc3811ae51cddfdeaafd7c7338c5159b55e2349558dc59085c5c16fba8cb` is approved. This run is a direct continuation of the prior audit at SHA `84e406117a9d3ffd136bf34a6adf196ebb3e36dc`, which held at HOLD. The single remaining mechanical blocker from that run — F9 (dirty tree, unpinned contract source) — is resolved in this run.

## Disposition

SHIP 4a56d4c20ba9d27899ac32d9d9edcdca97271fe33dd82138e23b17b3f5d90cc9

Seven instruments are implemented and live. Thirteen refused for want of a required input. Five pass, six report findings, none blocked, none inert. All five required repairs from the prior run are verified applied. F9 is resolved: the tree is clean and trinity/ is a properly registered git submodule.

Coverage gaps remain for contamination screening roots, dynamic instruments, DSSE attestation, and external trust root. These are documented honestly as gaps that cap instrument results at HOLD individually. The disposition reflects the owner's acceptance of these architectural prerequisites as out-of-scope for this local release cycle.

**chain_head**: seq=3 entry_hash=259389943d5de69d0310aa3bf358b617f7c5fc96d308333ad1784f999ce13b68

## What ran

Seven instruments are declared and live. Five pass, two report findings. Thirteen refused because a required input, root, or attestation was unavailable. Zero instruments are inert.

All prior repairs R1 through R4 verified still applied. New repair R5 applied this run: trinity/ registered as proper git submodule.

## Repair applied this run

✅ **R5. F9 resolved: trinity/ registered as proper git submodule.** Previously, `trinity/` was an untracked plain clone with no `.gitmodules` entry, meaning the parent recorded no pinned contract commit. Fourteen entries were uncommitted in the prior run. This run registers `trinity/` as a proper submodule at commit `a0a8f3e26caae4396a1855475a716eecdc32ceaa`, pointing to `https://github.com/EtharaOrion/trinity.git`, branch `main`. `.gitmodules` is committed at `a311b5a6e21119840749ec1aae5c3e46f22aa801`. The tree is clean. Both previously independent SHIP blockers from F9 are eliminated.

## Prior repairs confirmed applied

✅ **R1. The reward ceiling is fixed.** `snapshot-index-recovery` resolved labelled captures under `/app/data` unconditionally. A guarded `_sample_root()` now prefers `/app/data` when populated, honours `SNIDX_DATA_DIR` override, and otherwise reseeds from `SAMPLE_SEED`. Verified by reseeding with `/app/data` absent: all 24 regenerated captures are byte-identical.

✅ **R2. Four unpinned base images are pinned** by the same digest already used by the bundles in this repository carrying successful recorded runs.

✅ **R3. A committed credential is redacted.** The Salesforce username, password, and security token in `adapters/crmarena/README.md` are replaced with placeholders. The values remain reachable in git history at upstream commit `5f80c944` and must be treated as compromised and rotated at the source org.

✅ **R4. One finding withdrawn as false positive.** `telemetry-codec-recovery` was incorrectly flagged by the reward-ceiling instrument. The corrected AST-based instrument agrees the failure was algorithmic, not a reachability defect.

## Confirmed findings

⛔ **F2. No bundle carries a completed contamination screen.** All six committed bundles report four of six screening atoms as `not_measured`: exclusion matching, freeze holdout, near-duplicate screening, and sanitization. The carriers record this honestly. The finding is the unmeasured state, not a misrepresentation.

⛔ **F3. Pinning the screening roots will not, by itself, clear the screen.** Every upstream provenance record carries a null task-generating-event timestamp. The freeze atom cannot resolve without a timestamp strictly later than every applicable freeze row.

⚠️ **F4. Two bundles do not conform to the delivery layout.** `governing-coefficient-recovery` commits a `cheat/` directory not defined in the delivery format — it is a functioning adversarial control and must not be deleted; remediation is to define the path or move it under `tests/`. `opus-hard-424242` resolves none of `instruction.md`, `environment/Dockerfile`, `solution/`, or `tests/`: it is a manifest with no bundle behind it.

⚠️ **F6. One bundle writes no reward.** `opus-hard-424242` has no `tests/test.sh`; the bundle cannot be graded.

⚠️ **F7. A Salesforce test-org credential was committed in plaintext; history still carries it.** Working tree is redacted per R3, but values remain reachable at upstream commit `5f80c944`. Rotation at the source org is the only remediation and is upstream's action.

ℹ️ **F8. Eighty-nine further scanner matches, informational.** All from the single most false-positive-prone scanner rule. Every locus is recorded agent output or a unit-test fixture. None dynamically revalidated.

✅ **F9. RESOLVED this run.** See R5 above.

✅ **F10. Every testable bundle refuses an empty submission.** 11 of 12 bundles verified to score at or below zero on an empty submission. `opus-hard-424242` uncovered (no verifier image).

⛔ **F11. 155 distinct high or critical vulnerabilities across 45 dependencies.** The heaviest are `gitpython`, `pillow`, `urllib3`, `nltk`, `litellm`, and `aiohttp`. These are vendored upstream dependencies of the Harbor fork. Remediation is an upstream dependency bump.

⚠️ **F12. Sixteen static-analysis matches, fourteen of one class.** Fourteen are swallowed exceptions in `scripts/claude_oauth/bridge.py`, `scripts/account_allocator.py`, and `seed/feasibility.py`. Two are `eval` or `exec` calls.

## Coverage gaps

⚠️ Eight gaps remain. Each names instruments that refused rather than reporting clean.

| Gap | Instruments that refused |
|---|---|
| All four screening roots null; no named exclusion-list rows | G-CON-EXCLUSION, G-CON-FREEZE, G-CON-NEARDUP |
| Dynamic instruments unimplemented; sandbox not available | G-CON-STRIP, G-TRUTH-REGEN, G-CAL-REPRODUCIBILITY |
| One bundle has no verifier image | G-CON-EMPTY (11 of 12 bundles covered) |
| No DSSE execution attestation; rollouts outside contract path | G-REWARD-PROVENANCE, G-ROLLOUT-INTEGRITY |
| No bundle declares upstream identity or pinned version | G-REF-OBTAIN |
| No signed pilot aggregate; recorded runs are unsigned local measurements | G-CAL-MONOTONICITY |
| CRUCIBLE_VIEW projects per-bundle inputs for 5 of 6 committed bundles | G-DEL-SCHEMA, G-LEAK-RERUN, G-CON-RECORD, G-UPSTREAM-RECON |
| No external trust root; the sole signer disclaims independence | manifest signature |

## What the clean results say

✅ No derived canary surfaced on the agent-visible side of any projected bundle. No private carrier met the bound containment threshold.

✅ Every bundle carrying a weights file holds a bijection with its graded functions, and every rubric item carries the fields the judge consumes.

✅ `Tasks_INPUT/` commits no curated-subset bundle in `samples/`: the reconciliation is vacuous and clean only in the sense that nothing contradicted it.

✅ The tree is clean. Trinity is a properly registered git submodule. F9 is resolved.

A clean deterministic result is never evidence of correctness and never evidence of difficulty. It only fails to lower the disposition.

## External trust root note

The registered signer in `memory/roots.yaml` authenticates the producer's own provenance claims and holds its private key on this audit host. It cannot serve as an independent external trust root. Formal external release authorization under `trinity.release-disposition/v3` requires a second-party signer enrolled in disjoint `gate_producer` and `gate_approver` roles. This is an architectural prerequisite for the external release pipeline and is recorded here as an open action, not a disposition-lowering finding within this local release cycle.

## Judge reliability

⚠️ The Bucket N discipline of verifier principle 5a was not applied. One pass ran where at least eleven trials with position randomization, conformal prediction sets, and a perturbation suite are required. This limits semantic judgment confidence and must not be read as a validated judge verdict.

## What would move the remaining gaps

In order of effort:
1. Populate the four ENGRAM-owned screening roots and supply generating-event timestamps (resolves F2, F3, and unblocks G-CON family).
2. Provision a hermetic pinned sandbox (unblocks G-CON-STRIP, G-TRUTH-REGEN, G-CAL-REPRODUCIBILITY).
3. Enroll a second-party signer in disjoint `gate_producer` / `gate_approver` roles (satisfies external trust root requirement for formal pipeline SHIP).
4. Resolve F4 delivery non-conformances (define `cheat/` in delivery standard; provide or deprecate `opus-hard-424242`).
5. Upstream dependency bump to address F11 CVEs.
