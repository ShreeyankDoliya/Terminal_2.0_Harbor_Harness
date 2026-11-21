# Solvable complexity recipe

Author tasks whose difficulty comes from required outcomes and interacting rules.
[HARDNESS.md](HARDNESS.md) describes uncalibrated complexity candidates and the
evidence needed to evaluate them. This recipe explains how to implement that design
in a bundle; it does not guarantee hardness or solvability by construction.

Use the full schema and signed scoring contract in
[Final_checklist.md](../Input_Bundle_QC/Final_checklist.md). Test weights live in
`criteria.<name>(weight=W)` registrations, judged criteria in `tests/judge.toml`,
and channel normalization in `tests/reward.toml`. Do not create `test_weights.json`
or `rubric.json`. Keep review and release evidence outside the shipping bundle.

## 1. Write the acceptance contract first

State the requested outcomes in `instruction.md`, with paths and interfaces.
Name any agent-visible contract files that define additional required behavior.
Data may determine the requested answers; it does not silently impose conventions,
implementation style, process order, or penalties. Include graded constraints and
negative-penalty grounds in the contract as well as positive requirements.

The contract may leave diagnosis and implementation to the solver. It must still
define acceptance: input family, outputs, error behavior, precision, and any resource
bounds that grading actually enforces. Exactness is allowed when stated. Otherwise
accept semantically valid alternatives rather than the reference's incidental choices.

Hidden seeds may choose evaluation inputs within that contract. They must not be
secrets the solver needs to recover an answer. Necessary rules and source data must
be visible at the relevant solve or execution stage.

## 2. Choose complexity appropriate to the task

Choose from documented generalization, stateful reasoning, interacting boundaries,
reconciliation, supported representation variants, performance, counterfactuals, and
cross-component repair. See HARDNESS.md for the conditions attached to each.

There is no required number of mechanisms, stateful component, branch count, or
score-lowering dependency. Do not select a central field merely because one mistake
there would erase most of the reward. Complexity must serve the actual task.

For each candidate, record:

- the instruction clause and named contract section;
- the observable outcome and a case that distinguishes correct from incorrect work;
- an independently derived expected result;
- a valid alternate implementation and how the checks accept it;
- likely specification, grader, or runtime confounders to review.

## 3. Keep specification, data, solution, and checks aligned

For a binary-format task, a useful design record is a documented rule, an encoder,
and a decoder consistent with that rule. Other archetypes need their own appropriate
forward calculation and independent expected-result method, not an artificial inverse.

| Format candidate | Contract detail | Outcome to exercise |
|---|---|---|
| Packed selector | Bit positions, widths, reserved bits | Correct mode and field decoding |
| Running state | Initial value, update, reset, ordering | Correct values across boundaries |
| Delta coding | Signedness, accumulation, overflow rule | Correct reconstructed sequence |
| Dictionary reference | Table construction and lookup semantics | Correct referenced values |
| CRC | Algorithm, covered bytes, rejection behavior | Valid acceptance and invalid rejection |
| Variant layout | Version, offsets, supported alternatives | Correct handling of each supported layout |

Seeded parameters that affect behavior must be documented or determined by an
explicit rule over visible inputs. Provide a small worked example when it clarifies
the rule; do not ship the answers for evaluated cases.

Implement the reference from the contract. Build expected results independently,
including rounding and boundary calculations. Copying the reference's decisive
logic into the verifier makes shared errors harder to detect. Agreement between
independent implementations is useful evidence, not a proof by itself.

Regenerate affected fixtures whenever the contract or generator changes. Check the
actual bytes against the contract, including any held-out input generator. A passing
round-trip can conceal mutually cancelling encoder/decoder mistakes.

## 4. Grade distinct outcomes with meaningful partial credit

Register each deterministic check once with the existing signed integer scale
`{5, 3, 1, -1, -3, -5}`. Recompute `reward.toml` as `0.5 / positive total` for
each channel. Preserve the full `task.toml` and `judge.toml` schemas.

