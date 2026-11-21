# Hardness: outcome-based complexity and evidence

Difficulty should come from solving the stated task correctly. A low reward alone
does not establish difficulty, solvability, grader correctness, or model ordering.
This guide proposes complexity candidates; it does not certify a calibrated set.

Use [GENERATOR_TRAP_RECIPE.md](GENERATOR_TRAP_RECIPE.md) for authoring and
[Specificity QC](../Input_Bundle_QC/06_Specificity_QC.md) for semantic review.
The existing filename is `HARDNESS.md`; use that case in links.

## 1. What counts as genuine difficulty

The instruction and the agent-visible contracts it names define required behavior.
Shipped data can determine the requested answers through computation, inspection,
or experiments that the task calls for. It cannot create an unstated output
convention, process requirement, style preference, or penalty.

A valid alternate implementation must earn the same reward for the same required
outcomes. Internal helper names, command order, reference wording, and extra
self-tests are not requirements merely because the reference uses them.
Exact bytes, keys, error classes, exit codes, ordering, and tolerances are legitimate
when the instruction or a named contract actually specifies them.

Hidden evaluation inputs may vary values and combinations within the stated input
family. They may not introduce undisclosed rules. A small worked example can clarify
the contract without revealing the evaluated answers; it is not a universal mandate.

## 2. Evidence eligibility comes before difficulty claims

For each failure used as evidence of task difficulty, retain all of the following:

1. **Instruction clause:** quote the requirement and any named contract section it
   delegates to. Explain why the failing check measures that requirement.
2. **Independent expected calculation:** derive the expected result correctly from
   the visible contract and inputs, including units, precedence and rounding. Do not
   copy the reference output or reuse the grader's decisive calculation as proof.
3. **Valid alternate implementation:** exercise a materially different correct
   implementation on the relevant cases. Show that permitted choices are accepted.
   Agreement is corroboration, not proof that both implementations lack a shared bug.
4. **Per-check failure:** identify the check, signed weight, observed result, expected
   result, and its contribution to the reward. An aggregate score is insufficient.
5. **Output and trace evidence:** retain the artifacts and execution evidence that
   explain the failure. Distinguish task mistakes from missing logs, judge failures,
   timeouts, file-access problems, and infrastructure errors.
6. **Resolved feedback:** confirm there is no known unresolved feedback affecting the
   check, contract, answer key, or run. Record the reviewed revision and resolution.

Exclude affected observations from clean calibration while any of these is missing.
Mark them unresolved or diagnostic, rather than reclassifying them as hard examples.
Repair and rerun affected cases; a prose explanation does not validate an old score.

`solution/requirements.toml` can index this review. It is an internal audit aid,
not a Harbor schema requirement or an authority over `instruction.md`.
A matching substring or a resolved check name does not prove semantic coverage.

## 3. Historical observations are diagnostic only

Retire historical failure rates and causal claims as authoring evidence. Use old
runs to locate defects, not to pick mechanisms, assign tiers, or prescribe model
ordering or a score gap. Model comparisons need eligible paired evidence, repeated
runs, and uncertainty appropriate to the sampling design. Even clean observational
comparisons don't establish that a design pattern caused a score difference.

No full composite reward in an observed run does not prove that a task is unsolved
in general, impossible, or broken. A low score can reflect a task error, a grader
defect, a mismatch in requirements, or an execution problem; diagnose it per check.
Missing return codes are missing evidence, not proof that a command failed.

Client-flagged tasks are defect-review material. Their failure rates do not validate
the mechanisms below, and this guide assigns no measured efficacy to those mechanisms.
Clean calibration claims are withheld until the eligibility review and reruns exist.

## 4. Keep three measurements separate

**Mean fractional reward** averages the declared reward over runs. Preserve signed
penalties and channel weights when reporting it; do not silently clip or binarize it.
State whether the value is a composite, test-channel, or judged-channel result.

**Full success probability** concerns a separately defined binary event, such as all
required outcomes being met. Define that event before measuring it. A composite
maximum is not automatically equivalent to semantic correctness.

**pass@k** concerns at least one success among k attempts under a stated evaluation
protocol. Define success, attempts, sampling, and aggregation. One run per model per
task supplies observed single-run outcomes, not a repeated-attempt estimate for each
task and not pass@8. A fractional score must not be relabeled pass@1.

For illustration only: if N binary checks were independent and each succeeded with
probability 0.9, the probability that **all** succeed would be `0.9^N`. The expected
mean of those equally weighted checks would still be 0.9. Real checks can be
dependent and differently weighted; this toy calculation is not a hardness model.

## 5. Outcome-based complexity candidates

These are design hypotheses to test, not ranked or measured difficulty levers.
Use only candidates that fit the requested work and can pass the eligibility review.

### Generalization within a documented input family

