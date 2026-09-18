# VERDICT

CRUCIBLE audit of Terminal_2.0_Harbor_Harness at git SHA `84e406117a9d3ffd136bf34a6adf196ebb3e36dc`. Evidence bundle is `audit/evidence.yaml` and is the only source cited here.

Scope `9a36cde305df6392db7aab71ec58e38b3b2f1e80c910e641e50b339379f2f526` is approved at Phase 0.5 and the gate ran under it. Two earlier scopes were superseded when repairs moved bound bytes, because resume never carries a human signature across changed bytes.

## Disposition: 🟡 HOLD

Nine confirmed findings, one informational, and thirteen instruments that refused for want of a required input. No instrument is inert, and all eleven required deterministic checks prove both halves of their decision. Three findings were repaired during this audit and one was withdrawn as a false positive in the harness itself.

SHIP is unreachable for three independent reasons, any one of which suffices on its own: the recorded tree is dirty, no detached manifest signature from an external trust root exists, and thirteen instruments could not resolve their required inputs. A coverage gap always caps at HOLD or below and is never converted into model judgement.

### A BLOCK was raised and cleared

The first run of this gate reached 🔴 BLOCK. The secret scanner had produced evidence cited by findings F7 and F8 while running on an unrecorded rule database, and an unpinned scanner database is a listed BLOCK condition: a finding set that cannot be reproduced against a recorded version is not a measurement anyone can recheck. That was a defect in this audit harness rather than in the audited project, and `crucible verify` surfaced it rather than the run predicting it.

It was resolved by pinning rather than by waiving. The scanner's rules ship embedded in its binary rather than being fetched at run time, so the binary digest determines them completely and is a sufficient pin. Recon now records the resolved binary path, its SHA-256, the version string, and the ruleset source for every scanner, and marks a scanner pinned only when its rules are embedded. A scanner that fetches a remote database stays unpinned, because a binary digest cannot pin rules that arrive later.

The pin was then checked for honesty, because pinning a scanner is only legitimate when the same rules still run. The finding set was recomputed before and after and compared by count and by a digest over the sorted file, rule, and commit triples. Both are identical at ninety findings and digest `f648056d0050012ca5a8db59c99dcd14`. Had the set moved, the pin would have silently retuned the gate into a cleaner answer, which is precisely the failure this check exists to catch. No rule was added, removed, or retuned, and every finding below stands exactly as it did under BLOCK.

## What ran

Twenty-four instruments are declared. Fourteen are implemented and live, and thirteen refused because a required input, root, or attestation was unavailable. Four pass, seven report findings, none is blocked and none is inert. Every one of the eleven required deterministic checks proved both halves of its decision under frozen fixtures: it produced a finding on a planted positive carrying the defect and stayed clean on a fixture that did not. A check proved only on the clean half is indistinguishable from a check that can never fire, so this proof is what separates a real all-clear from a silent one.

Two defects in this harness were caught by that proof rather than by review. The leak-gate instrument initially measured paraphrase containment over `tests/Dockerfile`, which legitimately resembles `environment/Dockerfile` because both pin the same base image, and it fired on a clean fixture. The reward-ceiling instrument matched substrings and both reported a bundle that has no defect and would have missed the one that does. A check that fires on clean bytes is as broken as one that never fires, and both halves are what catch it.

## Repairs applied since the first run

✅ **R1. The reward ceiling is fixed.** `snapshot-index-recovery` resolved its labelled captures under `/app/data` unconditionally, which does not exist in the separate verifier container. Three graded functions carrying nine of fifty positive weight failed with `FileNotFoundError`, capping achievable reward at 0.82 and making the oracle-scores-full-reward acceptance gate unsatisfiable. A guarded `_sample_root()` now prefers `/app/data` when populated, honours a `SNIDX_DATA_DIR` override, and otherwise reseeds from `SAMPLE_SEED` using the same encoder that wrote the shipped bytes. Verified by reseeding with `/app/data` absent: all 24 regenerated captures are byte-identical to the committed ones, so the reseed reproduces rather than approximates.

✅ **R2. Four unpinned base images are pinned** by the same digest already used by the bundles in this repository carrying successful recorded runs.

✅ **R3. A committed credential is redacted, and that is not remediation.** The Salesforce username, password and security token in `adapters/crmarena/README.md` are replaced with placeholders and a security note added. The values remain reachable in git history at upstream commit `5f80c944`. They must be treated as compromised and rotated at the source org, which is upstream's action and not this project's.

