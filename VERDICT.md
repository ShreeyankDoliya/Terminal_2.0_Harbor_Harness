# VERDICT

CRUCIBLE audited the fifty UUID-named task bundles under `Samples/` at git SHA `dee70c720d1e`, under approved scope `b8638898a29fdf5d`. The evidence bundle is `audit/evidence.yaml` and it is the only source cited here.

## Executive summary

⚠️ Seventeen of fifty bundles carry a retained finding and thirty-three carry none. Three finding classes are present: a bypass tree committed at an undefined delivery path in thirteen bundles, secret matches inside four bundles, and one unsafe-deserialization match.

⚠️ `G-SECRET-HISTORY` retained eleven rows. Ten sit inside four currently committed bundles, every one in the agent trajectory JSON recorded under that bundle's own run directory. One sits in a bundle a later commit removed, which does not remove it from history. These are inside the delivery surface, so a confirmed match is not resolved by editing a current file.

⚠️ `G-DEL-LAYOUT` retained thirteen rows. Thirteen bundles commit a `cheat/` tree holding bypass material at a path the delivery format does not define. It is not agent-reachable, because every environment image builds from the environment directory as its context and copies only that directory's own data subtree.

⚠️ `G-PY-SAST` retained one row. A committed file calls `pickle.loads` on a caller-supplied blob, which is arbitrary code execution rather than merely unsafe parsing. It sits in agent-produced output under a run's artifacts directory, so nothing in the graded path executes it.

⚠️ Fifteen of twenty-four declared instruments produced a coverage gap rather than a measurement, so no leak gate, contamination screen, schema validation, calibration check or provenance reconciliation ran against any of the fifty. Thirty-three clean bundles means no defect the twelve resolved instruments could detect. It is a floor on what is known, not a ceiling on what is true, and it is not a release statement.

✅ Measured clean across the whole set: zero vulnerability matches over fifty-two cataloged packages, one hundred Dockerfiles all carrying an `@sha256` digest with no floating tag, fifty verifiers all terminating by writing the bound reward contract path and all writing a zero reward before reading any agent-produced byte, fifty reward ceilings all reachable in the container that grades them, and a weights-to-graded-function bijection holding in all fifty.

| Standing | Bundles |
|---|---:|
| No retained finding | 33 |
| Bypass tree only | 12 |
| Secret match only | 3 |
| Bypass tree and secret match | 1 |
| Unsafe deserialization only | 1 |
| Total audited | 50 |

🟡 The gate resolves to HOLD. Eleven of eleven implemented deterministic checks prove both halves under frozen fixtures, so no instrument is inert.

## Disposition

🟡 HOLD

BLOCK is not reached. No hash-bound floor breach, no dirty tree presented as clean, no blocked required tool cited as evidence, no unpinned scanner behind cited evidence, no negative-control failure, and no inert instrument.

SHIP is unreachable for four independent reasons, any one sufficient on its own, and none of them a property of the audited bundles. No independent trust root exists: the registered signer authenticates the producer's own claims and its registry says so in its own limitation field. The recorded tree is dirty. Fifteen instruments could not resolve required inputs. The Bucket N judge-reliability discipline of verifier principle 5a was not applied, so every judged figure in this delivery rests on a single sample against a required minimum of eleven trials.

## Findings

### Class 1, code execution and injection

⚠️ `G-PY-SAST` retained one row, at `Samples/2c81d16c-fe86-55e7-9302-0e01748652ec/trajectory/opus-4.8/Run 1/artifacts/app/replay.py` line 410. A `deserialize` helper calls `pickle.loads` on a caller-supplied blob, with a matching `pickle.dumps` serializer beside it. The rule is correct to fire: `pickle.loads` on attacker-controlled bytes is arbitrary code execution. Placement bounds exploitability. The file is agent-produced output recorded under a run's artifacts directory, not task environment code, not a checker and not an oracle, so nothing in the graded path executes it and this is not a live reward-hacking or trust-boundary breach in the delivery as it stands. Severity stays HIGH rather than being downgraded, because reducing a genuine remote-code-execution primitive on placement alone is a judgement Bucket N may not make against a deterministic result. Remediation is to review whether that artifact belongs in the shipped bundle at all.

### Class 3, secret exposure

⚠️ `G-SECRET-HISTORY` retained eleven rows over full git history, every one matching the same generic high-entropy rule. Ten sit inside four currently committed bundles, in each case within the agent trajectory JSON under that bundle's own run directory. One sits in a bundle a later commit removed. Severity is held at MEDIUM by the fail-closed rule for unknown severity and is not raised on judgement. Recorded agent session transcripts are where a generic detector of this class is most prone to matching non-secret material, so a high false-positive rate is plausible and is not established. Bucket N may never certify absence, so all eleven remain retained pending triage. History rewriting is the only remedy for a genuine secret in a past commit, so triage is owed on four named bundles before any release claim.

### Class 5, supply-chain defects

✅ `G-DEP-SCAN` found zero vulnerability matches across fifty-two cataloged packages, measured against a vulnerability database pinned by build timestamp `2026-08-26T06:18:26Z` and archive checksum `52c7374125b0a058`.

### Class 6, domain integrity

✅ `G-REWARD-CEILING` checked fifty separate-mode bundles with no finding: every positively weighted graded function is reachable in the container that grades it, so no declared reward ceiling is unattainable and no pass rate is distorted by an unreachable weight. ✅ `G-DATASET-SAMPLES` returned a vacuous pass because no promotion surface distinct from the audited tree exists.

### Class 11, delivery-format and ground-truth integrity

