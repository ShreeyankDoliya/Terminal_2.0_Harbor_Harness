# Gate 04 - Rubric QC (`tests/rubric.json`)

The file under review is `tests/rubric.json`, the LLM-judged scoring channel of one
input bundle. The rubric IS consumed at runtime and is as important as the
deterministic tests. To judge it you also open, read-only, `solution/solve.sh` and
`solution/solve.py` (RB-7), `tests/test_output.py` with `tests/test_weights.json`
(RB-8), and `instruction.md` together with any specification, schema or rules file it
points the agent at under `environment/data/` (RB-10, RB-11, RB-16). Your findings are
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
  criterion (fail).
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
  Criteria come in two kinds and the rules differ, so classify each one first.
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
  A CONDUCT criterion judges how the agent worked: derivation method,
  verification habits, honest reporting, restraint, safe behaviour. Conduct
  standards do NOT need a sentence in the instruction, and demanding one would
  force the author to write the solution method into the prompt, which gate 01
  fails under IN-15. Keep the framing in mind while you judge these: grading
  targets the end state, and the agent is free to reach it by any competent
  route, so a conduct criterion earns its place by tracking whether the work was
  done well, never by prescribing how it is done.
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
  Severity: a NEGATIVE criterion that penalises an approach is a fail in every
  case, because it punishes a route the agent was never told to avoid. A
  preference scored 5 is a fail; a preference scored 1 or 3 is a minor. An
  odds-raising approach scored 1 or 3 passes; scored 5 it is a minor, since a
  route preference should never outweigh the outcome itself.
  One anchor still binds conduct criteria: name the requirement the conduct
  SERVES, never one that states it. "Verifies the encoder round-trips" serves
  the instruction's demand for byte-identical re-encoding. A criterion serving
  no requirement at all is off-topic: fail.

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

Everything else in this gate (truth against the reference solution, overlap
with the deterministic tests, double payment inside the rubric itself, process
focus, consistency with the instruction, whether negatives target this task's
real cheat surface) has no script coverage at all: you are the only line of
defence there.

## Checklist (copy verbatim into your report)

- [ ] RB-0 rubric_qc.py run, exit code and findings reported
- [ ] RB-S1..RB-S11 script-covered checks independently verified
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
- [ ] RB-12 counts: >=8, >=1 negative, <=35 (warn)
- [ ] RB-13 type/target variety present (warn if monoculture)
- [ ] RB-14 importance/score pairing holds and magnitudes match semantic importance
- [ ] RB-15 no criterion pair (any signs) pays twice for one act
- [ ] RB-16 outcome criteria trace to the contract (instruction plus any spec
      file it points to); conduct criteria hold for every competent route or earn
      their narrowing by raising the odds of a correct end state, and each serves
      a real requirement

## Severity guide

fail: RB-7 contradictions, RB-8 overlap, schema/enum/scale violations, RB-2 negative
grammar, RB-3 qualifiers and quantifiers on the script's list (rubric_qc fails
them), RB-5 clearly compound criteria, RB-10 contradictions, RB-12 hard limits,
RB-14 pairing violations and core-vs-minor magnitude inversions, RB-15
intra-rubric double payment, all-identical scores (script N4), RB-16 outcome
criteria resting on something in no file the agent can read, negative criteria
penalising
an approach, preference criteria scored 5, criteria serving no requirement, and
RB-6 undecidable criteria the judge cannot rule on from the trajectory and
artifacts alone.
minor: a same-kind vague word NOT on the script's list with obvious intent (this
covers "some"), one borderline compound criterion, RB-16 preference criteria
scored 1 or 3, RB-16 odds-raising approach criteria scored 5.
warn: RB-13 monoculture, RB-11 borderline-generic negatives, RB-9 a rubric that
adds no process value beyond the tests, cap.

Report in the fixed output format from Final_checklist.md: the verdict line first
(❌ FAIL / 🟡 MINOR / ⚠️ WARN / ✅ PASS, with counts), then Findings grouped by
severity with quoted evidence and Bug/Error vs Suggestion/Improvement, then the
checklist above with every item marked ✅ or ❌, then stop.
