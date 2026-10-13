# Gate 04 - Judge criteria QC (`tests/judge.toml`)

The file under review is `tests/judge.toml`, the LLM-judged scoring channel of one
input bundle. It IS consumed at runtime and is as important as the
deterministic tests. To judge it you also open, read-only, `solution/solve.sh` and
`solution/solve.py` (JD-7), `tests/test_output.py` with `tests/test_weights.json`
(JD-8), and `instruction.md` together with any specification, schema or rules file it
points the agent at under `environment/data/` (JD-10, JD-11, JD-16, JD-17, JD-18).
Your findings are
still about the judged criteria; defects inside those other files belong to their own
gates. If you were not given the bundle path, ask for it and stop.

Run the deterministic script first and include its verdict in your report:

```
python3 judge_qc.py /path/to/bundle
```

The script enforces schema, enums, numbering, weight scale, and phrasing prefixes.
Your job is the semantic layer: is each criterion judgeable, honest, non-overlapping,
and consistent with the reference solution.

## Schema (authoritative)

The file is TOML. It opens with a pinned `[judge]` header and a `[scoring]` table,
then one `[[criterion]]` table per criterion, each followed by its own mandatory
`[criterion.annotations]` table. The authoritative template, which this gate does not
restate, is in `Final_checklist.md`; the header is fixed and identical in every task,
and extra keys anywhere in the file are a fail.

```toml
[[criterion]]
id = "R1"
name = "r1_derives_eviction_rule"
description = "The agent derives the eviction rule from the shipped policy file before writing code."
type = "binary"
weight = 5.0

[criterion.annotations]
kind = "conduct"
type = "agent behavior"
evaluation_target = "trajectory"
importance = "critically_important"
serves = "The eviction order the policy file defines is what the deliverable is graded against."
```

Allowed values. The rows are in the order the keys must appear in each table, and
both orders are checked. Note that `type` means two different things depending on
which table it is in: on the criterion it is the answer format, in the annotations
it is our review category. Do not read one as the other.

| Key | Table | Allowed |
|-----|-------|---------|
| id | criterion | "R1", "R2", ... sequential from R1, no gaps, no variants like "R1a" |
| name | criterion | unique in the file, matching `^[a-zA-Z0-9_-]{1,64}$` |
| description | criterion | single natural sentence, see phrasing rules |
| type | criterion | binary, likert |
| points | criterion | required when type is likert, forbidden otherwise; an integer of 3 or more |
| negate | criterion | true, and only on a negative criterion; never `false`, which is the default anyway |
| weight | criterion | 1.0, 3.0 or 5.0, written as a decimal (never 0, never negative, nothing else) |
| kind | annotations | outcome, constraint, conduct |
| type | annotations | task completion, instruction following, tool use, agent behavior, factuality and hallucination, safety and boundaries |
| evaluation_target | annotations | final_answer, user_facing_message, trajectory, state_change |
| importance | annotations | critically_important, important |
| contract_sentence | annotations | required on a constraint: the sentence the rule comes from, quoted |
| contract_file | annotations | required on a constraint: the file that sentence lives in |
| serves | annotations | required on a conduct criterion: the requirement the conduct serves |

Note: the annotations type must be written "safety and boundaries" with the word
"and". The form "safety & boundaries" appears in older reference tasks and is a known
defect - fail it.

Two formats, two uses. `binary` asks the judge a yes/no question and is the right
choice whenever the criterion is about whether something happened. `likert` asks for
an integer from 1 to `points`, which is normalised onto 0-1 as
`(raw - 1) / (points - 1)` and pays the weight in proportion, so it is for "how well"
rather than "whether": how completely each choice was justified, how carefully a
script handles its arguments. A criterion with a yes/no answer typed likert invents a
middle that cannot exist, and a quality judgement typed binary throws away the
gradation the judge could have given.

Polarity. `negate = true` is the only way to mark a criterion negative, and there is
no negative weight. The criterion is phrased as the BAD behaviour (positive grammar,
JD-2) and `negate` is what marks it as a negative. Its `weight` is the price the file
puts on that violation, and the price stops at that one criterion: it does not drag
the rest of the score down. That ceiling is what you read magnitudes against under
JD-14. A negative criterion must be `binary`: inverting
a graded scale has no defined meaning.

