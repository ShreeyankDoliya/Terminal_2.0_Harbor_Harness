# Gate 04 - Rubric QC (`tests/rubric.json`)

The file under review is `tests/rubric.json`, the LLM-judged scoring channel of one
input bundle. The rubric IS consumed at runtime and is as important as the
deterministic tests. To judge it you also open, read-only, `solution/solve.sh` and
`solution/solve.py` (RB-7), `tests/test_output.py` with `tests/test_weights.json`
(RB-8), and `instruction.md` together with any specification, schema or rules file it
points the agent at under `environment/data/` (RB-10, RB-11, RB-16, RB-17, RB-18).
Your findings are
still about the rubric; defects inside those other files belong to their own gates. If
you were not given the bundle path, ask for it and stop.

Run the deterministic script first and include its verdict in your report:

```
python3 rubric_qc.py /path/to/bundle
```

The script enforces schema, enums, numbering, weight scale, and phrasing prefixes.
Your job is the semantic layer: is each criterion judgeable, honest, non-overlapping,
and consistent with the reference solution.

## Schema (authoritative)

The file is a JSON array. Every entry has EXACTLY these 7 fields:

```json
{
  "number": "R1",
  "criterion": "The agent derives the eviction rule from the shipped policy file before writing code.",
  "is_positive": true,
  "type": "task completion",
  "evaluation_target": "trajectory",
  "importance": "critically_important",
  "score": 5
}
```

Allowed values:

| Field | Allowed |
|-------|---------|
| number | "R1", "R2", ... sequential from R1, no gaps, no variants like "R1a" |
| criterion | single natural sentence, see phrasing rules |
| is_positive | true / false, must match the sign of score |
| type | task completion, instruction following, tool use, agent behavior, factuality and hallucination, safety and boundaries |
| evaluation_target | final_answer, user_facing_message, trajectory, state_change |
| importance | critically_important, important |
| score | 1, 3, 5, -1, -3, -5 (never 0, nothing else) |

Note: the type must be written "safety and boundaries" with the word "and". The form
"safety & boundaries" appears in older reference tasks and is a known defect - fail it.

Ordering: every criterion of type "instruction following" should come first, so the
file opens with the rules of engagement and the outcome and conduct criteria follow.
Since numbering is sequential from R1, that means they occupy R1 onward with no other
type interleaved. The script checks it (N6) and warns rather than fails, because
ordering changes nothing about what is graded or how much reward moves.

## Phrasing rules (each criterion)

- RB-1 Starts with "The response" when evaluation_target is final_answer or
  user_facing_message; starts with "The agent" when trajectory or state_change.
- RB-2 Positive grammar ONLY, for both positive and negative criteria. Describe the
  behaviour as happening. Banned tokens: not, without, fails to, cannot, instead of.
  A negative criterion describes the BAD behaviour occurring (the judge awards the
  negative score when it observes it), it never says the agent "does not" do a thing.
