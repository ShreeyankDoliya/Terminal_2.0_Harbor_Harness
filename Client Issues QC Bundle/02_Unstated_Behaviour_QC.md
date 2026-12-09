# Gate 02 - Unstated behaviour QC

Review `instruction.md`, `tests/test_output.py`, `tests/judge.toml`, and
`solution/requirements.toml` for behaviours that the grader enforces but the
instruction never states. This gate closes client Item 2 (CL-11, CL-18) in
[Final_checklist.md](Final_checklist.md). Use the findings from
`run_qc.py item2_qc.py` as leads. Static matching cannot establish that a check
and an instruction clause mean the same thing; open the quoted sentence in
context and confirm it imposes the requirement the check reads.

## Grounding rule

The instruction and the named agent-visible contracts define what the agent
must do. A check may compare an answer against a value computed from data, but
it cannot grade a convention, extra step, or style choice the agent was never
told. The rule applies to both scoring channels (`test_output` and `judge`) and
to both weight signs: a positive check without instruction grounding grades
unstated behaviour, and a negative check without grounding penalises conduct
the agent could not avoid.

Read instruction coverage in both directions. Forward, every graded behaviour
and every penalty must trace to an instruction clause or a named contract the
instruction references. Backward, every acceptance the instruction promises
must be either checked or recorded as verified by inspection; the solver may
be left to make a diagnosis, but the graded acceptance requirements cannot be
left open (CL-18). No percentage allowance or process quota substitutes for
this coverage.

## Internal requirement manifest

`solution/requirements.toml` is an author-side audit index. Harbor does not
require it, the agent never sees it, and a matching quote inside it does not
by itself establish that a check is grounded; the quote only locates where to
read the instruction. Treat a missing manifest as an audit gap in local review
rather than a Harbor-level failure.

```toml
schema_version = "1.0"

[[requirement]]
id = "REQ-01"
statement = "Each stated clause maps to a graded check or a verified acceptance."
instruction_quote = "Every report must match exactly, byte for byte."
observable = "artifact_content"
graded_by = ["report_bytes_match", "R1"]
```

The schema uses the five keys in the order above. Identifiers follow the
sequential `REQ-01` pattern. Observable values are drawn from
`{final_state, artifact_content, response, process}`; a value outside that set
makes the requirement unreviewable. Entries of `graded_by` name a registered
test (the module-level `criteria.<name>(weight=...)` call) or a judge
criterion by `id` or `name`. A substring match for the quote is only a lookup
step; read the surrounding sentence to confirm the instruction imposes the
behaviour the check reads.

## Manifest integrity

- **I2-1 Review mapping available:** the manifest parses and declares at least
  one requirement. Missing manifest surfaces as a WARN with the hand-mapped
  CL-11 note; an unparseable file or one that declares no requirements is a
  FAIL because downstream coverage checks cannot run against it.
- **I2-2 Quotes present in instruction:** every `instruction_quote`, after
  normalisation (curly quotes folded, Markdown emphasis stripped, whitespace
  collapsed, case folded), appears as a substring of the normalised
  instruction. A quote that does not resolve this way breaks the audit trail;
  read the raw sentence to confirm whether the instruction was edited after
  the manifest was written or the quote was drafted from a different file.
- **I2-5 References resolve:** every `graded_by` entry resolves to a
  registered test, a judge criterion `id`, or a judge criterion `name`. An
  unresolved name is a FAIL because the requirement claims a check that does
  not exist in this bundle; the mapping should cite the current revision, not
  a prior one.

## Graded coverage

- **I2-3 Positive coverage:** every positive-weight test and every positive
  judge criterion is claimed by at least one requirement. A claim establishes
  that the graded behaviour, including its target observable, is traceable to
  an instruction clause. A positive check without a claim grades unstated
  behaviour until proven otherwise; record the clause in the manifest or
  classify the check as a reference-only diagnostic.
- **I2-4 Penalty grounds:** every negative-weight test and every negative
  judge criterion is claimed. CL-11 covers penalty grounds explicitly, so a
  negative check without a disclosed requirement is treated the same as an
  unstated positive check: the agent is held responsible for behaviour that
  was not described. Review the instruction for the specific conduct the
  penalty names, and either ground it or remove it.

