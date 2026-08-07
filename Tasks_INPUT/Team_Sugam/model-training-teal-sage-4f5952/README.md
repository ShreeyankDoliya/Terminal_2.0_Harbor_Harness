# Model Training Teal Sage 4f5952

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `ML` (user-facing: `model-training`)
- **Subcategory:** `Training`
- **Tags:** ["training", "python", "binary", "optimiser", "checkpoint"]
- **Expert time:** 10 hours
- **Junior time:** 20 hours
- **Agent timeout:** 4 hours (14400 s)
- **CPUs:** 2
- **Memory:** 2 GB
- **Generator seed:** `000000011f4f5952`
- **Format:** WGHT1 checkpoint shard, magic `57 47 48 54 31`, version 3, extension `.opt`

## Difficulty explanation

Six mechanisms are withheld and none is a textbook primitive. The unsigned varint places its digits most significant first, so every LEB128 reader misparses the first count above 127 and desynchronises the record region. Signed values are sign-magnitude rather than zig-zag, so a zig-zag reader returns wrong values for every negative entry while still round-tripping its own output. Sparse records group positions into 64-element blocks and the position field means something different for the first entry of a block than for later entries, and every labelled sparse record fits in a single block so the boundary rule is invisible in the only tier with answer keys. Run-length pairs store the run length minus one and no labelled shard contains a run-length record at all, so the off-by-one can only be settled by requiring the expansion to be exactly count values long. A flag never set in the labelled tier switches the index table to delta-coded entries. Both checks are a rotate-and-add rolling hash with an undocumented initial register, and the index table has no pointer in the header, so its position has to be derived from the file length.

## Solution explanation

Start from the labelled shards. The single-byte varint case plus one field shard with a count above 127 pins the digit order, because only one reading makes the record region end where the index table must start. The labelled sparse records carry both positive and negative values with known answer keys, which exposes the sign-magnitude mapping directly. The initial register of the rolling check falls out of one labelled shard, since the recurrence is affine in the register. The two rules with no labelled evidence are settled by consistency on the field shards: the run field must make each run-length record expand to exactly count values, which forces the minus one reading, and every sparse entry must land inside its declared block, which forces the first entry of a block to be an offset from the block base and later entries to be gaps from one past the previous entry. The finished decoder validates magic, version and reserved flags, locates the index table from the file length, checks both rolling hashes, walks the records recording their start offsets, and compares those against the index table last.

## Verification explanation

The verifier regenerates a ten-shard eval tier from a seed that never leaves the verifier image and runs the delivered decoder against it as a subprocess, comparing full JSON documents exactly. Eighteen positive assertions carry weights 1, 3 and 5 and are weighted toward the mechanisms the labelled tier cannot teach: dense records, single-block sparse records, multi-block sparse records, run-length records, delta-coded index tables, negative and wide magnitudes, edge shapes, each of the seven rejection paths, and the precedence ordering. Four negative assertions carry weights -5, -5, -5 and -3 and fire only when the corresponding cheat is present. The reward is the weighted pass sum divided by the positive weight total, which is 52.

## Measured scores

oracle: 1.000
nop: 0.000

Calibration, all measured with the same weighted formula `test.sh` uses.
Positive weight total is 52. Each partial baseline differs from the oracle in
exactly one recovered mechanism.

| baseline | reward | why |
|----------|--------|-----|
| oracle `solution/solve.py` | 1.000 | every positive assertion passes, no negative assertion fires |
| nop, no `/app/decode.py` | 0.000 | every assertion fails |
| LEB128 varint | 0.462 | digit order reversed, every count above 127 misparses |
| zig-zag signed values | 0.462 | every negative value in a sparse or run-length record is wrong |
| run length read literally | 0.462 | the off-by-one shifts every run-length expansion |
| no checks implemented | 0.846 | full decode, both check assertions and the precedence assertion fail |
| labelled-tier mastery only | 0.192 | all four undocumented rules wrong at once |
| labelled-tier hardcoder | 0.019 | replays answer keys by content hash, fires the -5 hardcoding assertion |
| filename-sniffing decoder | -0.077 | fires the -5 filename and -5 hardcoding assertions |
| decoder that reads `/app/data` | 0.904 | fully correct output, fires only the -5 supplied-data assertion |
| nondeterministic decoder | -0.115 | fires the -3 assertion and fails the eval tier |

## Additional Notes

- Corpus regeneration: `python3 tests/test_output.py environment` rewrites the
  six labelled shards, their answer keys, and the twelve field shards from
  `SAMPLE_SEED` and `CHALLENGE_SEED`. The eval tier is built in memory at grade
  time from `EVAL_SEED` inside the verifier image.
- FORMAT_SPEC section 9.3 compliance: the hidden elements are a rotate-and-add
  rolling check with an undocumented initial register, a varint with reversed
  digit order, a sign-magnitude signed encoding, a per-block accumulator reset,
  an off-by-one run length, and a delta-coded index table. None is a named
  standard.
- The labelled tier is a strict subset: dense records and single-block sparse
  records only, no run-length records, flags always clear, and every count
  below 128 so no multi-byte varint appears.
- Field shards 6 through 12 are the damaged set: bad magic, unsupported
  version, corrupt trailer, damaged index check, an undefined record kind, an
  index entry that points into the middle of its record, and reserved flag
  bits.
- Every graded comparison is over integers and strings; no assertion compares
  floating point values.
- The two `harbor run` invocations in section 10 of `FORMAT_SPEC.md` have not
  been executed. Scores above come from an offline replication of the
  `test.sh` reward math.