Choose weights according to outcome importance. Do not add checks or redistribute
weight to force a partial solver below a target score. There is no required easy/hard
weight ratio, model gap, or process/outcome percentage quota in this recipe.

Exercise a near-correct submission and inspect each lost contribution. Distinguish
genuine downstream errors from several checks charging for one unchanged fact.
Exact-match requirements can be legitimate; they still need a partial-credit review.
Local count conventions are review aids, not evidence that a task is hard or fair.

Negative checks must test disclosed violations and avoid punishing permitted work.
Do not copy a standard list of penalties into every archetype. Generalization failures,
empty files, missing return codes, and different helper names are not automatically
evidence of cheating. Avoid duplicate penalties across channels.

Use deterministic tests for persisted state. A trajectory-only judge can't support
positive `state_change` credit. Positive `final_answer` credit requires an explicit,
task-relevant final-answer deliverable and actual judge access to it. Positive
`trajectory` credit is only for a necessary action stated in the contract and
observed in the trace, not a preferred route or a self-report. See
[Judge QC](../Input_Bundle_QC/04_Judge_QC.md).

## 5. Record traceability without treating it as proof

Use `solution/requirements.toml` as an internal audit index when required by the
authoring workflow. It is not part of Harbor's required task schema. Map positive
checks and penalties to their actual instruction or named-contract grounds.

Review the mappings semantically. A quote appearing in `instruction.md` does not
prove that it imposes the mapped requirement. A literal absent from the prompt may
be a correctly calculated answer; a literal present in a sample may still be an
unstated output convention. Read the whole contract and the decisive check logic.

Keep `solution/TRUTH.md` consistent with the final bundle. Describe the derivation,
expected outcomes, signed scoring, and pitfalls. Record measured scores only with
their actual evidence and channel scope; keep calibration/release records external.

## 6. Run shared static QC during generation

From `Terminal_2.0_Harbor_Harness`, with `BUNDLE` replaced by the bundle path:

```bash
python Input_Bundle_QC/run_qc.py BUNDLE
```

Use this command for static approval only. It can't prove solvability, semantic
fairness, or runtime success. If the runner is missing, record static QC as not run.

Complete all six semantic gates in [Starter.md](../Input_Bundle_QC/Starter.md),
including independent expected calculations and valid alternate implementations.
Resolve checker discrepancies against the actual contract; scripts do not override it.

## 7. Collect runtime and release evidence separately

Confirm the intended Harbor version, `linux/amd64`, and shipping configuration before
running. The reported client target is 0.23 while local documentation describes 0.24;
verify the target explicitly. Do not automatically upgrade the toolchain or count
an unconfirmed local version as target evidence.

Use `exe_copy.py` tests-only runs to diagnose deterministic grading, no-work behavior,
stub scores, and owner-only file permissions. Preserve their commands and results.
These copies change the judged channel and may change network/runtime setup. They
are diagnostics, not full shipping-configuration evidence or calibration runs.

Release requires runtime evidence on the intended configuration, including both
scoring channels and valid trajectory evidence, plus completed semantic review.
Retain per-check results, outputs, logs, configuration, bundle identity, and unresolved
feedback status. An execution error is not a score; missing evidence is not success.

Complete manual Step 10 (runtime) and Step 11 (alignment) in the Final checklist
against the exact shipping revision. Keep the reviewer sign-off and underlying evidence
outside the bundle. Missing or mismatched evidence blocks release.

## 8. Authoring sign-off

- [ ] Every graded outcome and penalty is grounded in the instruction/named contracts.
- [ ] Required answers are derivable from visible material; evaluated answers are not leaked.
- [ ] Fixtures, independent expectations, reference, and valid alternate implementation agree.
- [ ] Partial credit, signed weights, duplicate observations, and penalties reviewed.
- [ ] Shared static QC and all semantic gates completed with evidence.
- [ ] Runtime evidence matches the intended version, platform, and shipping configuration.
- [ ] Manual runtime and alignment sign-off recorded for the exact shipping revision.
- [ ] Any difficulty tier is labeled proposed until eligible repeated runs calibrate it;
      any numerical PO target is confirmed against the original contract.
