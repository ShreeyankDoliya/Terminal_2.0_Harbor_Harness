# VERDICT

CRUCIBLE audit of anubis-harness at git SHA `56444545f571`. The evidence bundle is `audit/evidence.yaml`, generated at `2026-08-19T10:44:32Z`, and it is the only source cited here.

Scope `3e6a43e599502bf8e781c99dc04bba27eb223fe1a1ce3aceaffc396ebad5d3d1` is approved at Phase 0.5 and this gate ran under it. The digest was written by the human at their own terminal, after the harness was refused permission to write it on their behalf, so the approval is a human act rather than a delegated one. That distinction is load-bearing: an approval whose producer and approver are the same party fails closed as if no approval exists.

## Disposition: 🟡 HOLD

Four confirmed findings, thirteen instruments that refused for want of a required input, and no instrument that is inert. All thirteen required deterministic checks prove both halves of their decision under frozen fixtures. `crucible verify` exits 1 and the project remains capped with named gaps, which is the lawful terminal state for this run rather than a failure of it.

No BLOCK condition fired. There is no hash-bound critical floor breach, no dirty tree presented as clean, no blocked required tool cited as evidence, no unpinned scanner database cited as evidence, and no negative-control failure.

SHIP is unreachable for three independent reasons, any one of which suffices on its own. No detached manifest signature from an external trust root exists. Thirteen instruments could not resolve their required inputs. The Bucket N judge-reliability discipline of verifier principle 5a was not applied.

## What ran

| Measure | Count |
|---|---|
| Instruments declared | 24 |
| Instruments live | 15 |
| Pass | 7 |
| Findings | 4 |
| Coverage gaps | 13 |
| Blocked | 0 |
| Inert | 0 |
| Liveness proofs | 13 of 13 both halves proven |

Every one of the thirteen required deterministic checks produced a finding on a planted positive fixture carrying the defect and stayed clean on a fixture that did not. The proven set is `G-DEL-LAYOUT`, `G-DEL-PIN`, `G-DEL-REWARD`, `G-RUB-COMPLETENESS`, `G-REWARD-CEILING`, `G-PY-SAST`, `G-DEP-SCAN`, `G-DEL-SCHEMA`, `G-LEAK-RERUN`, `G-CON-RECORD`, `G-UPSTREAM-RECON`, `G-CON-STRIP`, and `G-CON-EMPTY`. A one-sided proof cannot tell a working check from an inert one, so both halves are recorded for each.

## The approved dataset

Five UUID-named bundles were superseded by five approved bundles named by slug. The prior set stays resolvable in git history at `8f83091a`, so the replacement is recorded rather than silent.

The approved bundles arrived wrapped, with the task under `input/` and run evidence under `output/`. They were flattened to the bound Harbor layout, so the bundle root is `dataset/<name>/` and run evidence sits at `dataset/<name>/trajectories/`, which the format places outside the canonical hash. The auditor was deliberately not taught the wrapper. An auditor that reshapes its check to fit a producer layout grades intent rather than committed bytes.

✅ The approved bundles are cleaner than the set they replace on every graded lane they reach. `G-DEL-PIN`, `G-DEL-REWARD`, `G-RUB-COMPLETENESS`, `G-REWARD-CEILING`, `G-CON-STRIP`, and `G-CON-EMPTY` all pass across the five delivered bundles. Every base image already carries an `@sha256` digest, and no graded function resolves the agent data root at grade time, so the reward-ceiling defect class that capped a superseded bundle at 0.92 is absent here.

⚠️ The bound format names each bundle by a deterministic UUIDv5 over its frozen canonical task bytes. These carry human-readable slugs. Recomputing that identity needs the canonical-bytes definition FORGE owns, so it is reported here and not repaired.

## Delivery scope

`dataset/` is the delivery surface. `Tasks_INPUT/` holds authoring input rather than delivered work, which resolves the standing ambiguity `A-TASKS-INPUT-IN-SCOPE` recorded since the first run. Only the project owner can state what the deliverable is, so this is recorded in `audit/scope.yaml` as their declaration and not as an inference by the auditor.

The delivery, contamination, and reward instruments therefore scope to the five committed `dataset/` bundles. Secret, static-analysis, and dependency scanning continue to cover the whole committed tree including `Tasks_INPUT/`, because a decision about what ships is not a reason to stop looking for exposure in what is committed. Nothing was deleted.

⚠️ This narrowing lowers finding counts by removing three bundles from the bundle lanes, and it is disclosed here rather than absorbed silently. Two findings changed as a direct result. The empty-submission payout of `-0.23076923076923078` was confined to `governing-coefficient-recovery` and no longer appears, and the delivery-layout count fell from ten to six. Both remain resolvable in git history at `26176a03`, measured under the prior scope.

## Repairs applied during this audit

✅ **R1. Four base images pinned by digest.** Two superseded bundles carried floating `FROM python:3.12-slim` in both `environment/` and `tests/`. The digest was resolved against the upstream registry and confirmed to pull before it was written.

