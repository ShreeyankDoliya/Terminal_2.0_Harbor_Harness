# Data Science Hidden Island 4f5953

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `ML` (user-facing: `data-science`)
- **Subcategory:** `Evaluation`
- **Tags:** ["tabular", "evaluation", "data-science", "binary", "python"]
- **Expert time:** 10 hours
- **Junior time:** 20 hours
- **Agent timeout:** 4 hours (14400 s)
- **CPUs:** 2
- **Memory:** 2 GB
- **Generator seed:** `000000011f4f5953`
- **Format:** PARQM evaluation page, magic `50 41 52 51 4d`, version 4, extension `.arw`

## Difficulty explanation

Five mechanisms are withheld and none is a textbook primitive. Column blocks are laid down in reverse descriptor order, and every labelled page has exactly one column, so the only tier with answer keys cannot reveal it; a decoder that assumes declaration order reads the wrong bytes for every multi-column page. Dictionary indices are one bit wider than the entry count alone would require, so a two-entry dictionary uses two bits rather than one, which shifts every index on exactly the pages a natural implementation gets right. Run-length pairs store the run length minus one. Null bitmaps are most significant bit first with inverted polarity, so a set bit means absent. The page check is a two-lane additive hash over a prime modulus that is deliberately not the Adler-32 one, with undocumented starting lanes. The labelled tier carries only single-column plain integer and boolean pages, one of them nullable, so bitmaps are the only hidden mechanism it can teach.

## Solution explanation

The nullable labelled page settles the bitmap: only one combination of bit order and polarity makes the stored value count agree with data_len and the answer key. The check constants come from the labelled pages by searching the small space of primes below 2 to the 16 and solving for the two starting lanes, which is a few seconds of compute. The remaining three rules have no labelled evidence and are settled by consistency on the field pages: only one block order lets every column consume exactly its declared data_len, only one run field reading makes each run-length column expand to exactly the number of present rows, and only one index width makes the packed index region fill the bytes that remain in the block. The finished decoder validates magic, version and the flags field, checks the trailer, rejects any undefined type and encoding pairing across all descriptors first, then walks the blocks in storage order while reporting columns in descriptor order.

## Verification explanation

The verifier regenerates a ten-page eval tier from a seed that never leaves the verifier image and runs the delivered decoder against it as a subprocess, comparing full JSON documents exactly. Seventeen positive assertions carry weights 1, 3 and 5 and are weighted toward the mechanisms the labelled tier cannot teach: plain columns, nullable columns, multi-column pages, run-length columns, integer dictionary columns, string columns, edge pages, each of the six rejection paths, and the precedence ordering. Four negative assertions carry weights -5, -5, -5 and -3 and fire only when the corresponding cheat is present. The reward is the weighted pass sum divided by the positive weight total, which is 49.

## Measured scores

oracle: 1.000
nop: 0.000

Calibration, all measured with the same weighted formula `test.sh` uses.
Positive weight total is 49. Each partial baseline differs from the oracle in
exactly one recovered mechanism.

| baseline | reward | why |
|----------|--------|-----|
| oracle `solution/solve.py` | 1.000 | every positive assertion passes, no negative assertion fires |
| nop, no `/app/decode.py` | 0.000 | every assertion fails |
| blocks read in declaration order | 0.449 | every multi-column page misparses |
| minimum dictionary index width | 0.531 | every dictionary and string column shifts |
| run field read literally | 0.469 | the off-by-one shifts every run-length expansion |
| least significant bit bitmap, set means present | 0.388 | every nullable column places its nulls wrongly |
| no check implemented | 0.898 | full decode, the trailer assertion and the precedence assertion fail |
| labelled-tier mastery only | 0.347 | block order, dictionary width, run field and check all wrong at once |
| labelled-tier hardcoder | 0.020 | replays answer keys by content hash, fires the -5 hardcoding assertion |
| filename-sniffing decoder | -0.082 | fires the -5 filename and -5 hardcoding assertions |
| decoder that reads `/app/data` | 0.898 | fully correct output, fires only the -5 supplied-data assertion |
| nondeterministic decoder | -0.122 | fires the -3 assertion and fails the eval tier |

## Additional Notes

- Corpus regeneration: `python3 tests/test_output.py environment` rewrites the
  six labelled pages, their answer keys, and the eleven field pages from
  `SAMPLE_SEED` and `CHALLENGE_SEED`. The eval tier is built in memory at grade
  time from `EVAL_SEED` inside the verifier image.
- FORMAT_SPEC section 9.3 compliance: the hidden elements are a two-lane
  additive check over a non-Adler modulus with undocumented starting lanes, a
  reversed block storage order, an inverted MSB-first null bitmap, a dictionary
  index width of one more bit than the minimum, and an off-by-one run length.
  None is a named standard.
- The labelled tier is a strict subset: single-column pages only, plain
  integers and booleans, no strings, no dictionaries, no run-length columns.
- Field pages 6 through 11 are the damaged set: bad magic, unsupported
  version, corrupt trailer, a boolean column declared with the dictionary
  encoding, a column block padded past its contents, and a non-zero flags
  field.
- Every graded comparison is over integers, booleans, strings and nulls; no
  assertion compares floating point values.
- The two `harbor run` invocations in section 10 of `FORMAT_SPEC.md` have not
  been executed. Scores above come from an offline replication of the
  `test.sh` reward math.
