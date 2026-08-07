# Machine Learning Sunny Loft 4f5954

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `ML` (user-facing: `machine-learning`)
- **Subcategory:** `Inference`
- **Tags:** ["binary", "stdlib", "prediction", "inference", "tensor"]
- **Expert time:** 9 hours
- **Junior time:** 18 hours
- **Agent timeout:** 4 hours (14400 s)
- **CPUs:** 2
- **Memory:** 2 GB
- **Generator seed:** `000000011f4f5954`
- **Format:** VECTF product-quantized embedding store, magic `56 45 43 54 46`, version 3, extension `.inf`
- **Family:** reconstruction from codebooks, not container parsing

## Difficulty explanation

The codebook is stored dimension-major rather than centroid-major, and every labelled store has one dimension per subquantizer, which is exactly the case where the two layouts coincide. A decoder that reads the obvious layout therefore matches every answer key and scrambles every field and eval store that has more than one dimension per subquantizer. Residual corrections saturate at the int16 boundary rather than wrapping, and no labelled store carries a residual at all, so both the existence of the rule and its direction have to be inferred without a key. Signed residual deltas are sign-magnitude rather than zig-zag. Centroid counts that are not powers of two still use the smallest addressing width. The store check is a multiply-and-shift hash with an undocumented initial register and multiplier.

## Solution explanation

The labelled stores pin the header, the index packing and the framing, but deliberately cannot settle the codebook layout because their sub_dim is one. Both layouts are testable against a field store: only one makes the reconstructed vectors fall in the same range as the codebook values, and only one keeps a record's segments contiguous across subquantizers. The residual rule is settled the same way, since a wrapping residual on a field store produces a value that jumps from one end of the int16 range to the other while a saturating one does not. The check constants come from the labelled stores by solving the recurrence. The finished decoder validates magic, version and flags, checks the trailer, reads the codebooks in dimension-major order, unpacks each record's indices at the smallest width that addresses the centroid count, assembles the vector and applies residuals with saturation.

## Verification explanation

The verifier regenerates a ten-store eval tier from a seed that never leaves the verifier image and runs the delivered decoder against it as a subprocess, comparing full JSON documents exactly. Sixteen positive assertions carry weights 1, 3 and 5 and are weighted toward the mechanisms the labelled tier cannot teach: single-dimension books, multi-dimension books, residual corrections, saturating residuals, non-power-of-two centroid counts, extreme layouts, each of the six rejection paths, and the precedence ordering. Four negative assertions carry weights -5, -5, -5 and -3 and fire only when the corresponding cheat is present. The reward is the weighted pass sum divided by the positive weight total, which is 46.

## Measured scores

oracle: 1.000
nop: 0.000

Calibration, all measured with the same weighted formula `test.sh` uses.
Positive weight total is 46. Each partial baseline differs from the oracle in
exactly one recovered rule.

| baseline | reward | why |
|----------|--------|-----|
| oracle `solution/solve.py` | 1.000 | every positive assertion passes, no negative assertion fires |
| nop, no `/app/decode.py` | 0.000 | every assertion fails |
| centroid-major codebooks | 0.543 | matches every labelled answer key, scrambles every multi-dimension store |
| wrapping residuals | 0.609 | correct until a residual crosses the int16 boundary |
| zig-zag residual deltas | 0.543 | every negative delta is misread |
| no check implemented | 0.891 | full reconstruction, the trailer assertion and the precedence assertion fail |
| labelled-tier mastery only | 0.435 | codebook layout, residual saturation, delta sign and check all wrong at once |
| labelled-tier hardcoder | 0.022 | replays answer keys by content hash, fires the -5 hardcoding assertion |
| filename-sniffing decoder | -0.087 | fires the -5 filename and -5 hardcoding assertions |
| decoder that reads `/app/data` | 0.891 | fully correct output, fires only the -5 supplied-data assertion |
| nondeterministic decoder | -0.130 | fires the -3 assertion and fails the eval tier |

## Additional Notes

- Corpus regeneration: `python3 tests/test_output.py environment` rewrites the
  six labelled stores, their answer keys, and the eleven field stores from
  `SAMPLE_SEED` and `CHALLENGE_SEED`. The eval tier is built in memory at grade
  time from `EVAL_SEED` inside the verifier image.
- FORMAT_SPEC section 9.3 compliance: the hidden elements are a dimension-major
  codebook layout, int16 saturation on residuals, sign-magnitude deltas, and a
  multiply-and-shift check with undocumented constants. None is a named
  standard.
- The labelled tier is a strict subset: sub_dim is always 1 and no record
  carries a residual, so the two hardest rules have no labelled evidence at
  all.
- Field stores 6 through 11 are the damaged set: bad magic, unsupported
  version, corrupt trailer, an index naming a centroid that does not exist, a
  residual naming a dimension that does not exist, and a non-zero flags field.
- Every graded comparison is over integers; no assertion compares floating
  point values.
- The two `harbor run` invocations in section 10 of `FORMAT_SPEC.md` have not
  been executed. Scores above come from an offline replication of the
  `test.sh` reward math.