✅ **R2. A partial credential redaction completed.** An earlier repair had redacted only the first of the committed Salesforce credential blocks in `adapters/crmarena/README.md`. Two plaintext passwords survived and are now placeheld. This is containment and not remediation: the values remain in history and only rotation ends their validity.

✅ **R3. The reward-ceiling instrument now resolves call sites.** It flagged any line containing the agent data root unless the module held an existence check anywhere in it. A path inside a comparison or an assertion message is not a read, and a guard in one function says nothing about another. It now parses the module and flags the path only where it reaches a filesystem call.

⛔ **R4. A real reward ceiling found behind that fix, and repaired.** The old file-wide guard was silencing a genuine defect. A superseded bundle resolved its labelled captures with an unguarded `Path("/app/data")` under `environment_mode` separate, so four of fifty positive weight was unearnable and achievable reward capped at 0.92. Fixed with a regeneration fallback verified byte-identical against all twenty-four shipped captures.

✅ **R5. Static analysis and dependency scanning now run.** Both lanes had never executed. `semgrep`, `grype`, and `trivy` were installed but unpinned, so both instruments refused rather than cite a finding set nobody could reproduce. A vendored ruleset is committed at `audit/rules/python-security.yaml` and pinned by content digest, and each vulnerability database is pinned by the identity its scanner reports for what it resolved.

✅ **R6. The delivery-layout check now verifies bundle contents, not directory names.** It resolved five required paths and treated `solution` as satisfied by the directory existing, so a bundle could resolve every path and still ship no derivation source, no recomputation script, and no generated ground truth. The clean fixture was extended in step, so the both-halves proof still distinguishes a working check from one that fires on everything.

✅ **R7. Two contamination atoms now run.** `G-CON-STRIP` and `G-CON-EMPTY` had never executed. The sanitization atom is a deterministic filesystem check over the agent-facing closure, so it needed no sandbox at all and was gapped only because it was unimplemented. The empty-submission atom needs a sandbox, and each bundle already pins its own verifier image by digest, so the run is reproducible against a recorded version without a separate capability. A bundle whose verifier image is unpinned or whose grade cannot be produced stays a coverage gap rather than becoming a pass. Both carry the both-halves proof, moving the liveness set from eleven to thirteen and closing two coverage gaps.

## Confirmed findings

⛔ **F1. Every bundle omits four generated private artifacts the bound format requires.** All five committed bundles ship `solution/` without `grounding.yaml`, `recompute.py`, `TRUTH.md`, or `rubrics.json`. The superseded bundles carried all four. Without a derivation source and a recomputation script there is nothing for the regeneration lane to verify against, so `G-TRUTH-REGEN` cannot pass on these bytes regardless of sandbox availability. This finding was invisible until repair R6, because the previous check accepted the directory as proof of its contents. Instrument `G-DEL-LAYOUT`, class 11, five of six findings.

⚠️ **F2. One bundle commits an artifact at a path the delivery format does not define.** `compute-slot-allocation-ledger-a1-hk05` commits a `cheat/` directory holding a reward-forgery oracle. Neither is shipped into the agent container: the environment Dockerfile copies only `environment/data`, so this is a layout defect and not a leak. The artifacts are legitimate negative controls and must not be deleted. The bound format places negative controls in the author's `seed/` feasibility bundle rather than in a delivered dataset bundle, and relocating them is FORGE's act, not the auditor's. Instrument `G-DEL-LAYOUT`, class 11, one of six findings.

⛔ **F3. Ninety-one secret matches over full git history, one of them a real committed credential set.** Every match is under the single rule `generic-api-key`. Sixty fall in agent trajectory JSON under `Output/`, fourteen in `tests/`, seven in `adapters/`, four in `src/`, and the rest in `docs/`, `examples/`, the bundle generator, and one in the approved dataset. Twenty-nine distinct commit and file pairs were pulled out of history and tested against the Anthropic, OpenAI, GitHub, AWS, and Slack credential formats, and none matched. The new dataset match is `anvilgrid-build-coherence/environment/data/cache-report.json`, whose `key` fields are sixteen-character hex cache keys in fixture data rather than credentials. The exception is real: `adapters/crmarena/README.md` commits a Salesforce test-org credential set. Rotation at the identity provider is the only action that ends its validity, because history still carries it. Instrument `G-SECRET-HISTORY`, class 3, scanner pinned at `gitleaks version 8.30.1`.

⚠️ **F4. Static analysis reports fifty-nine matches, and none is a defect in first-party code.** Forty-one sit in `adapters/`, which vendors third-party benchmark code that evaluates and unpickles untrusted payloads as its function. Eighteen are first-party and all sit in `src/`. Seventeen of those are the low-severity fixed temp-path rule. The remaining one is `subprocess` with `shell=True` at `src/harbor/environments/singularity/server.py`, which is the sandbox command-execution server whose declared purpose is to run the command an agent supplies, with the timeout wrapper already shell-quoted. Instrument `G-PY-SAST`, classes 1 and 2.

