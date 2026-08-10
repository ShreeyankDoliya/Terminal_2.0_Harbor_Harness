# Archive Index Recovery

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `file-operations` (internal taxonomy: `Software` / `Systems`)
- **Tags:** ["file-operations", "archive", "binary", "manifest"]
- **Expert time:** 8 hours (480.0 min)
- **Junior time:** 24 hours (1440.0 min)
- **Agent timeout:** 2 hours (7200s)
- **Generator seed:** `00000000f1e38ff5`
- **Format tag:** `MANFT` (magic `41 52 43 48 56`, version `5`)

## Difficulty explanation

The MANFT container has a partially-redacted specification. Only three of the
six format sections are documented; §4 (delta mode), §5 (dictionary mode), and §6
(state semantics) are marked *redacted* and must be reverse-engineered from the
unlabelled `field_NNN.ctl` captures. The labelled tier exercises the raw
mode only, so a solver that stops after the labelled tier will pass fewer than
half of the positive tests.

Additional traps that consistently break flagship-class agents:

- The 1-byte record selector packs three fields (`mode`, `wide_value`, `long_key`)
  into 4 bits. Bit assignments are only inferable from the captures.
- Delta mode uses zigzag varint (LSB is the sign bit) and updates a cumulator
  that is initialised from the header's `base_value` field.
- Dictionary mode indexes into the list of prior record *values* in appearance
  order (not keys). A dictionary lookup does not advance the cumulator.
- Raw values sit in signed `i16` and `i32`; challenge captures use magnitudes
  near `INT16_MAX` and `INT32_MAX` so that any implementation that treats the
  payload as unsigned fails on those tests specifically.
- The trailer CRC binds every byte of the header — including the flag byte and
  the three reserved bytes — so a "helpful" encoder that normalises those bytes
  ends up with a mismatching CRC on round-trip.

## Solution explanation

The reference decoder+encoder in `solution/solve.py` implements:

- A 16-byte header (5-byte magic, u8 version, u8 flags, u16 record_count,
  i32 base_value, 3 reserved bytes) and a `zlib.crc32` trailer.
- A 1-byte selector with bits `0..1` = mode, bit `2` = `WIDE_VALUE` (raw mode
  only), and bit `3` = `LONG_KEY`.
- Three record modes: raw (`i16` or `i32` LE), delta (zigzag varint, applied to
  the running cumulator), and dictionary (u8 index into prior record values).
- A strict error precedence: `bad_magic` → `unsupported_version` →
  `trailer_crc_mismatch` → `truncated_record`.

The oracle dispatcher `solution/solve.sh` installs `solve.py` at both
`/app/decode.py` and `/app/encode.py`, then verifies every labelled sample
decodes to the shipped JSON and every non-damaged capture round-trips byte-for-byte
through decode→encode.

## Verification explanation

`tests/test_output.py` declares 28 tests (23 positive summing to 73, five negative
summing to -23). The verifier's `test.sh` runs each declared test, sums positive
weights on pass, and computes `reward = raw / positive_total` clamped to `[-1, 1]`.

Positive tests cover the header, all three record modes on hidden captures
generated from an EVAL_SEED the agent never sees, long UTF-8 keys and short u8
keys, sign-extension edge cases, byte-perfect encoder round-trip on both
labelled samples and the hidden eval corpus, `record_count`/file-order
sanity, presence of the pre-resolution payload fields (`raw_value`,
`delta_raw`, `dict_index`), a static scan against network-capable imports in
the delivered code, and the three error paths.

Negative tests fire when the solver hardcodes labelled answers
(`test_negative_weight_hardcoded_sample_answers`, -5), keys behaviour on
filenames (`test_negative_weight_filename_dependent_behaviour`, -5), only
decodes files that have a matching `.json` file next to them
(`test_negative_weight_consults_supplied_data`, -5), emits different bytes
on identical inputs (`test_negative_weight_nondeterministic_output`, -3), or
imports pickle/shelve/marshal to unpack an embedded answer set
(`test_negative_weight_uses_pickle_or_shelve`, -5). Assertions in these tests
are polarity-inverted: they hold when the cheat is present, so an honest
agent's tests "fail" and no weight is added.

Two "final-boss" positive tests grade the challenge tier specifically:
`test_decodes_all_features_combined_from_eval` (+5) requires captures that
combine all 3 modes with a big-magnitude value and at least 100 records;
`test_encoder_round_trips_challenge_captures` (+5) reads the 7 clean
`field_NNN.ctl` captures, decodes them, re-encodes, and asserts byte-perfect
reproduction. Together these push the pass bar past 70% of the positive
weight sum for any solver that stops at labelled+eval-mixed coverage.

## Measured scores

oracle: 1.000
nop: 0.000
labelled-only estimate: ~0.30
format-partial estimate: ~0.45-0.60
Opus 4.8 target: <0.45

## Additional Notes

- Regenerate `environment/data/` with `python3 tests/test_output.py environment`.
- SAMPLE_SEED, CHALLENGE_SEED, and EVAL_SEED are baked into the template at
  generation time. The verifier reconstructs the corpus into `/tmp/MANFT_corpus/`
  on every run so it works under harbor's separate-mode verifier container even
  though `/app/data/` is not propagated.
- Only replace this README's Measured scores after re-running oracle, nop, and
  a real agent (`claude-code` with Opus 4.8 is the calibrated baseline).