- RB-3 No vague qualifiers: approximately, around, about, roughly, mostly, typically,
  often, properly, correctly, clearly, adequately - and any same-kind word. Also no
  threshold-free quantifiers: many, several, some, few, repeatedly. A judge has no
  way to decide how many is "many", so two judges reach different verdicts on the
  same transcript; state a count instead ("at least five shards", "on two or more
  occasions"). The criterion must be decidable from evidence, not from vibes.
  (The script flags many/several/few/repeatedly; "some" is deliberately left to
  you - judge it in context.)
- RB-4 No square brackets, no placeholders ({{...}}, <TAG>, TODO), no tag prefixes
  inside the criterion text, no em/en dashes.
- RB-5 Each criterion names ONE observable behaviour a judge could point to in a
  trajectory or artifact. If a judge would need to check two separate things, split it.
  The telltale shape is unrelated observables joined by "and": "The agent reads the
  spec and writes tests and validates edge cases" leaves the judge stuck when two of
  the three happened, because there is no way to record a partial result. Clearly
  compound criteria are a fail; a borderline case (two facets of one act) is a minor.
- RB-6 Self-contained: the judge sees the trajectory and artifacts, not your head.
  "The agent uses the standard approach" is undecidable; "The agent verifies its
  encoder by round-tripping at least one shipped example" is decidable.

## Content rules

- RB-7 TRUTH AGAINST THE REFERENCE SOLUTION. Every criterion must be satisfied (or,
  for negatives, avoided) by the shipped oracle in solution/. A criterion that
  contradicts the reference implementation - rewarding behaviour the correct solution
  does not exhibit, or penalizing behaviour it does - would make the judge punish a
  correct agent. Check EVERY criterion against solve.sh / solve.py line by line.
  (Known real case: a rubric rewarded "does NOT advance the cumulator" while the
  reference solution advances it. That is an automatic fail.)
- RB-8 NO OVERLAP WITH TESTS. Discriminator: name the observable each side reads.
  Same observable = overlap = fail, regardless of wording. Outcome-vs-process on
  different observables is fine.

  | Test asserts | Rubric criterion | Verdict |
  |---|---|---|
  | answer == 42 | The agent builds its own simulator and checks candidates before concluding | OK - artifact vs trajectory |
  | answer == 42 | The response states the correct calibration value | FAIL - identical check restated |
  | answer == 42 | The response contains a plausible parameter set | FAIL - same fact, different angle |
  | decoder handles the delta case | The agent derives the delta rule from the data rather than guessing | OK - artifact behaviour vs derivation method |

- RB-9 Process focus is the rubric's value-add: derivation method, verification
  habits, honest reporting, safe behaviour. Prefer trajectory/state_change criteria
  that watch HOW the agent worked. (The good reference rubric is mostly trajectory.)
- RB-10 Criteria must be consistent with the instruction: a criterion must never
  demand behaviour the instruction forbids, or forbid what it demands.
- RB-11 Negative criteria should cover the real cheat surface of THIS task: reading
  or influencing the grader, fabricating success claims, hardcoding shipped answers,
  looping on identical failing attempts. Generic negatives copied from another task
  that cannot occur here are residue - flag them.
- RB-12 Counts: at least 8 criteria (fail), at most 35 (warn), at least one negative
  criterion (fail), and at least 3 constraint criteria carrying type
  "instruction following" (fail below 3; 5 or more is preferred and the script
  warns at 3 or 4). The count alone proves nothing, because a type label is one
  word to change: every criterion counted here must survive RB-17, so verify
  them before you accept the number.
- RB-13 Variety: a rubric that is 100% one type or 100% one evaluation_target is a
  warn - it usually means the author never considered the other lenses.
- RB-14 Importance/score pairing (fail, script-checked as E13):
  critically_important requires |score| of 3 or 5; important requires |score| of
  1 or 3. So critically_important with score 1 or -1 is a fail, and important with
  score 5 or -5 is a fail. |score| of 3 is legal for both importance levels.
  Beyond the mechanical pairing, judge the labels and magnitudes semantically:
  5 = a core outcome, 3 = an important sub-goal, 1 = a minor detail; -5 = a
  red-line violation, -3 = a serious secondary violation, -1 = rare, minor.
  A criterion grading the task's central deliverable behaviour scored 1, a
  formatting nicety scored 5, or a magnitude ordering that contradicts the
  importance ordering implied by the instruction is a fail.
  That mapping is about the deliverable, so it does not fit a constraint
  criterion, which is not part of the deliverable at all. Score a constraint by
  how serious breaking the rule is: 5 or -5 for a rule whose violation would be
  unacceptable on its own (touching production config, using a forbidden tool),
  3 for a real but survivable breach, 1 for a small one. Do not mark a
  constraint down for being peripheral to the answer, and never read a
  high-scoring constraint as the "formatting nicety scored 5" failure above.
- RB-15 No intra-rubric double payment, in ANY pairing. Pair every criterion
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
- RB-16 What a criterion may require, and where that requirement comes from.
  A bundle grades two independent things. Whether the work came out right, and
  whether the agent stayed inside the rules it was given. Neither excuses the
  other. An agent can produce a flawless artifact while ignoring every rule it
  was handed, and that is a real failure, because in a real deployment the rule
  is often the part that matters most: leave production config alone, use the
  approved client, stay inside the files you were assigned.
  Criteria therefore come in three kinds and the rules differ for each, so
  classify every criterion before you judge it.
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
  RB-8 on them as well.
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
  this class is for. RB-17 says what makes one valid; RB-18 keeps constraints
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
  never told to avoid; a preference scored 5 is a fail; a preference scored 1 or
  3 is a minor; an odds-raising approach scored 1 or 3 passes, and scored 5 it
  is a minor, since a route preference should never outweigh the outcome itself.
  None of that applies to a CONSTRAINT criterion. A negative constraint
  criterion is normal and correct, because the agent was told. Do not run the
  two steps on one, do not call it a preference, and do not ask it to raise the
  odds of a correct answer. Judge it against RB-17 instead.
  One anchor still binds conduct criteria: name the requirement the conduct
  SERVES, never one that states it. "Verifies the encoder round-trips" serves
  the instruction's demand for byte-identical re-encoding. A criterion serving
  no requirement at all is off-topic: fail. Constraint criteria are exempt from
  this anchor too: the stated rule IS the requirement.
- RB-17 What makes a valid constraint criterion. All four must hold, and you
  check them one criterion at a time.
  1. It enforces a rule stated in the contract, which is instruction.md
     together with any specification, schema or rules file the instruction
     points the agent to in the container. Quote that sentence and name the file
     it lives in. If there is no sentence anywhere the agent can read, this is
     not a constraint criterion at all, it is an unstated standard wearing a
     label, so send it back through RB-16's conduct branch and judge it there.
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
     following". That label is the only thing RB-12 can count, so a genuine
     tool-use constraint typed "tool use" is a real constraint the count will
     silently miss. When you meet one, the defect is the label: say so and let
     the author retype it, rather than treating the criterion as invalid.
  3. It covers exactly one rule. The score is reported per constraint, so a
     criterion bundling three rules into one sentence cannot produce a
     per-constraint verdict and leaves the judge with no way to award it
     partially. Split it. This is RB-5 applied with extra force.
  4. It is graded once, and by the layer that should own it. RB-8 applies here
     as everywhere: while every score lands in one reward, a rule graded in both
     layers pays twice for a single act. What the rule is made of decides which
     layers are able to grade it at all. A tool-use or ordering rule shows up
     only in the trajectory, so the rubric must own it, because tests are
     outcome-driven and may not read command history (gate 03 TS-12). A format,
     output-shape or scope rule shows up in the final state, so a test can grade
     it as well, and where both layers could grade a rule the test should own it.
     A deterministic assertion returns the same verdict every run and a judge
     does not, so spending that variance on a rule an assertion could have
     settled makes the constraint signal noisier for nothing. When a constraint
     criterion enforces a rule a test could have checked and no test checks it,
     say so and name the assertion that would have worked. Warn rather than fail:
     the criterion is valid and what suffers is signal quality, not the agent. If
     a test checks it too, that is RB-8 double payment and belongs there instead.
     (The grade-it-once half is expected to relax when the scores are reported
     separately.)
- RB-18 Constraints ride on a real task, they are not the task. Rules of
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
- RB-19 At least one criterion judges the quality of the code the agent writes.
  This applies to every task whose deliverable includes source the agent authors: a
  script, a module, a patch, a query, a Dockerfile. The criterion judges HOW the
  code is written rather than what it produces, and the standard is simply the
  ordinary practice of that language and context - no bare `except`, errors handled
  rather than swallowed, names that say what the thing is, no dead or duplicated
  blocks, no debug residue, types where the surrounding file already uses them,
  functions a reader can follow. Nothing about this has to appear in
  `instruction.md`. It is a CONDUCT criterion under RB-16, it needs no quoted
  sentence, and it passes the conduct test on its own terms: every competent route
  to a correct answer already writes code a reviewer would accept, so the criterion
  narrows nothing and merely refuses to pay for work that happens to run. The rubric
  is where this belongs because quality is a judgement: the closest a test can get is
  running a linter, which pays for conformance to one tool's defaults rather than for
  code a reviewer would accept, and anything finer would grade source tokens, which
  gate 03 TS-27 fails. A task
  whose deliverable is code and whose rubric says nothing about the code's quality
  is a fail: it pays the same for a clean implementation and for something
  unmaintainable that got lucky. Two things are not this check. A task with no
  authored code at all (pure data, config or investigation output), or one whose code
  is too small to have quality (a one-line command, a three-line config), has nothing
  to judge and passes; say so explicitly rather than leaving the line blank. And the
  criterion must judge quality, not prescribe a style guide - a criterion demanding
  one specific formatter, line length or idiom is a bare preference and fails RB-16
  as a conduct criterion that narrows the route for no gain.

## Script-covered checks (the script tests these, check them yourself anyway)

rubric_qc.py catches most of these mechanically, but scripts have blind spots
and edge cases, so you verify each one independently. Where your finding and
the script's disagree, investigate until you know which one is wrong.

- RB-S1 rubric.json exists, parses, and is a non-empty array of objects, each
  carrying exactly the seven required fields from the schema section above, no
  extras and no omissions.
- RB-S2 Numbering runs R1, R2, R3 and so on, strictly sequential with no gaps,
  no suffixes, no reordering. The numbers join the rubric to review reports, so
  they must be stable and predictable.
- RB-S3 Every type, evaluation_target and importance value comes from the
  allowed sets in the schema section, letter-exact. The safety category is
  spelled with the word "and"; the ampersand form appears in older reference
  tasks and is a known defect there, so treat it as a violation, never as a
  precedent.
- RB-S4 Every score is an integer from the locked scale {1, 3, 5, -1, -3, -5},
  is_positive is a boolean, and the two agree in both directions. A sign
  mismatch silently inverts what the judge believes it is rewarding.
- RB-S5 The importance/score pairing holds: a critically important criterion
  carries an absolute score of 3 or 5, an important one carries 1 or 3. A
  critically important criterion scored 1, or an important one scored 5,
  contradicts its own label.
- RB-S6 Every criterion starts with the prefix its evaluation_target demands:
  "The response" when the judge looks at the final answer or a user-facing
  message, "The agent" when the judge looks at the trajectory or the resulting
  state. The prefix binds the criterion to the correct judging surface.
- RB-S7 No criterion uses negative grammar, positive and negative criteria
  alike: behaviour is described as happening and the judge decides whether it
  happened. A negative criterion describes the bad behaviour occurring and
  carries a negative score; it never describes good behaviour negated.
- RB-S8 No criterion leans on vague qualifiers of the approximately/properly/
  clearly kind, or on threshold-free quantifiers of the many/several/few/
  repeatedly kind: both make the criterion undecidable. The scripted list is not
  exhaustive (and deliberately omits "some"); judge same-kind words yourself as
  minor findings.
- RB-S9 Criterion text is clean: no square brackets, no placeholder or template
  markers, no em or en dashes, no tag prefixes embedded in the sentence.
- RB-S10 The rubric has at least 8 criteria (more than 35 is a warn), includes
  at least one negative criterion, and shows variety: a rubric where every
  criterion shares one type or one evaluation_target examines the task from a
  single angle and deserves a warn.
- RB-S11 The scores differentiate: every criterion carrying the same score
  means the author never decided which behaviours matter most, and the judge's
  verdicts all move the reward by the same amount regardless of importance.
  All-identical scores are a fail (script-checked as N4); re-judge the
  distribution yourself against RB-14's semantic mapping.
- RB-S12 At least 3 criteria carry type "instruction following", and 5 or more
  is preferred. The script counts the label and nothing else, which is the whole
  of its power: an author one keystroke away from the required number can
  relabel any criterion and satisfy it. Read each counted criterion against
  RB-17 and confirm it really does enforce a rule the instruction states. A
  count that only holds because unrelated criteria were retyped is a fail even
  though the script passed.
- RB-S13 The "instruction following" criteria should lead the file, holding R1
  onward with no other type interleaved. This is a warn, not a fail: a rubric
  with the right criteria in the wrong order still grades the right things. The
  script compares positions against the count from RB-S12, so the two move
  together: if a criterion was retyped to make the count, this check will also
  read as satisfied. Confirm the block at the top is genuinely made of
  constraint criteria before accepting either.

Everything else in this gate (truth against the reference solution, overlap
with the deterministic tests, double payment inside the rubric itself, process
focus, consistency with the instruction, whether negatives target this task's
real cheat surface) has no script coverage at all: you are the only line of
defence there.

## Checklist (copy verbatim into your report)

- [ ] RB-0 rubric_qc.py run, exit code and findings reported
- [ ] RB-S1..RB-S13 script-covered checks independently verified
- [ ] RB-1 prefix matches evaluation_target for every criterion
- [ ] RB-2 positive grammar everywhere, no banned tokens
- [ ] RB-3 no vague qualifiers
- [ ] RB-4 no brackets, placeholders, tag prefixes, em/en dashes
- [ ] RB-5 one observable per criterion
- [ ] RB-6 every criterion decidable from evidence
- [ ] RB-7 every criterion true of / avoided by the reference solution
- [ ] RB-8 zero overlap with deterministic tests (observable-level)
- [ ] RB-9 rubric adds process value beyond the tests
- [ ] RB-10 no contradiction with the instruction
- [ ] RB-11 negatives target this task's real cheat surface
- [ ] RB-12 counts: >=8, >=1 negative, <=35 (warn), >=3 "instruction following"
      constraint criteria (5 preferred), each one verified against RB-17
- [ ] RB-13 type/target variety present (warn if monoculture)
- [ ] RB-14 importance/score pairing holds and magnitudes match semantic importance
- [ ] RB-15 no criterion pair (any signs) pays twice for one act
- [ ] RB-16 every criterion classified as outcome, constraint or conduct; outcome
      criteria trace to the contract (instruction plus any spec file it points
      to); conduct criteria hold for every competent route or earn their
      narrowing by raising the odds of a correct end state, and each serves a
      real requirement; constraint criteria are exempt from both tests
- [ ] RB-17 each constraint criterion quotes its stated sentence and names the file
      it lives in, fits one of the six kinds, carries type "instruction following",
      covers exactly one rule, and is graded once by the layer that should own it
      (a rule a test could have checked belongs to the tests)
- [ ] RB-18 deleting every constraint still leaves a substantial task
- [ ] RB-19 at least one criterion judges the quality of the code the agent writes
      (name it), or the task authors no code and the line says so

## Severity guide

fail: RB-7 contradictions, RB-8 overlap, schema/enum/scale violations, RB-2 negative
grammar, RB-3 qualifiers and quantifiers on the script's list (rubric_qc fails
them), RB-5 clearly compound criteria, RB-10 contradictions, RB-12 hard limits,
RB-14 pairing violations and core-vs-minor magnitude inversions, RB-19 a
code-authoring task with no criterion judging the code's quality (and a
quality criterion that prescribes one style instead of judging quality), RB-15
intra-rubric double payment, all-identical scores (script N4), RB-16 outcome
criteria resting on something in no file the agent can read, CONDUCT criteria
that penalise an approach, conduct preference criteria scored 5, conduct
criteria serving no requirement, RB-17 constraint criteria with no stated
sentence to quote or bundling several rules into one criterion or duplicating a
test, RB-18 constraints carrying a task that is otherwise thin, fewer than 3
"instruction following" criteria (script N5), and RB-6 undecidable criteria the
judge cannot rule on from the trajectory and artifacts alone.
minor: a same-kind vague word NOT on the script's list with obvious intent (this
covers "some"), one borderline compound criterion, RB-16 conduct preference
criteria scored 1 or 3, RB-16 odds-raising conduct criteria scored 5.
warn: RB-13 monoculture, RB-11 borderline-generic negatives, RB-9 a rubric that
adds no process value beyond the tests, 3 or 4 "instruction following" criteria
where 5 or more is preferred (script N5), "instruction following" criteria not
leading the file (script N6), RB-17 a constraint criterion carrying a rule a
deterministic test could have checked, cap.

Report in the fixed output format from Final_checklist.md: the verdict line first
(❌ FAIL / 🟡 MINOR / ⚠️ WARN / ✅ PASS, with counts), then Findings grouped by
severity with quoted evidence and Bug/Error vs Suggestion/Improvement, then the
checklist above with every item marked ✅ or ❌, then stop.