⚠️ **R4. One finding was withdrawn as a false positive in this harness.** The reward-ceiling instrument originally used substring matching and reported `telemetry-codec-recovery`, where the path literal appears only in a docstring, an assert message, and a string the test searches for inside the agent's delivered source. None of those reads the filesystem. The same instrument also scoped its guard check to the whole module, so a single `is_file()` anywhere suppressed every read in the file, which would have hidden the real defect it was built to find. It is now AST based, a guard counts only inside the function performing the read, and a near-miss fixture pins both degenerations. The corrected instrument agrees with the recorded evidence: `snapshot` failed with `FileNotFoundError` while `telemetry` failed on decoded values, which is an algorithmic defect and not a reachability one.

## Confirmed findings

⛔ **F2. No bundle carries a completed contamination screen.** All five committed provenance carriers report four of six screening atoms as `not_measured`: exclusion matching, freeze holdout, near-duplicate screening, and sanitization. Contamination screening has no exempt path and no presence gate, so these resolve to a recorded absence rather than a pass. The carriers record this honestly rather than asserting a clean screen, which is correct authoring behaviour. The finding is the unmeasured state, not a misrepresentation.

⛔ **F3. Pinning the screening roots will not, by itself, clear the screen.** Every upstream provenance record carries a null task-generating-event timestamp, along with null canonical repository identity, null fork-ancestry snapshot, and null base commit SHA under `source_kind: synthetic`. The freeze atom requires a generating-event timestamp strictly later than every applicable freeze row, so it cannot resolve even once a freeze-date table root is pinned. This is worth stating plainly because pinning roots is the obvious next step and it is not sufficient.

⚠️ **F4. Two bundles do not conform to the delivery layout, and neither should be deleted.** `governing-coefficient-recovery` commits a `cheat/` directory, which the delivery format does not define. It is not stray material: it is a working adversarial control that emits a degenerate all-equal answer to prove the verifier's degenerate detector blocks it, and the bundle's own `task.toml` and `README.md` reference it. Removing it would delete a functioning anti-cheat control, so the remediation is to define the path in the delivery standard or move it under `tests/`, never to delete it. `opus-hard-424242` resolves none of `instruction.md`, `environment/Dockerfile`, `solution/` or `tests/`: it is a manifest carrying substantive authored metadata with no bundle behind it. It cannot be built, run, or graded, but deleting it discards authored work, so the disposition of that bundle is a decision for its owner.

✅ **F5. Resolved by R2.** All four Dockerfiles now carry an `@sha256` digest.

⚠️ **F6. One bundle writes no reward.** `opus-hard-424242` has no `tests/test.sh`, so its verifier writes no reward contract path and the bundle cannot be graded at all.

⚠️ **F7. A Salesforce test-org credential was committed in plaintext, and history still carries it.** `adapters/crmarena/README.md` held a username, password, and security token. The working tree is now redacted per R3, but the values remain reachable at upstream commit `5f80c944` across 1447 commits of history. Severity is medium rather than high because the credential belongs to vendored upstream code rather than to work this project authored, and because it names a test org. It was not dynamically revalidated: no attempt was made to authenticate with it, so liveness is unconfirmed. Rotation at the source org is the only remediation for a published credential, and that is upstream's action.

✅ **F8. Eighty-nine further scanner matches, downgraded to informational.** All come from the single most false-positive-prone rule in the scanner, and every locus is recorded agent output or a unit-test fixture rather than configuration. None was dynamically revalidated and none is counted as a confirmed defect. They are reported rather than pruned, because a silent prune is indistinguishable from a missed defect.

⛔ **F9. The recorded tree is dirty and the contract source is unpinned.** Fourteen entries are uncommitted, and `trinity/` is an untracked plain clone with no `.gitmodules` entry, so the parent records no pinned contract commit. SHIP requires a clean recorded tree, and an unpinned contract source means this audit cannot state which contract bytes it ran against beyond a mutable observed worktree head.

## Second pass: instruments added after the first run

Three instruments that previously refused now run. All three found something.