## Instruction clarity

- **I2-6 Open cases:** scan the instruction for language that leaves a graded
  case open. OPEN_STRONG phrases such as `settled by neither (...) the spec
  (...)`, `not specified by the specification`, `left open`, or `deciding how
  (...) is part of the task` make a graded acceptance unreviewable and FAIL
  on sight. Client Item 2 cites `4ef4340d` and `11750b7a`: in those tasks,
  the instruction said eight situations were "settled by neither the
  specification nor its companion notes" while a graded test required one
  specific treatment, and one test even contradicted the spec sentence "Must
  be 0x00 0x00 0x00". OPEN_SOFT phrases (`up to you`, `at your discretion`,
  `any reasonable`, `your choice`, `you may choose`) WARN; confirm that the
  graded behaviour under them is pinned by a named contract or that the
  grader treats all permitted alternatives as equivalent.

## Named contracts

- **I2-7 Contract names present:** every `.md` document the grader or judge
  names must appear in the instruction, the environment image, or
  `task.toml`'s declared artifacts. A grader that references
  `output_contract.md`, `schema.md`, or `truth.md` without the agent ever
  seeing the name routes the agent to a file it cannot locate. Open the raw
  test strings and judge descriptions, then confirm each name appears in the
  normalised corpus or is a declared artifact; a name that fails both lookups
  is a FAIL.

## Invariant loops

- **I2-8 Invariant loops short-circuited:** scan every `for` and `while` in
  `tests/test_output.py` for an early `return`, `continue`, or `break` guarded
  by an `if` body, and FAIL when a subsequent `AugAssign` or `Assign` mutates
  state the invariant was supposed to accumulate. The instruction trigger is an
  `INVARIANT_LOOP` phrase (`every pass`, `each phase`, `on each iteration`,
  `regardless of`, `without exception`, `always runs/increments/records`,
  `in all cases`, `unconditional(ly)`, `every time`, and the parallel
  `step/record/row/entry/item/cycle/loop/batch/window` variants). When the loop
  carries an early exit but no later mutation, WARN so the reviewer can confirm
  the exit does not skip state the instruction promises. Client case
  `4e2f6925` shipped a carry-count loop at `tests/test_output.py:1514-1523`
  that returned early on zero residue before incrementing the counter, so
  every pass through the three phases silently skipped a stage the spec
  required; the early exit is now the first signal we flag on this class.

## Checklist

- [ ] `solution/requirements.toml` parses, declares at least one requirement,
      and uses the five-key schema with sequential REQ ids and legal
      observable values (I2-1, I2-2).
- [ ] Every `instruction_quote` resolves in the normalised instruction, with
      the surrounding sentence imposing the behaviour the mapped check reads
      (I2-2, I2-3).
- [ ] Every positive-weight test and every positive judge criterion is
      claimed by a requirement; targets match the observable allowed for each
      criterion kind (I2-3).
- [ ] Every negative-weight test and every negative judge criterion is
      claimed, with the penalty grounded in an instruction clause (I2-4).
- [ ] Every `graded_by` name resolves to a registered test or a judge
      criterion by id or name (I2-5).
- [ ] The instruction contains no OPEN_STRONG phrase that leaves a graded
      acceptance open; OPEN_SOFT phrases are either pinned by a named
      contract or accepted by equivalent-answer logic (I2-6).
- [ ] Every `.md` document referenced by a test string constant or a judge
      criterion description is named in the instruction or shipped as a
      declared artifact (I2-7).
- [ ] Every `for`/`while` loop in `tests/test_output.py` governed by an
      invariant phrase runs its state mutation on every iteration; early
      `return`/`continue`/`break` guards do not skip the mutation (I2-8).

Report established mismatches as defects and missing evidence as unverified
or blocking. Use the [Final_checklist.md](Final_checklist.md) verdict model.
Do not downgrade a semantic mismatch because a matching substring was found
in the manifest; the audit index is a lookup aid, not grounding in itself.
