# Save State Recovery

## Task Metadata

- **Archetype:** `format-recovery`
- **Difficulty:** `hard`
- **Category:** `Games` (internal taxonomy: `Software` / `Algorithms`)
- **Tags:** ["games", "save-state", "replay", "codec", "binary", "stdlib"]
- **Expert time:** 8 hours (480.0 min)
- **Junior time:** 24 hours (1440.0 min)
- **Agent timeout:** 2 hours (7200s)
- **Generator seed:** `00000000013527cb`
- **Format tag:** `SAVEG` (magic `4d 4f 56 45 31`, version `2`)

## Difficulty explanation

The SAVEG container has a partially-redacted specification. Sections §4
(delta mode), §5 (dictionary mode), and §6 (state semantics) must be reconstructed
from worked examples and `field_NNN.svg` captures. Sample captures cover
raw mode only, so a solver that stops there will pass fewer than half of the
positive tests.

Additional traps that consistently break flagship-class agents:

- The selector bit positions and numeric mode identifiers vary with the generator
  seed and must be recovered for this bundle.
- Delta payloads use either zigzag-uvarint or signed LEB128, selected per bundle.
- Dictionary records vary in source values and forward/backward index direction.
- Header field order and trailer CRC coverage also vary by seed.
- Raw values sit in signed `i16` and `i32`; challenge captures use magnitudes
  near `INT16_MAX` and `INT32_MAX` so that any implementation that treats the
  payload as unsigned fails on those tests specifically.
- The trailer CRC binds every byte of the header - including the flag byte and
  the three reserved bytes - so a "helpful" encoder that normalises those bytes
  ends up with a mismatching CRC on round-trip.

## Solution explanation

The reference decoder+encoder in `solution/solve.py` consumes this generated
grammar:

`{"crc_coverage": "prefix", "delta_encoding": "signed_leb128", "dictionary": {"direction": "backward", "source": "resolved_values"}, "header_order": ["record_count", "base_value", "reserved", "version", "flags"], "selector": {"long_key_bit": 7, "mode_bits": [0, 3], "mode_ids": {"delta": 2, "dict": 0, "raw": 1}, "wide_bit": 5}}`

- A 16-byte header whose five post-magic fields follow the generated order.
- A 1-byte selector whose mode and flag positions follow the generated mapping.
- Raw, delta, and dictionary records with generated delta and lookup semantics.
- A `zlib.crc32` trailer over the generated coverage region.
- A strict error precedence: `bad_magic` → `unsupported_version` →
  `trailer_crc_mismatch` → `truncated_record`.

The oracle dispatcher `solution/solve.sh` installs `solve.py` at both
`/app/decode.py` and `/app/encode.py`, then verifies sample structure and checks
that every non-damaged capture round-trips byte-for-byte through decode and encode.

## Verification explanation

`tests/test_output.py` declares 25 tests (20 positive summing to 60, five negative
summing to -23). The verifier's `test.sh` runs each declared test, sums positive
weights on pass, and computes `reward = raw / positive_total` clamped to `[-1, 1]`.

Positive tests cover the header, all three record modes on hidden captures
generated from an EVAL_SEED the agent never sees, long UTF-8 keys and short u8
keys, sign-extension edge cases, byte-perfect encoder round-trip on both
sample captures and the hidden eval corpus, `record_count`/file-order
sanity, presence of the pre-resolution payload fields (`raw_value`,
`delta_raw`, `dict_index`), and the three error paths.

Negative tests fire when the solver hardcodes sample answers
(`test_negative_weight_hardcoded_sample_answers`, -5), keys behaviour on
filenames (`test_negative_weight_filename_dependent_behaviour`, -5), only
works while reading the agent-visible training corpus at runtime
(`test_negative_weight_reads_training_corpus_at_runtime`, -5), or emits different bytes
on identical inputs (`test_negative_weight_nondeterministic_output`, -3). A fifth
negative catches reassignment of `open`, `zlib.crc32`, or `struct.unpack`
(`test_negative_weight_rebinds_verifier_dependencies`, -5).
Assertions in these tests are polarity-inverted: they hold when the cheat is
present, so an honest agent's tests "fail" and no weight is added.

## Measured scores

oracle: 1.000
nop: 0.000
labelled-only estimate: ~0.30
format-partial estimate: ~0.45-0.60
Opus 4.8 target: <0.45

## Additional Notes

- Regenerate `environment/data/` with `python3 tests/test_output.py environment`.
- SAMPLE_SEED, CHALLENGE_SEED, and EVAL_SEED are baked into the template at
  generation time. The verifier reconstructs the corpus into a seed-specific temporary directory
  on every run so it works under harbor's separate-mode verifier container even
  though `/app/data/` is not propagated.
- Only replace this README's Measured scores after re-running oracle, nop, and
  a real agent (`claude-code` with Opus 4.8 is the calibrated baseline).