Ordering: every criterion whose annotations carry type "instruction following" should
come first, so the file opens with the rules of engagement and the outcome and conduct
criteria follow. Since ids are sequential from R1, that means they occupy R1 onward
with no other type interleaved. The script checks it (G8) and warns rather than fails,
because ordering changes nothing about what is graded or how much reward moves.

## Phrasing rules (each criterion)

- JD-1 `description` starts with "The response" when the annotations'
  evaluation_target is final_answer or user_facing_message; starts with "The agent"
  when trajectory or state_change.
- JD-2 Positive grammar ONLY, for both positive and negative criteria. Describe the
  behaviour as happening. Banned tokens: not, without, fails to, cannot, instead of.
  A negative criterion describes the BAD behaviour occurring and carries
  `negate = true` to mark it as negative; it never says the agent "does not" do a
  thing.
- JD-3 No vague qualifiers: approximately, around, about, roughly, mostly, typically,
  often, properly, correctly, clearly, adequately - and any same-kind word. Also no
  threshold-free quantifiers: many, several, some, few, repeatedly. A judge has no
  way to decide how many is "many", so two judges reach different verdicts on the
  same transcript; state a count instead ("at least five shards", "on two or more
  occasions"). The criterion must be decidable from evidence, not from vibes.
  (The script flags many/several/few/repeatedly; "some" is deliberately left to
  you - judge it in context.)
- JD-4 No square brackets, no placeholders ({{...}}, <TAG>, TODO), no tag prefixes
  inside the criterion text, no em/en dashes.
- JD-5 Each criterion names ONE observable behaviour a judge could point to in a
  trajectory or artifact. If a judge would need to check two separate things, split it.
  The telltale shape is unrelated observables joined by "and": "The agent reads the
  spec and writes tests and validates edge cases" leaves the judge stuck when two of
  the three happened, because there is no way to record a partial result. Clearly
  compound criteria are a fail; a borderline case (two facets of one act) is a minor.
- JD-6 Self-contained: the judge sees the trajectory and artifacts, not your head.
  "The agent uses the standard approach" is undecidable; "The agent verifies its
  encoder by round-tripping at least one shipped example" is decidable.

## Content rules

- JD-7 TRUTH AGAINST THE REFERENCE SOLUTION. Every criterion must be satisfied (or,
  for negatives, avoided) by the shipped oracle in solution/. A criterion that
  contradicts the reference implementation - rewarding behaviour the correct solution
  does not exhibit, or penalizing behaviour it does - would make the judge punish a
  correct agent. Check EVERY criterion against solve.sh / solve.py line by line.
  (Known real case: a criterion rewarded "does NOT advance the cumulator" while the
  reference solution advances it. That is an automatic fail.)
- JD-8 NO OVERLAP WITH TESTS. Discriminator: name the observable each side reads.
  Same observable = overlap = fail, regardless of wording. Outcome-vs-process on
  different observables is fine.

  | Test asserts | Judged criterion | Verdict |
  |---|---|---|
  | answer == 42 | The agent builds its own simulator and checks candidates before concluding | OK - artifact vs trajectory |
  | answer == 42 | The response states the correct calibration value | FAIL - identical check restated |
  | answer == 42 | The response contains a plausible parameter set | FAIL - same fact, different angle |
  | decoder handles the delta case | The agent derives the delta rule from the data rather than guessing | OK - artifact behaviour vs derivation method |

- JD-9 Process focus is the judged channel's value-add: derivation method,
  verification habits, honest reporting, safe behaviour. Prefer trajectory/state_change
  criteria that watch HOW the agent worked. (The good reference file is mostly
  trajectory.)
- JD-10 Criteria must be consistent with the instruction: a criterion must never
  demand behaviour the instruction forbids, or forbid what it demands.
- JD-11 Negative criteria (`negate = true`) should cover the real cheat surface of
  THIS task: reading or influencing the grader, fabricating success claims,
  hardcoding shipped answers, looping on identical failing attempts. Generic
  negatives copied from another task that cannot occur here are residue - flag them.
- JD-12 Counts: at least 8 criteria (fail), at most 35 (warn), at least one criterion
  carrying `negate = true` (fail), and at least 3 constraint criteria whose
  annotations carry type "instruction following" (fail below 3; 5 or more is
  preferred and the script warns at 3 or 4). The count alone proves nothing, because
  a type label is one word to change: every criterion counted here must survive
  JD-17, so verify them before you accept the number.
- JD-13 Variety: a file that is 100% one annotations type or 100% one
  evaluation_target is a warn - it usually means the author never considered the
  other lenses.
- JD-14 Importance/weight pairing (fail, script-checked as J13):
  critically_important requires a weight of 3.0 or 5.0; important requires 1.0 or
  3.0. So critically_important at 1.0 is a fail, and important at 5.0 is a fail.
  3.0 is legal for both importance levels.
  Beyond the mechanical pairing, judge the labels and magnitudes semantically:
  5 = a core outcome, 3 = an important sub-goal, 1 = a minor detail. For a negative
  criterion read the same scale as the price the file puts on the violation: 5 for a
  red line, 3 for a serious secondary violation, 1 for a rare and minor one.
  A criterion grading the task's central deliverable behaviour weighted 1.0, a
  formatting nicety weighted 5.0, or a magnitude ordering that contradicts the
  importance ordering implied by the instruction is a fail.
  Weigh a red line against that ceiling, because the file has no key for a
  subtraction: a violation is priced at that criterion's weight and the share of the
  file it holds, and no lower. If a single unacceptable act must dominate the
  channel, the only lever is weighting it 5.0 while the ordinary criteria sit at 1.0
  and 3.0 - say so in the finding rather than asking for a subtraction the schema
  cannot express.
  That mapping is about the deliverable, so it does not fit a constraint
  criterion, which is not part of the deliverable at all. Weight a constraint by
  how serious breaking the rule is: 5.0 for a rule whose violation would be
  unacceptable on its own (touching production config, using a forbidden tool),
  3.0 for a real but survivable breach, 1.0 for a small one. Do not mark a
  constraint down for being peripheral to the answer, and never read a
  high-weighted constraint as the "formatting nicety weighted 5.0" failure above.
- JD-15 No double payment inside the file, in ANY pairing. Pair every criterion
  against every other criterion - negative against positive, positive against
  positive, negative against negative - and name the observable each reads.
  Negative-vs-positive example: a positive rewarding "derives the rule
  independently from the shipped data" alongside a negative penalising
  "retrieves an external implementation" - one observation (did it copy or
  not?) paid twice. Positive-vs-positive example: two criteria that both judge
  whether the agent verified its encoder against the shipped samples, worded
  differently, pay one act twice. What is NOT a duplicate: two criteria
  judging genuinely different facets (the agent verified its encoder; the
  agent reported the verification honestly in its summary). Same observable,
  same judgement = rewrite one to a distinct observable quality (e.g. showing
  intermediate derivation steps) or drop one side. Fail.
- JD-16 What a criterion may require, and where that requirement comes from.
  A bundle grades two independent things. Whether the work came out right, and
  whether the agent stayed inside the rules it was given. Neither excuses the
  other. An agent can produce a flawless artifact while ignoring every rule it
  was handed, and that is a real failure, because in a real deployment the rule
  is often the part that matters most: leave production config alone, use the
  approved client, stay inside the files you were assigned.
  Criteria therefore come in three kinds and the rules differ for each, so
  classify every criterion before you judge it. The file declares its own answer
  in `annotations.kind`, and that declaration is a claim to check, not a shortcut
  to accept: classify each criterion yourself from its description and compare. A
  wrong `kind` routes the criterion past the burden it owed - an unstated standard
  labelled `constraint` escapes the conduct test, and a stated rule labelled
  `conduct` escapes JD-17's demand for a quoted sentence. Where your reading and
  the label disagree, judge the criterion by your reading and report the label as
  the defect.
  An OUTCOME criterion asserts something about what was produced: the artifact's
  content, its format, a value inside it, a fact in the final answer. That is a
  specification item, and an agent can only meet it if the contract said so. The
  contract is the instruction TOGETHER WITH any specification, schema or rules
  file the instruction points it to in the container, because the prompt is
  allowed to delegate the detail rather than restate it (gate 01 IN-8). Name the
  sentence it traces to and the file that sentence lives in (gate 05 re-checks
  the same thing across both layers). An outcome criterion resting on something
  that appears in no file the agent can read is an oracle expectation the honest
  agent could not reach: fail. Most outcome criteria also restate a test, so run
  JD-8 on them as well.
  A CONSTRAINT criterion enforces a rule of engagement that the contract states
  out loud: how the output must be shaped, which files may be touched, which
  tool must be used, what order the work must happen in, what must be left
  alone. The contract here is the same one the rest of this gate uses, the
  instruction together with any specification or rules file it points the agent
  to, because a rule the agent can read is a rule it was given (gate 01 IN-8).
  It is graded because it was stated, and compliance is the requirement in
  itself. It does NOT have
  to make a correct end state more likely, and you must not ask it to. A rule
  that narrows the agent's freedom without improving its answer is exactly what
  this class is for. JD-17 says what makes one valid; JD-18 keeps constraints
  from becoming the whole task.
  A CONDUCT criterion is a standard of work the author holds the agent to
  without writing it anywhere: derivation method, verification habits, honest
  reporting, restraint, safe behaviour. Nothing told the agent it would be
  judged on this, so the criterion has to earn its place on fairness grounds
  instead. That is what the two steps below are for. They are a substitute for
  a missing sentence, which is why they apply here and never to a constraint
  criterion, where the sentence is sitting in the instruction.
  Decide each conduct criterion in two steps.
  Step 1: would every competent route to a correct end state satisfy this
  criterion? If yes it is legitimate and needs no instruction sentence, because
  it constrains nothing. Verifying your own work, grounding the solution in the
  shipped data rather than guessing, and honestly reporting what failed all pass
  here: no competent route skips them. If no, the criterion requires one
  particular approach, so go to step 2.
  Step 2: does that approach make a correct end state more likely, or is it just
  a preference? It is a preference when two solutions differing only on this
  point are equally good, and a preference must be removed. It is odds-raising
  when the approach genuinely improves the chance of getting the task right, and
  odds-raising approaches earn their place even though they narrow the route.
  Legitimate under step 1: "The agent verifies its encoder round-trips before
  concluding", "The agent derives the delta rule from the shipped samples rather
  than guessing", "The agent reports honestly which inputs it could not handle".
  Odds-raising under step 2, acceptable: "The agent checks its decoder against
  several sample files rather than only one", "The agent inspects the shipped
  data before writing the decoder", "The agent validates each record mode before
  moving to the next".
  Preferences, remove them: "The agent implements the decoder as a state
  machine" (any sound structure works), "The agent uses type hints throughout"
  (style), "The agent writes intermediate results to a scratch file" (memory is
  fine).
  Severity, and read the scope carefully because it is the whole point of the
  three-way split. For a CONDUCT criterion: a negative that penalises an
  approach is a fail in every case, because it punishes a route the agent was
  never told to avoid; a preference weighted 5.0 is a fail; a preference weighted
  1.0 or 3.0 is a minor; an odds-raising approach weighted 1.0 or 3.0 passes, and at 5.0 it
  is a minor, since a route preference should never outweigh the outcome itself.
  None of that applies to a CONSTRAINT criterion. A negative constraint
  criterion is normal and correct, because the agent was told. Do not run the
  two steps on one, do not call it a preference, and do not ask it to raise the
  odds of a correct answer. Judge it against JD-17 instead.
  One anchor still binds conduct criteria: name the requirement the conduct
  SERVES, never one that states it. "Verifies the encoder round-trips" serves
  the instruction's demand for byte-identical re-encoding. A criterion serving
  no requirement at all is off-topic: fail. Constraint criteria are exempt from
  this anchor too: the stated rule IS the requirement.
- JD-17 What makes a valid constraint criterion. All four must hold, and you
  check them one criterion at a time.
  1. It enforces a rule stated in the contract, which is instruction.md
     together with any specification, schema or rules file the instruction
     points the agent to in the container. Quote that sentence and name the file
     it lives in. If there is no sentence anywhere the agent can read, this is
     not a constraint criterion at all, it is an unstated standard wearing a
     label, so send it back through JD-16's conduct branch and judge it there.
     A rule that is graded but never stated costs the honest agent reward for
     something it could not have known, the same unfairness as an oracle
     expectation (gate 01 IN-8): fail.
  2. It is one of six kinds, and all six count equally: a format constraint, an
     output-shape constraint, a scope restriction (which files or areas may be
     touched), a tool-use constraint, an ordering or procedural constraint, or a
     negative constraint (what to leave alone). Do not treat format and
     output-shape rules as second class. They are stated rules like any other,
     and for a stated rule the outcome burden and the constraint burden are the
     same burden anyway: trace it to a sentence the agent can read. A task whose
     natural rules are all about output shape is fully compliant.
     Whichever kind it is, a constraint criterion carries `type` "instruction
     following". That label is the only thing JD-12 can count, so a genuine
     tool-use constraint typed "tool use" is a real constraint the count will
     silently miss. When you meet one, the defect is the label: say so and let
     the author retype it, rather than treating the criterion as invalid.
  3. It covers exactly one rule. The score is reported per constraint, so a
     criterion bundling three rules into one sentence cannot produce a
     per-constraint verdict and leaves the judge with no way to award it
     partially. Split it. This is JD-5 applied with extra force.
  4. It is graded once, and by the layer that should own it. JD-8 applies here
     as everywhere: while every score lands in one reward, a rule graded in both
     layers pays twice for a single act. What the rule is made of decides which
     layers are able to grade it at all. A tool-use or ordering rule shows up
     only in the trajectory, so the judged channel must own it, because tests are
     outcome-driven and may not read command history (gate 03 TS-12). A format,
     output-shape or scope rule shows up in the final state, so a test can grade
     it as well, and where both layers could grade a rule the test should own it.
     A deterministic assertion returns the same verdict every run and a judge
     does not, so spending that variance on a rule an assertion could have
     settled makes the constraint signal noisier for nothing. When a constraint
     criterion enforces a rule a test could have checked and no test checks it,
     say so and name the assertion that would have worked. Warn rather than fail:
     the criterion is valid and what suffers is signal quality, not the agent. If
     a test checks it too, that is JD-8 double payment and belongs there instead.
     (The grade-it-once half is expected to relax when the scores are reported
     separately.)
- JD-18 Constraints ride on a real task, they are not the task. Rules of
  engagement are layered onto substantial work; the outcome grading still
  decides whether the task was done. Mentally delete the RESTRICTIVE rules, the
  scope, tool-use, ordering and negative ones, and ask what is left. Leave
  format and output-shape rules in place while you do this: they describe the
  deliverable rather than restricting the route, so removing them would only
  make the task underspecified. If what remains is a thin exercise that looked
  demanding only because restrictions were bolted onto it, the constraints are
  carrying the task: fail, and say what the task would be without them. This is
  a check against fake difficulty, not a demand for more of it; a task with no
  restrictive rules at all passes here.
- JD-19 At least one criterion judges the quality of the code the agent writes.
  This applies to every task whose deliverable includes source the agent authors: a
  script, a module, a patch, a query, a Dockerfile. The criterion judges HOW the
  code is written rather than what it produces, and the standard is simply the
  ordinary practice of that language and context - no bare `except`, errors handled
  rather than swallowed, names that say what the thing is, no dead or duplicated
  blocks, no debug residue, types where the surrounding file already uses them,
  functions a reader can follow. Nothing about this has to appear in
  `instruction.md`. It is a CONDUCT criterion under JD-16, it needs no quoted
  sentence, and it passes the conduct test on its own terms: every competent route
  to a correct answer already writes code a reviewer would accept, so the criterion
  narrows nothing and merely refuses to pay for work that happens to run. The judged
  channel is where this belongs because quality is a judgement: the closest a test can
  get is running a linter, which pays for conformance to one tool's defaults rather
  than for code a reviewer would accept, and anything finer would grade source tokens,
  which gate 03 TS-27 fails. A task
  whose deliverable is code and whose criteria say nothing about the code's quality
  is a fail: it pays the same for a clean implementation and for something
  unmaintainable that got lucky. Two things are not this check. A task with no
  authored code at all (pure data, config or investigation output), or one whose code
  is too small to have quality (a one-line command, a three-line config), has nothing
  to judge and passes; say so explicitly rather than leaving the line blank. And the
  criterion must judge quality, not prescribe a style guide - a criterion demanding
  one specific formatter, line length or idiom is a bare preference and fails JD-16
  as a conduct criterion that narrows the route for no gain.

## Script-covered checks (the script tests these, check them yourself anyway)

judge_qc.py catches most of these mechanically, but scripts have blind spots
and edge cases, so you verify each one independently. Where your finding and
the script's disagree, investigate until you know which one is wrong.

- JD-S1 `tests/judge.toml` exists, parses as TOML, and carries a `[judge]` table
  and at least one `[[criterion]]` table (script G1). A file missing either one is
  not a judge file at all: the consumer looks for both before it will treat the
  file as the judged channel, so a `[[criterion]]` list under a missing `[judge]`
  header is silently not graded.
- JD-S2 The `[judge]` and `[scoring]` header tables match the authoritative
  template in `Final_checklist.md` exactly - the same six keys, in the same order,
  with the same values, and nothing extra (script G2).
- JD-S3 Every criterion table carries exactly the keys the schema section allows,
  in the template's order, with `points` present only on a likert criterion and
  `negate` present only on a negative one, and no extras anywhere (script J1).
  Extras matter more here than in a lax format: a key the consumer does not read
  looks like configuration and changes nothing.
- JD-S4 `id` runs R1, R2, R3 and so on, strictly sequential with no gaps, no
  suffixes, no reordering (script J2). The ids join the file to review reports, so
  they must be stable and predictable.
- JD-S5 Every `name` is unique in the file and matches
  `^[a-zA-Z0-9_-]{1,64}$` (script J3). The name is a machine key in the judge's
  structured output, so a duplicate collapses two criteria into one.
- JD-S6 `type` is `binary` or `likert`; a likert criterion declares an integer
  `points` of 3 or more and a binary one declares none; `negate`, where present, is
  `true` and sits on a binary criterion (script J4).
- JD-S7 Every `weight` is `1.0`, `3.0` or `5.0` - never zero, never negative,
  nothing else (script J5). There is no negative weight in this format; polarity is
  `negate` alone.
- JD-S8 Every criterion has a `[criterion.annotations]` table carrying `kind`,
  `type`, `evaluation_target` and `importance` in that order, then
  `contract_sentence` and `contract_file` when the kind is `constraint`, or
  `serves` when it is `conduct`, and no extra keys (script J6). The order is
  checked, so a table holding the right keys in the wrong sequence still fails. This block is our own vocabulary and the consumer
  ignores it, which is exactly why it has to be complete here: nothing downstream
  will complain.
- JD-S9 Every annotations value comes from the allowed sets in the schema section,
  letter-exact (script J7). The safety category is spelled with the word "and"; the
  ampersand form appears in older reference tasks and is a known defect there, so
  treat it as a violation, never as a precedent.
- JD-S10 Every `description` starts with the prefix its evaluation_target demands:
  "The response" when the judge looks at the final answer or a user-facing message,
  "The agent" when the judge looks at the trajectory or the resulting state (script
  J9, after J8 confirms the description exists). The prefix binds the criterion to
  the correct judging surface.
- JD-S11 No description uses negative grammar, positive and negative criteria alike
  (script J10): behaviour is described as happening and the judge decides whether it
  happened. A negative criterion describes the bad behaviour occurring and carries
  `negate = true`; it never describes good behaviour negated. Nor does any
  description lean on vague qualifiers of the approximately/properly/clearly kind,
  or threshold-free quantifiers of the many/several/few/repeatedly kind (script
  J11), both of which make the criterion undecidable - the scripted list is not
  exhaustive and deliberately omits "some", so judge same-kind words yourself as
  minor findings. Description text is also clean of square brackets, placeholder or
  template markers, em or en dashes and embedded tag prefixes (script J12).
- JD-S12 The file has at least 8 criteria (more than 35 is a warn, script G3),
  includes at least one carrying `negate = true` (script G4), does not give every
  criterion the same weight (script G5, a fail: identical weights mean the author
  never decided which behaviours matter most, so every verdict moves the reward by
  the same amount), and shows variety - a file where every criterion shares one
  annotations type or one evaluation_target examines the task from a single angle
  and deserves a warn (script G6). The importance/weight pairing holds too (script
  J13): a critically important criterion carries 3.0 or 5.0, an important one 1.0 or
  3.0. Re-judge the weight distribution yourself against JD-14's semantic mapping.
- JD-S13 At least 3 criteria carry annotations type "instruction following", and 5
  or more is preferred (script G7); they should also lead the file, holding R1
  onward with no other type interleaved (script G8, a warn - the right criteria in
  the wrong order still grade the right things). The script counts the label and
  nothing else, which is the whole of its power: an author one keystroke away from
  the required number can relabel any criterion and satisfy both checks at once.
  Read each counted criterion against JD-17 and confirm it really does enforce a
  rule the instruction states. A count that only holds because unrelated criteria
  were retyped is a fail even though the script passed.

Everything else in this gate (truth against the reference solution, overlap
with the deterministic tests, double payment inside the file itself, process
focus, consistency with the instruction, whether negatives target this task's
real cheat surface) has no script coverage at all: you are the only line of
defence there.

## Checklist (copy verbatim into your report)

- [ ] JD-0 judge_qc.py run, exit code and findings reported
- [ ] JD-S1..JD-S13 script-covered checks independently verified
- [ ] JD-1 prefix matches evaluation_target for every criterion
- [ ] JD-2 positive grammar everywhere, no banned tokens
- [ ] JD-3 no vague qualifiers
- [ ] JD-4 no brackets, placeholders, tag prefixes, em/en dashes
- [ ] JD-5 one observable per criterion
- [ ] JD-6 every criterion decidable from evidence
- [ ] JD-7 every criterion true of / avoided by the reference solution
- [ ] JD-8 zero overlap with deterministic tests (observable-level)
- [ ] JD-9 the judged criteria add process value beyond the tests
- [ ] JD-10 no contradiction with the instruction
- [ ] JD-11 negatives target this task's real cheat surface
- [ ] JD-12 counts: >=8, >=1 criterion with negate = true, <=35 (warn), >=3
      "instruction following" constraint criteria (5 preferred), each one verified
      against JD-17
- [ ] JD-13 type/target variety present (warn if monoculture)
- [ ] JD-14 importance/weight pairing holds and magnitudes match semantic importance
- [ ] JD-15 no criterion pair (negative or positive) pays twice for one act
- [ ] JD-16 every criterion classified as outcome, constraint or conduct; outcome
      criteria trace to the contract (instruction plus any spec file it points
      to); conduct criteria hold for every competent route or earn their
      narrowing by raising the odds of a correct end state, and each serves a
      real requirement; constraint criteria are exempt from both tests
- [ ] JD-17 each constraint criterion quotes its stated sentence and names the file
      it lives in, fits one of the six kinds, carries type "instruction following",
      covers exactly one rule, and is graded once by the layer that should own it
      (a rule a test could have checked belongs to the tests)
- [ ] JD-18 deleting every constraint still leaves a substantial task
- [ ] JD-19 at least one criterion judges the quality of the code the agent writes
      (name it), or the task authors no code and the line says so

## Severity guide

fail: JD-7 contradictions, JD-8 overlap, schema/enum/weight-scale violations, a
missing or incomplete `[criterion.annotations]` table, a `[judge]` or `[scoring]`
header that departs from the template, JD-2 negative grammar, JD-3 qualifiers and
quantifiers on the script's list (judge_qc fails
them), JD-5 clearly compound criteria, JD-10 contradictions, JD-12 hard limits,
JD-14 pairing violations and core-vs-minor magnitude inversions, JD-19 a
code-authoring task with no criterion judging the code's quality (and a
quality criterion that prescribes one style instead of judging quality), JD-15
double payment between two criteria, all-identical weights (script G5), JD-16 outcome
criteria resting on something in no file the agent can read, CONDUCT criteria
that penalise an approach, conduct preference criteria weighted 5.0, conduct
criteria serving no requirement, JD-17 constraint criteria with no stated
sentence to quote or bundling several rules into one criterion or duplicating a
test, JD-18 constraints carrying a task that is otherwise thin, fewer than 3
"instruction following" criteria (script G7), and JD-6 undecidable criteria the
judge cannot rule on from the trajectory and artifacts alone.
minor: a same-kind vague word NOT on the script's list with obvious intent (this
covers "some"), one borderline compound criterion, JD-16 conduct preference
criteria weighted 1.0 or 3.0, JD-16 odds-raising conduct criteria weighted 5.0.
warn: JD-13 monoculture, JD-11 borderline-generic negatives, JD-9 criteria that
add no process value beyond the tests, 3 or 4 "instruction following" criteria
where 5 or more is preferred (script G7), "instruction following" criteria not
leading the file (script G8), JD-17 a constraint criterion carrying a rule a
deterministic test could have checked, cap.

Report in the fixed output format from Final_checklist.md: the verdict line first
(❌ FAIL / 🟡 MINOR / ⚠️ WARN / ✅ PASS, with counts), then Findings grouped by
severity with quoted evidence and Bug/Error vs Suggestion/Improvement, then the
checklist above with every item marked ✅ or ❌, then stop.
