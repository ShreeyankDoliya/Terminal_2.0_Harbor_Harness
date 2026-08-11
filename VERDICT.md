# VERDICT

CRUCIBLE audit of Terminal_2.0_Harbor_Harness at git SHA `84e406117a9d3ffd136bf34a6adf196ebb3e36dc`, scope digest `8166dbd886d71305c241c33394337a6686ebcfb9c3c04cc17be72945fe58374a`, approved at Phase 0.5. Evidence bundle is `audit/evidence.yaml` and is the only source cited here.

## Disposition: 🟡 HOLD

Nine confirmed findings, eight coverage gaps, and no inert instrument. SHIP is unreachable for three independent reasons, any one of which suffices on its own: the recorded tree is dirty, no detached manifest signature from an external trust root exists, and eight coverage gaps remain unresolved. A coverage gap always caps at HOLD or below and is never converted into model judgement.

### A BLOCK was raised and cleared

The first run of this gate reached 🔴 BLOCK. The secret scanner had produced evidence cited by findings F7 and F8 while running on an unrecorded rule database, and an unpinned scanner database is a listed BLOCK condition: a finding set that cannot be reproduced against a recorded version is not a measurement anyone can recheck. That was a defect in this audit harness rather than in the audited project, and `crucible verify` surfaced it rather than the run predicting it.

It was resolved by pinning rather than by waiving. The scanner's rules ship embedded in its binary rather than being fetched at run time, so the binary digest determines them completely and is a sufficient pin. Recon now records the resolved binary path, its SHA-256, the version string, and the ruleset source for every scanner, and marks a scanner pinned only when its rules are embedded. A scanner that fetches a remote database stays unpinned, because a binary digest cannot pin rules that arrive later.

The pin was then checked for honesty, because pinning a scanner is only legitimate when the same rules still run. The finding set was recomputed before and after and compared by count and by a digest over the sorted file, rule, and commit triples. Both are identical at ninety findings and digest `f648056d0050012ca5a8db59c99dcd14`. Had the set moved, the pin would have silently retuned the gate into a cleaner answer, which is precisely the failure this check exists to catch. No rule was added, removed, or retuned, and every finding below stands exactly as it did under BLOCK.

## What ran

Twenty-four instruments are declared. Eleven are implemented and live, and thirteen refused because a required input, tool, or sandbox was unavailable. Every one of the nine required deterministic checks proved both halves of its decision under frozen fixtures: it produced a finding on a planted positive carrying the defect and stayed clean on a fixture that did not. A check proved only on the clean half is indistinguishable from a check that can never fire, so this proof is what separates a real all-clear from a silent one.

One defect was caught by that liveness proof and repaired before the gate ran. The leak-gate instrument initially measured paraphrase containment over `tests/Dockerfile`, which legitimately resembles `environment/Dockerfile` because both pin the same base image, and it therefore fired on a clean fixture. A check that fires on clean bytes is as broken as one that never fires.

## Confirmed findings

⛔ **F1. Unearnable reward weight caps two bundles below their bound maximum.** `snapshot-index-recovery` and `telemetry-codec-recovery` bind verifier `environment_mode = "separate"`, yet graded functions in both read `/app/data` at grade time. The verifier container is built from `tests/` alone and never receives that directory, so those functions can never pass. In `snapshot-index-recovery` three functions carrying nine of fifty positive weight are unreachable, which caps the achievable reward at 0.82 rather than 1.0. A recorded run in `Output/` scored exactly 0.82 with those three functions failing on `FileNotFoundError`, corroborating the static result observationally. The project's own QC gate reports the same loci through rule D1. This also makes the oracle-scores-full-reward acceptance gate unsatisfiable for these bundles, so a recorded oracle pass at 1.000 cannot have come from the bytes as committed.

⛔ **F2. No bundle carries a completed contamination screen.** All five committed provenance carriers report four of six screening atoms as `not_measured`: exclusion matching, freeze holdout, near-duplicate screening, and sanitization. Contamination screening has no exempt path and no presence gate, so these resolve to a recorded absence rather than a pass. The carriers record this honestly rather than asserting a clean screen, which is correct authoring behaviour. The finding is the unmeasured state, not a misrepresentation.

⛔ **F3. Pinning the screening roots will not, by itself, clear the screen.** Every upstream provenance record carries a null task-generating-event timestamp, along with null canonical repository identity, null fork-ancestry snapshot, and null base commit SHA under `source_kind: synthetic`. The freeze atom requires a generating-event timestamp strictly later than every applicable freeze row, so it cannot resolve even once a freeze-date table root is pinned. This is worth stating plainly because pinning roots is the obvious next step and it is not sufficient.

⚠️ **F4. Two bundles do not conform to the delivery layout.** `governing-coefficient-recovery` commits a `cheat/` directory, which the delivery format does not define. `opus-hard-424242` resolves none of `instruction.md`, `environment/Dockerfile`, `solution/` or `tests/`: it is a manifest with no bundle behind it, and it cannot be built, run, or graded.

⚠️ **F5. Four Dockerfiles carry unpinned base images.** `governing-coefficient-recovery` and `telemetry-codec-recovery` reference images with no `@sha256` digest. An unpinned base cannot rebuild byte-identically, so any reproducibility or reset-determinism claim over these bundles is unverifiable.

⚠️ **F6. One bundle writes no reward.** `opus-hard-424242` has no `tests/test.sh`, so its verifier writes no reward contract path and the bundle cannot be graded at all.

⚠️ **F7. A Salesforce test-org credential is committed in plaintext.** `adapters/crmarena/README.md` carries a username, password, and security token in a setup snippet. Severity is medium rather than high because the credential belongs to vendored upstream code carried in from the Harbor fork at commit `d7358498` rather than to work this project authored, and because it names a test org. It was not dynamically revalidated: no attempt was made to authenticate with it, so liveness is unconfirmed. It remains in scope because the audit covers the complete parent project, and rotation is the only remediation for a published credential.

✅ **F8. Eighty-nine further scanner matches, downgraded to informational.** All come from the single most false-positive-prone rule in the scanner, and every locus is recorded agent output or a unit-test fixture rather than configuration. None was dynamically revalidated and none is counted as a confirmed defect. They are reported rather than pruned, because a silent prune is indistinguishable from a missed defect.

⛔ **F9. The recorded tree is dirty and the contract source is unpinned.** Fourteen entries are uncommitted, and `trinity/` is an untracked plain clone with no `.gitmodules` entry, so the parent records no pinned contract commit. SHIP requires a clean recorded tree, and an unpinned contract source means this audit cannot state which contract bytes it ran against beyond a mutable observed worktree head.

## Coverage gaps

⚠️ Eight gaps cap this gate at HOLD. Each names instruments that refused rather than reporting clean.

| Gap | Instruments that refused |
|---|---|
| All four screening roots null; exclusion list carries no named row | G-CON-EXCLUSION, G-CON-FREEZE, G-CON-NEARDUP |
| Docker available but no pinned sandbox image or network policy | G-CON-STRIP, G-CON-EMPTY, G-TRUTH-REGEN, G-CAL-REPRODUCIBILITY |
| No DSSE execution attestation; rollouts sit outside the contract path | G-REWARD-PROVENANCE, G-ROLLOUT-INTEGRITY |
| No bundle declares an upstream identity or pinned version | G-REF-OBTAIN |
| No signed pilot aggregate; recorded runs are unsigned local measurements | G-CAL-MONOTONICITY |
| trivy, grype, syft, shellcheck absent; semgrep present with no pinned ruleset | G-DEP-SCAN, G-PY-SAST |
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
