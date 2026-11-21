# Gate 06 - Specificity and evidence QC

Read `instruction.md`, its named agent-visible contracts, relevant inputs,
`tests/test_output.py`, `tests/judge.toml`, `tests/reward.toml`, and the internal
requirement mapping. Use the traceability results from `run_qc.py` as review leads.
Static matching cannot establish that a requirement and a check mean the same thing.

## Grounding rule

The instruction and named contracts define behavior. Data determines requested
answers under those rules. A check may therefore compare against a computed value
that appears nowhere verbatim, but cannot invent an output convention, extra work,
process order, style requirement, or penalty. This applies to both scoring channels
and both weight signs. Exactness is valid when actually stated.

Two correct implementations taking different permitted routes must receive the same
reward for the same required outcomes. A process rule needs a relevant explicit
requirement and evidence; there is no percentage allowance for unrequested conduct.
Do not add criteria or rewrite requirements merely to meet a process/outcome quota.

## Internal requirement manifest

`solution/requirements.toml` is an author-side audit index. It is not a required
Harbor task file, not agent-facing authority, and not proof of coverage. The local
review workflow may require it; missing internal review material is an audit gap,
not evidence that Harbor cannot load the bundle.

```toml
schema_version = "1.0"

[[requirement]]
id = "REQ-01"
statement = "Write the reconciled ledger to /app/out/ledger.json with one object per settlement."
instruction_quote = "Write the reconciled ledger to /app/out/ledger.json"
observable = "artifact_content"
graded_by = ["ledger_exists", "ledger_rows_match_reference"]
```

The local schema uses these five keys in order, sequential `REQ-01` IDs, and
`observable` values `final_state`, `artifact_content`, `response`, or `process`.
`graded_by` identifies tests or criterion IDs. A quote must be read in context:
the example's short quote alone does not establish “one object per settlement.”
For delegated requirements, quote the instruction's delegation and record the named
contract section and its actual rule in the semantic review. Do not add unsupported
fields to a manifest schema just to express this evidence.

## Specificity checks

- **SP-1 Review mapping available:** internal mapping parses and identifies the
  reviewed revision. Resolve missing review material before release.
- **SP-2 Entries well formed:** identifiers, statements, quotes, observables, and
  check references follow the local mapping schema.
- **SP-3 Semantic grounding:** a substring match only locates a quote. Verify that
  the full sentence and any invoked contract really impose the mapped requirement.
- **SP-4 Forward coverage:** enumerate actual requirements and verify their decisive
  checks and fixtures. A resolving name is not proof that the behavior is exercised.
- **SP-5 Test grounding:** every positive test measures a requested outcome. Cite
  the requirement separately from the data/calculation producing its expected value.
- **SP-6 Criterion grounding:** every positive judged criterion serves a requirement;
  no reference process, extra verification, or preferred phrasing is silently graded.
- **SP-7 Distinct observations:** avoid duplicate payment across channels. A broad
  requirement can have distinct sub-outcomes; inspect observables rather than treating
  a repeated requirement ID as proof of duplication.
- **SP-8 References resolve:** each named checker exists in the reviewed revision.
- **SP-9 Penalty grounding:** map every negative check/criterion to a disclosed rule
  and evidence of its violation. A correct alternate implementation must not trigger it.

## Outcomes and constraints

- **OC-1 Target matches evidence:** annotations describe the actual judging surface.
  Confirm that surface is available to the judge on the target configuration.
- **OC-2 Process legitimacy:** every process criterion is explicitly requested,
  relevant, and observable. No percentage cap can cure an unstated criterion.
- **OC-3 Outcome coverage:** required outcomes have meaningful checks. No minimum
  share of outcome annotations proves this, and no quota justifies filler criteria.
- **OC-4 Outcome versus route:** do not grade “inspected before editing” when the
  requirement only asks for a correct artifact. Phrase scans are leads, not verdicts.
- **OC-5 Reference independence:** helper names, layout, wording, argument order,
  and code idioms remain open unless the contract genuinely fixes them.
- **OC-6 No unrequested work:** self-tests, extra validation, work logs, cleanup,
  and final-message content require a stated requirement before they can affect reward.

## Exactness and partial credit

- **EX-1 Expected literals:** classify each exact comparison as a stated convention
  or a derived answer. Independently calculate derived answers; do not require their
  text to appear in the input or treat a substring match as semantic validation.
- **EX-2 Code tokens:** behavioral equivalence must pass where implementation choices
  are open. A required public interface can be exact; an incidental helper cannot.
- **EX-3 Partial correctness:** compute the score for near-correct outputs and inspect
  independent facts versus genuine dependencies. Container size is not a semantic
  test, and there is no universal maximum number of elements in a comparison.
- **EX-4 Contract strictness:** match stated messages, classes, keys, order, exit
  codes, precision, and byte rules exactly where required. Else accept permitted
  alternatives. Do not normalize away distinctions the contract makes meaningful.

## Reward and runtime

- **RW-1 Arithmetic:** preserve signed weights and set each channel weight to
  `0.5 / positive total`. This yields an arithmetic maximum, not proof of fairness.
- **RW-2 Documentation:** stated weights, totals, and score claims match the files
  and their evidence. Distinguish diagnostic, composite, and calibrated observations.
- **RW-3 Reproducible target:** verify image digest, declared platform, dependencies,
  and intended Harbor version against the actual runtime evidence. Pins alone are
  not execution evidence. Confirm reported 0.23 versus local 0.24 explicitly.
- **RW-4 Attainability:** show why compliant work, including a valid alternate
  implementation, can earn full reward. Tests-only oracle success does not validate
  the judged channel. No observed composite maximum is not proof of impossibility.

## Evidence eligibility and release

Before attributing a failed check to genuine difficulty, retain its instruction
clause, correct independent expected calculation, valid alternate implementation,
per-check result/weight, output and trace evidence, and resolution of all known
relevant feedback. Missing return codes are missing evidence, not proof of failure.
Exclude unresolved observations from clean calibration; repeated model runs are
needed for calibration under a defined metric and protocol.

Record manual Step 10 runtime and Step 11 alignment sign-off on the exact shipping
revision. Keep the underlying evidence outside the bundle. Static matching and
tests-only diagnostics can't replace alignment review or runtime verification with
both channels enabled on the intended Harbor version and `linux/amd64`.

## Checklist

- [ ] SP-1..SP-3 Internal mapping available and quotes semantically reviewed.
- [ ] SP-4..SP-8 Both-way coverage and distinct observables verified in actual logic.
- [ ] SP-9 Every penalty grounded and correct alternatives protected.
- [ ] OC-1..OC-6 Evidence targets, outcomes, and any explicit constraints reviewed;
      no arbitrary process/style rule or quota-driven requirement.
- [ ] EX-1..EX-4 Derived answers independently checked, exactness contract-matched,
      alternate implementations accepted, and partial-credit effects computed.
- [ ] RW-1..RW-4 Signed arithmetic, documentation, target runtime, and attainability
      supported by evidence rather than normalization alone.
- [ ] Known relevant feedback resolved; unresolved failures excluded from calibration.
- [ ] Runtime and alignment evidence retained externally for manual sign-off.

Report established mismatches as defects and missing evidence as unverified/blocking.
Use Final_checklist.md's verdict model. Do not downgrade a semantic mismatch because
it falls below a weight allowance or because a substring check passed.
