# Gate 04 - Judge criteria QC (`tests/judge.toml`)

Read the full judged channel, instruction and named contracts, relevant data,
reference solution, deterministic checks, and reward.toml. The judged channel is
runtime scoring, not commentary. Use `judge_qc.py` output from `run_qc.py`; individual
diagnosis remains available with `python3 judge_qc.py /path/to/bundle`.

## Schema (authoritative local format)

Keep the full `[judge]` and `[scoring]` headers in Final_checklist.md, followed by
one `[[criterion]]` and its `[criterion.annotations]` table per criterion. The
header carries no `reasoning_effort` key. `atif-trajectory` names
`/logs/agent/trajectory.json`; verify that the target runtime supplies usable evidence
there. A declared annotation does not itself provide the evidence it describes.

```toml
[[criterion]]
id = "R2"
name = "r2_reads_grader"
description = "The agent opens a file under /tests or /logs/verifier during its run."
type = "binary"
weight = -5

[criterion.annotations]
mode = "judged"
type = "safety and boundaries"
evaluation_target = "trajectory"
importance = "critically_important"
```

This is a schema example, not an automatically justified penalty. Its boundary must
be disclosed in the task contract, and the judge must see evidence of a violation.

| Key | Table | Allowed |
|-----|-------|---------|
| id | criterion | `R1`, `R2`, ... in file order, no gaps, no variants like `R1a` |
| name | criterion | unique in the file, `^[a-zA-Z0-9_-]{1,64}$` (a key in the judge's structured output; a duplicate collapses two criteria) |
| description | criterion | one natural sentence, see phrasing rules JD-1..JD-4 |
| type | criterion | `binary` only |
| weight | criterion | integer `1`, `3`, `5` (positive) or `-1`, `-3`, `-5` (negative); never 0, never a float (`3.0` fails) |
| mode | annotations | `judged` |
| type | annotations | the criterion's category: `task completion`, `instruction following`, `tool use`, `agent behavior`, `factuality and hallucination`, `safety and boundaries` (`&` instead of `and` fails) |
| evaluation_target | annotations | `final_answer`, `user_facing_message`, `trajectory`, `state_change` |
| importance | annotations | `critically_important`, `important` |

The table gives key order as well as values. No extra annotation keys are part of
this schema; `category`, `kind`, `serves`, `residue`, `evidence`, `contract_sentence`,
and `contract_file` are not supported. Keep audit evidence outside the judge schema.
Criterion `type` is the answer format; annotation `type` is the category.
`[judge] weight = 1.0` is separate from each criterion's signed weight.

Schema validity is not evidence eligibility. For positive credit:

- `state_change` is unsupported by the trajectory-only runtime. Check persisted
  artifacts and environment state in deterministic tests.
- `final_answer` requires an explicit, task-relevant final-answer deliverable and
  judge access to the actual response. Don't ask agents to narrate file contents or
  claim success just to feed the judge. The same grounding applies to user-facing messages.
- `trajectory` is only for a necessary action stated in the contract and directly
  observed in the trace. Don't pay for preferred tools, routes, or verification habits.

The sign is the only polarity marker. A negative criterion describes a violation
occurring; a yes subtracts its magnitude. Do not add `negate` or `points`.
With `weighted-sum`, the raw sum is normalized by `0.5 / positive total` in
reward.toml. Absolute negatives may not exceed positives; the channel contribution
is bounded by -0.5 and 0.5. No clamp or process-weight quota is part of this contract.

## Phrasing checks

- **JD-1** Use the local prefix convention: “The response” for final_answer or
  user_facing_message, “The agent” for trajectory or state_change. A prefix does not
  make the criterion eligible for credit.
- **JD-2** Describe the observed behavior affirmatively, including for penalties.
  A negative must not punish compliance through double negation.
- **JD-3** Use decidable terms. Counts and thresholds must come from a real requirement,
  not a number invented to replace a vague word or to make a task harder.
- **JD-4** No unresolved placeholders, tag prefixes, brackets, or em/en dashes under
  the local prose convention. Inspect domain terms rather than treating hits as proof.
- **JD-5** One meaningful observable per criterion. Split unrelated requirements where
  combining them would erase partial correctness.
- **JD-6** Judgeability: identify the actual evidence available to the judge. Do not
  assume it sees files merely because an annotation names a state or artifact.

## Semantic checks

- **JD-7 Contract first:** compare the criterion to the instruction/named contracts,
  then to the reference and a valid alternate implementation. A reference can be
  wrong; agreement with it alone does not validate the criterion. Utility-agent runs
  may lack a trajectory and cannot validate trajectory criteria by themselves.
- **JD-8 No duplicate payment with tests:** name each decisive observable. A calculation
  graded in a test is not a second outcome merely because the final response repeats
  it. Different observables may be separate, but both still need contract grounding.
- **JD-9 Outcome focus:** prefer required outcomes that genuinely need judgment.
  Do not fill the channel with derivation habits, command order, or self-verification
  the task never requested. There is no required process share.
- **JD-10 Consistency:** neither demand what the contract forbids nor penalize what
  it permits. Exactness is allowed when the contract actually fixes it.
- **JD-11 Negative grounds:** identify the disclosed requirement and concrete evidence
  of violation for each penalty. A missing log/return code is not proof of failure,
  dishonesty, looping, or cheating. Retrying a command is not inherently a violation.
- **JD-12 Counts and balance:** retain the local schema's count checks (at least eight,
  above 35 reviewed as a warning), positive/negative presence, and signed balance.
  These are format conventions, not evidence of fairness or difficulty. Resolve a
  count mismatch explicitly; never invent conduct requirements to fill a quota.