⛔ **F5. Dependency scanning reports four hundred and eighty-one critical or high advisories, sixty-four against the shipping lockfile.** Twelve critical and four hundred and sixty-nine high resolve across the tree. Three hundred and sixty-eight fall in `adapters/`, which pins its own vendored dependency sets. Sixty-four resolve against the root `uv.lock`, which is what the `harbor` distribution installs, across nineteen packages including `cryptography`, `mcp`, `pillow`, `starlette`, `tornado`, `urllib3`, `pyjwt`, and `python-multipart`. No critical advisory resolves against the root lockfile. This is a required class 5 surface that had never been measured before repair R5. The count is a measurement rather than a work list: reachability is not assessed and no advisory is triaged by this instrument. Instrument `G-DEP-SCAN`, class 5, database `v6.1.9` built `2026-08-18T06:15:38Z`.

## What passed

✅ `G-DEL-PIN` over ten parsed Dockerfiles. Every image reference carries an `@sha256` digest.

✅ `G-DEL-REWARD` over five parsed verifiers. Every verifier writes the bound reward contract path. This proves the reward path and its shape, never its value.

✅ `G-RUB-COMPLETENESS` over five bundles. Every bundle carrying a weights file holds a bijection with its graded functions, and every rubric item carries the fields the judge consumes.

✅ `G-REWARD-CEILING` over five separate-mode bundles. No graded function resolves the agent data root at grade time without a guard.

✅ `G-CON-STRIP` over five delivery closures. No agent-facing closure carries a repository, remote stanza, upstream issue or pull reference, diff hunk, or cherry-pick trailer. Absence of these carriers is not proof that a bundle is uncontaminated.

✅ `G-CON-EMPTY` over five bundles graded with no submission. Every approved bundle scores exactly zero, so no verifier pays out for absent work.

✅ `G-DATASET-SAMPLES`. `samples/` commits no bundle, so the reconciliation is vacuous and passes without asserting anything.

A clean deterministic result is never evidence of correctness and never evidence of difficulty. It only fails to lower the disposition.

## Coverage gaps

⚠️ Thirteen instruments refused rather than reporting clean. Each is a `D-COVERAGE-GAP` capping at HOLD and is never converted to model judgement. `audit/TODO.md` carries the full table.

Four refused on projected per-bundle inputs, because no committed bundle carries a projected schema version, artifact hash, provenance manifest, or upstream record. Two of those, `G-CON-RECORD` and `G-UPSTREAM-RECON`, reported findings against the superseded bundles and now report gaps: the old carriers at least declared four of six screening atoms unmeasured, while the approved bundles carry no provenance carrier at all. Less is known now, not more.

Three refused on ENGRAM-owned screening roots that never arrived through `memory/crucible_view.yaml`. Four refused on external signed evidence that cannot be produced inside this repository. Four refused on a pinned sandbox, which is a missing pin rather than a missing runtime, because Docker resolves on this host. One of those four, `G-TRUTH-REGEN`, is additionally blocked behind F1: without a committed `recompute.py` there is nothing to regenerate even once a sandbox is pinned.

## Missing required outputs

⚠️ Two artifacts the contract requires remain absent from `audit/`: `budget.yaml` and `research/`. Neither is hand-authored, because an artifact nobody measured is unmeasured rather than clean. The budget ledger has nothing to ground while no bundle binds `budget_hours` and no execution attestation carries duration aggregates, and the research staging directory is required only when Phase R needs a paper the shared corpus does not hold. `provenance.yaml` and `feedback.yaml` are now present, the first emitted by `recon.emit_provenance()` and the second an append-only ledger under its closed schema. `audit/TODO.md` is still written by hand because no harness module emits it, and adding that emitter remains the first backlog row.

## Standing project gaps

⚠️ `trinity/` is a plain clone with no `.gitmodules` entry, so the parent records no pinned contract commit. It is now named in `.gitignore` as separately pinned, which stops it dirtying the tree but does not pin it.

⚠️ No external trust root exists. `memory/roots.yaml` registers one signer whose own limitation field states it is not an independent third-party attestation and that its scope is per-unit provenance carriers only. SHIP requires a detached manifest signature from an external trust root, and that requirement is not waiver-eligible.

⚠️ Shared `research/` and shared `playbooks/` are both absent from the parent root, so no task-level design procedure was followed and the twenty-two papers sit inside `trinity/research/` where ENGRAM cannot own them.

⚠️ `memory/scope.yaml` carries hand-authored coverage rows that contradict the tree they describe. Reported and not repaired, because ENGRAM owns that file and a human approval digest binds it.

## Bucket N discipline

⚠️ The discipline of verifier principle 5a was not applied on this run. At least eleven trials with position randomization, conformal prediction sets, and a perturbation suite are required before any model judgement is admitted. The Bucket N readings recorded against F2, F3, and F4 therefore narrow those findings and do not clear them. This caps the gate at HOLD on its own, independent of every gap above.

## Standing

This gate is a critical-recall gate over producer claims and raw artifacts. It does not prove correctness and it does not prove difficulty. Nothing in this verdict is difficulty evidence, and no clean result here is evidence that any bundle is hard.