✅ **F10. Every testable bundle refuses an empty submission.** Eleven of twelve committed bundles were rebuilt in the pinned sandbox with no agent artifact staged, and every one scored at or below zero against its frozen checker set. This is the strongest positive result in the audit: reward cannot be collected by delivering nothing. The twelfth, `opus-hard-424242`, has no verifier image and could not be tested, which is recorded as uncovered rather than as a pass. The instrument proved both halves first: it fires on a planted verifier that pays out unconditionally and stays silent on one that requires a deliverable.

⛔ **F11. One hundred fifty-five distinct high or critical vulnerabilities across forty-five dependencies.** The heaviest are `gitpython`, `pillow`, `urllib3`, `nltk`, `litellm` and `aiohttp`. These are vendored upstream dependencies of the Harbor fork rather than first-party code, so the remediation is an upstream dependency bump rather than a change here, but they are reachable in any environment built from this tree. Scanned against a database pinned by schema version and checksum with auto-update disabled, so the finding set is reproducible.

⚠️ **F12. Sixteen static-analysis matches, fourteen of one class.** Fourteen are swallowed exceptions, concentrated in `scripts/claude_oauth/bridge.py`, `scripts/account_allocator.py` and `seed/feasibility.py`. A swallowed exception inside a check makes a failure indistinguishable from a pass, which is the same silent all-clear this gate exists to forbid, and one instance sits inside the FORGE feasibility harness where it could mask a rejected reference solution. Two are `eval` or `exec` calls. Scanned against a ruleset committed at `audit/rules/python-audit.yml` and pinned by file digest, because registry auto-configuration is forbidden.

## Coverage gaps

⚠️ Eight gaps cap this gate at HOLD. Each names instruments that refused rather than reporting clean.

| Gap | Instruments that refused |
|---|---|
| All four screening roots null; exclusion list carries no named row | G-CON-EXCLUSION, G-CON-FREEZE, G-CON-NEARDUP |
| Sandbox image and network policy now pinned, but three dynamic instruments are unimplemented | G-CON-STRIP, G-TRUTH-REGEN, G-CAL-REPRODUCIBILITY |
| One bundle carries no verifier image, so the empty-submission replay could not cover it | G-CON-EMPTY (11 of 12 bundles covered) |
| No DSSE execution attestation; rollouts sit outside the contract path | G-REWARD-PROVENANCE, G-ROLLOUT-INTEGRITY |
| No bundle declares an upstream identity or pinned version | G-REF-OBTAIN |
| No signed pilot aggregate; recorded runs are unsigned local measurements | G-CAL-MONOTONICITY |
| CRUCIBLE_VIEW projects per-bundle inputs for 5 of 12 committed bundles | G-DEL-SCHEMA, G-LEAK-RERUN, G-CON-RECORD, G-UPSTREAM-RECON |
| No external trust root; the sole signer disclaims independence | manifest signature |

## What the clean results do and do not say

✅ No derived canary surfaced on the agent-visible side of any projected bundle, and no private carrier met the bound containment threshold under this harness's own normalizer rather than the authoring one. This says nothing about the seven bundles that carry no provenance carrier and were therefore not scanned.

✅ Every bundle carrying a weights file holds a bijection with its graded functions, and every rubric item carries the fields the judge consumes.

✅ `samples/` commits no bundle, so the curated-subset reconciliation is vacuous. It is clean only in the sense that nothing contradicted it, never in the sense that a subset was verified.

A clean deterministic result is never evidence of correctness and never evidence of difficulty. It only fails to lower the disposition.

## Judge reliability

⚠️ The Bucket N discipline of verifier principle 5a was not applied. One pass ran where at least eleven trials with position randomization, conformal prediction sets, and a perturbation suite are required. This caps the gate at HOLD on its own, independent of every finding above. The semantic judgements in this report narrow and enrich the deterministic result and must not be read as a validated judge verdict.

## What would move this disposition

The three cheapest steps that change the picture, in order. Repair F1, because unearnable reward weight makes every score from those two bundles uninterpretable and the defect is fully specified. Pin the four ENGRAM-owned screening roots and supply the generating-event timestamps F3 names, because roots alone do not close the screen. Commit the working tree and register `trinity/` as a real submodule, because both are mechanical and both independently block SHIP.

Beyond those, SHIP additionally requires a detached manifest signature from an external trust root. The registered signer authenticates the producer's own claims and holds its private key on this audit host, so it cannot serve that role. That requires a second party, not a second key.
