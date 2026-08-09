# Machine Learning Svelte Ridge 4f59b6

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `ML` (user-facing: `machine-learning`)
- **Subcategory:** `Inference`
- **Tags:** ["tokeniser", "inference", "python", "stdlib", "induction"]
- **Expert time:** 8 hours
- **Junior time:** 16 hours
- **Agent timeout:** 4 hours (14400 s)
- **CPUs:** 2, **Memory:** 2 GB
- **Generator seed:** `000000011f4f59b6`
- **Format:** PREDX tokeniser job, ASCII text, extension `.prd`
- **Family:** rule inference over given data, not container parsing
- **Primary failure modes:** inductive inference, self correction, canonical selection

## Difficulty explanation

Nothing structural is hidden. The vocabulary, the merge table and its rank column are all stated plainly, and a competent parser reads the file in minutes. What is withheld is the application rule, and it is withheld in a way the evidence cannot settle: every labelled word is short enough that at most one merge is ever available, so a left to right scan and a rank ordered selection produce identical output on all six answer keys. The second withheld rule is quieter still. The merge lines are deliberately not sorted by rank, so an implementation that ignores the rank column and trusts file order is correct on every labelled job, because the labelled jobs happen to be emitted in rank order. Both readings are natural, both are confirmed by all the evidence the agent is handed, and both are wrong. Because this is recognisably byte pair encoding, there is an additional trap: the agent may assume a known library's behaviour applies rather than testing it.

## Solution explanation

Parse the three blocks, then treat the selection rule as the open question. Build a word's tokenisation by repeatedly finding, across the whole current piece list, the available merge with the smallest rank, and applying that one. The field jobs settle both rules: they contain long words over large tables where several merges compete, and their merge lines are shuffled relative to rank, so the two candidate readings diverge and only one of them keeps every produced piece inside the declared vocabulary. Characters outside the vocabulary become fallback pieces that never participate in merges. Report each query's surviving pieces and their identifiers.

## Verification explanation

The verifier regenerates a ten job eval tier from a seed that never leaves the verifier image and runs the delivered program against it as a subprocess, comparing full JSON documents exactly. Sixteen positive assertions carry weights 1, 3 and 5. Two select their jobs differentially: one runs only on jobs where a left to right scan reaches a different tokenisation, the other only on jobs where reading the merge list in file order does. The rest cover short words, repeated runs, unknown characters, large tables, piece and identifier consistency, each of the five rejection paths and the precedence ordering. Four negative assertions carry weights -5, -5, -5 and -3. The reward is the weighted pass sum divided by the positive weight total, which is 42.

## Measured scores

oracle: 1.000
nop: 0.000

Positive weight total is 42.

| baseline | reward | why |
|----------|--------|-----|
| oracle `solution/solve.py` | 1.000 | every positive assertion passes, no negative assertion fires |
| nop, no `/app/decode.py` | 0.000 | every assertion fails |
| left to right scan | 0.476 | passes every labelled answer key, diverges once merges compete |
| file order instead of the rank column | 0.476 | passes every labelled answer key, diverges once the list is shuffled |
| both readings wrong | 0.476 | the two traps overlap on the same eval jobs |
| labelled tier hardcoder | 0.095 | replays answer keys by content hash, fires the -5 hardcoding assertion |
| filename sniffing program | -0.024 | fires the -5 filename and -5 hardcoding assertions |
| program that reads `/app/data` | 0.881 | fully correct output, fires only the -5 supplied data assertion |
| nondeterministic program | -0.071 | fires the -3 assertion and fails the eval tier |

## Additional Notes

- The headline property: two independent natural readings each score 0.476
  while passing all six labelled answer keys. Neither is detectable from the
  evidence the agent is given without deliberately constructing a competing
  case.
- During authoring I tried a third trap, merging one occurrence of the winning
  pair per round versus merging every occurrence at once. Measurement showed
  the two are equivalent on essentially all inputs, so it was removed rather
  than shipped as a decorative assertion.
- Corpus regeneration: `python3 tests/test_output.py environment`. The eval
  tier is built at grade time from `EVAL_SEED` inside the verifier.
- Field jobs 6 through 10 are the malformed set: bad header token, unsupported
  version, duplicate rank, a merge producing a piece absent from the
  vocabulary, and an empty query line.
- The two `harbor run` invocations in section 10 of `FORMAT_SPEC.md` have not
  been executed here. Use `Generated_Tasks/verify_all.sh`.