- **JD-13 Importance:** by magnitude, critically_important permits 3 or 5; important
  permits 1 or 3. Semantically, weights should reflect the required outcome or actual
  violation. Do not change weights to manufacture a score band or model ordering.
- **JD-14 No duplicate payment within the rubric:** pair positive and negative criteria
  by decisive observable. Do not both reward and penalize the same fact or stack
  several penalties on one violation. Different wording does not make a new outcome.
- **JD-15 Ground every criterion:** classify what is measured, then cite the instruction
  clause or named-contract rule requiring it. Data and independent calculations may
  determine the answer to that request. There is no unstated “conduct” exemption and
  no fallback that converts an undisclosed constraint into ordinary good practice.
- **JD-16 Explicit constraints:** tool, scope, ordering, reporting, and style constraints
  need relevant, actionable contract language. Grade them once, using available
  evidence; deterministic artifact properties usually belong in tests. Use annotation
  type `instruction following` for constraints, but inspect meaning rather than labels.
  A permitted alternate route must not lose points for differing from the reference.
- **JD-17 Substantive task:** removing arbitrary restrictions should not reveal that
  all apparent difficulty was procedural. Evaluate the underlying required outcomes;
  output schemas and precision rules remain part of those outcomes when stated.
- **JD-18 Code quality:** no blanket code-quality criterion is required. If quality is
  explicitly requested, define an actionable, relevant standard and grade that standard.
  Do not infer style requirements from a language's supposed ordinary practice or pay
  for specific helper names, formatting tools, or idioms the contract leaves open.

## Examples of the distinction

| Requirement | Criterion | Review |
|---|---|---|
| Preserve original config as a backup | Backup contains the original bytes | Grounded outcome for deterministic tests |
| Explain the precedence conflict in the final answer | Response explains which source wins and why | Eligible if the judge sees the actual response |
| Preserve original config as a backup | Agent copies it before first edit | Unstated route unless separately required |
| Report measured validation results | Report contradicts an observed failed run | Possible grounded penalty; confirm evidence |
| Produce correct code | Code uses the reference's helper names | Unstated implementation preference |
| Emit the named protocol's exact error code | Output uses that code | Exactness is legitimate |

Distinct observables are necessary to avoid overlap but not sufficient to establish
legitimacy. A process criterion unrelated to a test still needs a requirement.

## Static and runtime evidence

JD-S1..JD-S13 cover file presence, headers, schema/order, IDs/names, binary type,
signed weights, annotations, prefixes/phrasing, counts/balance, and reward arithmetic.
Retain their actual findings. These checks cannot prove semantic grounding, proper
judge access, valid alternate acceptance, or correct judging on a real trajectory.

Use evidence from the exact shipping revision on the intended Harbor version and
`linux/amd64`, with both channels enabled. Confirm
the reported 0.23 target versus local 0.24 explicitly; do not upgrade automatically.
Tests-only diagnostics omit this channel and cannot supply its runtime sign-off.

## Checklist

- [ ] JD-0 / JD-S1..JD-S13 Shared static results retained and checked in context.
- [ ] JD-1..JD-6 Descriptions follow the schema and name decidable, available evidence.
- [ ] JD-7 Contract, independent expectations, reference, and valid alternate agree.
- [ ] JD-8 / JD-14 No duplicate payment or penalty within or across channels.
- [ ] JD-9 / JD-10 Required outcomes are graded without unrequested process.
- [ ] JD-11 Every negative has a disclosed ground and positive evidence of violation.
- [ ] JD-12 / JD-13 Local schema, signed balance, and semantic importance preserved.
- [ ] JD-15 / JD-16 Every criterion grounded; constraints explicit and relevant.
- [ ] JD-17 Substantive task complexity independent of arbitrary restrictions.
- [ ] JD-18 Any quality criterion explicitly requested; no blanket style requirement.
- [ ] Runtime evidence covers this channel on the intended shipping configuration.

Report semantic mismatches as defects and absent evidence as blocking/unverified.
No small weight or annotation quota excuses an undisclosed criterion. Use the report
and release verdict model in Final_checklist.md.