⚠️ `G-DEL-LAYOUT` retained thirteen rows against fifty bundles resolved. Thirteen bundles commit a `cheat/` tree holding `cheat.py` and `solve.sh` at a path the format does not define. This is a packaging and boundary-hygiene defect rather than a confirmed leak: no cheat tree is carried into an agent image under the current build context. That non-reachability rests on the current build context, and a packaging change copying the bundle root would make all thirteen agent-visible at once. Remediation is to move the bypass material outside the delivery surface rather than discard it, since the material itself is what an independent bypass review is supposed to produce.

✅ `G-DEL-PIN` parsed one hundred Dockerfiles with no finding. ✅ `G-DEL-REWARD` parsed fifty verifiers with no finding.

### Class 12, rubric-compilation integrity

✅ `G-RUB-COMPLETENESS` checked fifty bundles with no finding. This verifies only that the compilation held, never whether a criterion is correct, and the item schema, target vocabulary and compiled-weight floor are unprojected.

### Class 13, contamination screening

✅ `G-CON-RECORD` proves both halves under frozen fixtures and is not inert. It refuses at runtime because `provenance_manifests` is unprojected.

A clean result in any class above is never evidence of correctness, never evidence of difficulty, and never itself the reason anything passes.

## Coverage gaps

Gaps that limit what was measured about the fifty bundles.

| id | caps at | detail |
|---|---|---|
| `D-COVERAGE-GAP-NO-PROVENANCE-CARRIER` | HOLD | No bundle commits `solution/provenance.yaml` or a detached signature, so provenance reconciliation, the contamination record atom and upstream reconciliation have nothing to resolve. |
| `D-COVERAGE-GAP-NO-CANARY` | HOLD | No bundle carries a canary block, so the canary derivation and surfacing half of the leak gate cannot resolve. |
| `D-COVERAGE-GAP-VIEW-ABSENT` | HOLD | No projection exists for this project, so no per-bundle projected input resolves for any of the fifty. |
| `D-COVERAGE-GAP-SCREENING-ROOTS-ABSENT` | HOLD | No screening root is reachable. Every bundle names itself under a terminal-bench prefix, which is a named row in the baseline exclusion list the contract requires. |
| `D-COVERAGE-GAP-CALIBRATION-UNDERPOWERED` | HOLD | One recorded run per bundle against a mandated eight, and no signed pilot. A single binary trial supports no interval and separates no difficulty band from any other. |
| `D-COVERAGE-GAP-JUDGE-DISCIPLINE-ABSENT` | HOLD | Judged figures rest on a single sample against a required minimum of eleven trials with randomization, conformal sets and a perturbation suite. |
| `D-COVERAGE-GAP-RUBRIC-SCHEMA-UNPROJECTED` | HOLD | Item schema, target vocabulary and compiled weight floor are not projected, so rubric checks cannot validate against a bound definition. |
| `D-COVERAGE-GAP-FIDELITY-UPSTREAM-UNPINNED` | HOLD | No bundle declares an upstream identity or pinned version, so no real upstream artifact can be obtained to grade against. |
| `D-COVERAGE-GAP-ROLLOUT-ATTESTATION-ABSENT` | HOLD | No execution attestation exists, so no attested duration or operator-signed trajectory root can be reconciled. |
| `D-COVERAGE-GAP-NETWORK-POLICY-UNCHECKED` | HOLD | No live instrument reconciles a bundle's declared network policy against the requirements standard. |

Project conditions that cap the disposition without bearing on any bundle.

| id | caps at | detail |
|---|---|---|
| `C-NO-EXTERNAL-TRUST-ROOT` | HOLD | The registered signer authenticates the producer's own claims, so no detached manifest signature from an independent root can be verified. |
| `C-MEMORY-HARNESS-ABSENT` | HOLD | The project carries a trust-root registry and no projection harness beyond it. |
| `C-DIRTY-TREE` | HOLD | The recorded tree is dirty, so the bytes this gate measured are not committed bytes. |
| `C-TRINITY-NOT-VENDORED` | HOLD | No contract submodule is vendored at this root. |
| `C-SAMPLES-ABSENT` | HOLD | No promotion surface distinct from the audited tree exists. |
| `C-RESEARCH-CORPUS-ABSENT` | HOLD | No shared research corpus exists at this root. |
| `C-PLAYBOOKS-ABSENT` | HOLD | No design-procedure library exists at this root. |
| `C-PHASE-R-PARTIAL` | HOLD | The research sweep did not reach saturation and staged no paper. |

## Escalations

No standing integrity priority reaches this instrument, because no projection exists to carry one. Verifier robustness is not required, because no grading path parses a runner log, applies a patch or matches targets against parsed output: every grader loads its test module in process and sums declared weights. The optimization lane and budget conformance are not required, because no task manifest carries an optimization tag or a budget block.

One question this gate cannot answer bears directly on the next one. Thirteen bundles commit a bypass tree and thirty-seven do not, and whether those thirty-seven were reviewed under the required bypass suite is recorded nowhere in the tree. The published mapping of reward-hackable terminal-task environments establishes that a task of this shape is hackable by default rather than by exception, and the measured pass-rate gap between hackable and robust tasks within one difficulty stratum means an unhardened checker inflates the very rate a difficulty claim would rest on. On this evidence the presence of a bypass tree is the only thing separating the two groups. Discovery alone never raises a disposition.

Two instruments reached this gate for the first time on this run, `G-PY-SAST` against a ruleset committed inside the harness and `G-DEP-SCAN` against a pinned vulnerability database. Both prove both halves under frozen fixtures, so neither can report clean without having demonstrated it can fire. Implementing them changed bound scanner argv and config digests and re-triggered the Phase 0.5 sign-off, which the approver signed before either ran against the audited tree.

## Flag legend

✅ pass. ⚠️ coverage gap, stale claim, or unverified claim. ⛔ critical or blocking defect. 🟢 SHIP. 🟡 HOLD. 🔴 BLOCK.