Require a reusable implementation that handles fresh identifiers, values, and
combinations under the same contract. State the interface, input family, and
required behavior. Independently validate held-out fixtures and expected results.
Accept all implementations that satisfy the contract, including alternate layouts.

### Stateful reasoning across records

Make an outcome depend on earlier events, boundary resets, carry rules, or ordered
updates. Specify the state semantics and tie-breaks. Include cases that distinguish
local transformations from correct stateful behavior, with inspectable expected traces.

### Interacting constraints and boundary cases

Combine documented rules whose interactions require reasoning: precedence, signed
limits, duplicate resolution, or validation of a near-valid input. Pair valid and
invalid cases to check both acceptance and rejection. Grade the specified result;
an unspecified exception class or message is not part of that result.

### Reconciliation across outputs

Require detail and aggregate outputs to agree under stated arithmetic and rounding.
Independently compute the totals. Score distinct outcomes without repeatedly charging
for the same observation. Inspect how a local mistake affects downstream results.

### Variants of a supported representation

Exercise documented reorderings, encodings, container layouts, or read-only inputs.
State which differences are permitted and which bytes must be preserved. Reject a
variant fixture if it relies on an interface or format the contract never promised.

### Performance with correct results

Require both correctness and a disclosed performance property at a stated scale.
Specify the measurement protocol and relevant platform/resource assumptions. Repeat
measurements on the target environment and assess variability before choosing bounds.
An arbitrary time limit or machine mismatch is not evidence of algorithmic difficulty.

### Counterfactual calculations

Ask for outcomes under explicitly defined changes to the input or rules. Each branch
must be derivable from the same visible contract, with an independently checked answer.
Give separate credit for distinct branch outcomes; do not multiply duplicate checks
merely to depress a score.

### Cross-component diagnosis and repair

Require a repair whose observable effects span components or interfaces. State the
required behavior and identify authoritative contracts while leaving diagnosis to the
solver. Preserve regression cases and test valid alternate repairs behaviorally.
File count and code length alone do not establish complexity.

## 6. Grading discipline

- Use the existing signed weight schema. Choose weights for the importance of the
  required outcomes and violations, not to force a model into a score band.
- Preserve meaningful partial credit. Probe a near-correct submission and identify
  what each lost point measures; avoid repeated payment for the same fact.
- Ground negative penalties in disclosed requirements too. Missing evidence is not
  affirmative evidence of a violation, and a stub is not automatically a cheat.
- Judge outcomes where possible. A process rule must be explicit, relevant, and
  supported by evidence; a process-weight allowance cannot legitimize an unstated rule.
- Treat check-count limits as local review conventions, not universal hardness laws.
  Neither extra checks nor larger weights demonstrate more difficult reasoning.
- Keep semantic validity separate from arithmetic normalization. A maximum of 1.0 on
  paper does not prove a correct implementation can attain it in the shipping harness.

## 7. Proposed structural tiers: uncalibrated

| Provisional tier | Structural target to investigate |
|---|---|
| Easy | A focused outcome with few interacting documented rules. |
| Medium | Several interacting cases, boundaries, or reconciliation requirements. |
| Hard | Stateful or cross-component reasoning plus documented generalization. |
| Expert | Deeper interacting dependencies, diagnosis, or measured performance work. |

These are proposed authoring targets, not empirical reward bands or calibrated labels.
Adding a candidate does not establish a tier. Do not invent numerical cutoffs, minimum
model gaps, score floors, or task-mix quotas from these descriptions.

Any purchase-order (PO) bands, mix, or aggregate targets must be confirmed against the
original contract, with its revision, metric, population, and evaluation protocol cited.
This guide does not assert that any numerical PO band has been confirmed. If the
original contract is unavailable or ambiguous, record the target as unconfirmed.

## 8. Calibration and release

1. Finish contract, answer-key, alternate-implementation, and per-check review first.
2. Run [shared static QC](../Input_Bundle_QC/Starter.md) via `run_qc.py`.
   Static success permits further evaluation; it is not a release verdict.
3. Collect runtime evidence on the intended Harbor version, `linux/amd64`, and shipping
   configuration. Verify the reported 0.23 target against local 0.24 explicitly;
   do not upgrade automatically or infer compatibility from a local version.
4. Keep tests-only copies labeled diagnostic. They omit the judged channel and may
   alter networking or runtime setup, so they do not establish full release readiness.
5. Repeat model runs under a recorded protocol. Report counts, paired observations,
   variation, exclusions, and uncertainty; distinguish the three metrics in section 4.
6. Review failures against the eligibility checklist. Change task complexity only for
   substantive reasons, then rerun the changed revision rather than tuning quotas.
7. Store semantic and both-channel runtime evidence outside the bundle, bound to its
   exact shipping revision. Complete the manual sign-off in the Final checklist.

Manual release sign-off is separate from static approval. Without runtime and semantic
review evidence there is no release PASS, and without eligible repeated model runs
there is no clean difficulty calibration claim.
