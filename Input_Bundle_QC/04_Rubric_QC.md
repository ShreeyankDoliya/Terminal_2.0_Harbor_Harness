# Gate 04 - Rubric QC (`tests/rubric.json`)

You review the LLM-judged scoring channel of one input bundle. The rubric IS consumed
at runtime and is as important as the deterministic tests. If you were not given the
bundle path, ask for it and stop.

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
  often, properly, correctly, clearly, adequately - and any same-kind word. The
  criterion must be decidable from evidence, not from vibes.
- RB-4 No square brackets, no placeholders ({{...}}, <TAG>, TODO), no tag prefixes
  inside the criterion text, no em/en dashes.
- RB-5 Each criterion names ONE observable behaviour a judge could point to in a
  trajectory or artifact. If a judge would need to check two separate things, split it.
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

## Checklist (copy verbatim into your report)

- [ ] RB-0 rubric_qc.py run, exit code and findings reported
- [ ] RB-S1 exactly 7 fields per entry, valid enums, sequential R-numbers
- [ ] RB-S2 scores within {1,3,5,-1,-3,-5}, is_positive matches sign
- [ ] RB-S3 "safety and boundaries" spelled with "and"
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
- [ ] RB-14 importance/score pairing: critically_important |score| in {3,5}, important |score| in {1,3}

## Severity guide

fail: RB-7 contradictions, RB-8 overlap, schema/enum/scale violations, RB-2 negative
grammar, RB-3 qualifiers on the script's list (rubric_qc fails them), RB-10
contradictions, RB-12 hard limits, RB-14 importance/score pairing violations.
minor: a same-kind vague word NOT on the script's list with obvious intent, one
slightly compound criterion.
warn: RB-13 monoculture, RB-11 borderline-generic negatives, cap.

Report in the fixed output format from Final_checklist.md: completed checklist first,
then Findings with severity + Bug/Error vs Suggestion/Improvement, then stop.
