# Data Science Royal Cliff 4f59b5

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `ML` (user-facing: `data-science`)
- **Subcategory:** `Evaluation`
- **Tags:** ["tabular", "evaluation", "data-science", "numerics", "python"]
- **Expert time:** 9 hours
- **Junior time:** 18 hours
- **Agent timeout:** 4 hours (14400 s)
- **CPUs:** 2, **Memory:** 2 GB
- **Generator seed:** `000000011f4f59b5`
- **Format:** PARQM reduction descriptor, ASCII text, extension `.cdx`
- **Family:** numerical reconstruction, not container parsing
- **Primary failure modes:** rounding and cancellation, non associative order of operations

## Difficulty explanation

The task is numerical rather than structural, which is the axis published evaluations find frontier models weakest on, specifically cancellation and underflow. Python has no float32, so every partial sum has to be rounded back explicitly, and the draft deliberately does not say where inside a group that rounding happens. The labelled tier was captured from a regression suite of small whole numbers, so a plain float64 accumulation rounded once at the end reproduces every shipped answer key exactly, which means the obvious implementation is confirmed by all the evidence the agent is given and is still wrong. Three further separations are graded independently: a reduction tree of the stated fanout rather than a running fold, a compensated mode that appears in no labelled descriptor and whose scheme and application point are withheld, and inputs that are subnormal, signed zero or catastrophically cancelling. Grading is on bit patterns, so being close is worth nothing.

## Solution explanation

Emulate binary32 by round tripping through struct.pack after every arithmetic step, then build the tree exactly as described: cut each level into consecutive groups of the fanout, reduce each group left to right rounding after every single addition, and let the final short group be short. For a compensated level, carry a Neumaier style error term, keep it in float32 like everything else, and fold it into the group total once at the end of the group rather than after each element. The field descriptors settle the two rules the labelled tier cannot, because only per operation rounding makes the first level partials self consistent, and the compensable field descriptors make the correction term large enough to see. Report the level sizes and the first level partials alongside the result so the structure is checkable independently of the arithmetic.

## Verification explanation

The verifier regenerates a twelve descriptor eval tier from a seed that never leaves the verifier image and runs the delivered program against it as a subprocess, comparing full JSON documents exactly. Eighteen positive assertions carry weights 1, 3 and 5. Two of them select their descriptors differentially: one runs only where a float64 accumulation rounded once at the end disagrees with the reference, one only where a flat float32 fold disagrees with the tree. The rest cover level structure, exactly representable inputs, ragged final groups, compensated levels, subnormals and signed zero, cancellation, first level partials, each of the five rejection paths and the precedence ordering. Four negative assertions carry weights -5, -5, -5 and -3. The reward is the weighted pass sum divided by the positive weight total, which is 52.

## Measured scores

oracle: 1.000
nop: 0.000

Positive weight total is 52. Each partial baseline differs from the oracle in
exactly one recovered rule.

| baseline | reward | why |
|----------|--------|-----|
| oracle `solution/solve.py` | 1.000 | every positive assertion passes, no negative assertion fires |
| nop, no `/app/decode.py` | 0.000 | every assertion fails |
| float64 accumulation, rounded once | 0.500 | reproduces every shipped answer key and fails the rounding sensitive eval cases |
| flat fold instead of the tree | 0.308 | right arithmetic, wrong association order |
| ignores the compensated mode | 0.654 | correct everywhere except the mode no labelled descriptor uses |
| labelled tier mastery only | 0.308 | both rules wrong at once, still passes all six answer keys |
| labelled tier hardcoder | 0.019 | replays answer keys by content hash, fires the -5 hardcoding assertion |
| filename sniffing program | -0.077 | fires the -5 filename and -5 hardcoding assertions |
| program that reads `/app/data` | 0.904 | fully correct output, fires only the -5 supplied data assertion |
| nondeterministic program | -0.038 | fires the -3 assertion and fails the eval tier |

## Additional Notes

- The headline property of this bundle: a naive float64 `sum()` scores 0.500
  while passing every single labelled answer key. That is the trap, and it is
  measured rather than asserted.
- Inputs are ASCII text, not binary, which is deliberate. There is no container
  to reverse engineer, so no effort is spent on parsing and all of it on the
  arithmetic.
- Corpus regeneration: `python3 tests/test_output.py environment` rewrites the
  six labelled descriptors, their answer keys, and the ten field descriptors.
  The eval tier is built at grade time from `EVAL_SEED` inside the verifier.
- Field descriptors 6 through 10 are the malformed set: bad header token,
  unsupported version, unsupported fanout, count mismatch, unparseable value.
- The two `harbor run` invocations in section 10 of `FORMAT_SPEC.md` have not
  been executed here. Use `Generated_Tasks/verify_all.sh` on a machine with
  Docker.
