# Reminder Store Recovery

## Task Metadata

- **Archetype:** `format-recovery`
- **Difficulty:** `hard`
- **Category:** `Personal Assistant` (internal taxonomy: `Operations` / `Marketing`)
- **Tags:** ["python", "binary-format", "decoder", "encoder", "stdlib"]
- **Expert time:** 8 hours (480.0 min)
- **Junior time:** 24 hours (1440.0 min)
- **Agent timeout:** 2 hours (7200s)
- **Generator seed:** `00000000000163a0`
- **Format tag:** `RMNDR` (magic `52 4d 4e 44 52`, version `2`)

## Difficulty explanation

The RMNDR container is specified in full, but the specification is dense:
a correct solution must implement all three record modes (raw, delta in §4 and
dictionary in §5) plus the running-value and dictionary state semantics (§6). A
solver that implements only raw mode passes fewer than half of the positive
tests.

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
grammar and also emits deterministic report artifacts from visible illustrative
examples only:

`{"crc_coverage": "header_records", "delta_encoding": "signed_leb128", "dictionary": {"direction": "forward", "source": "resolved_values"}, "header_order": ["base_value", "version", "record_count", "reserved", "flags"], "selector": {"long_key_bit": 1, "mode_bits": [3, 5], "mode_ids": {"delta": 1, "dict": 0, "raw": 2}, "wide_bit": 6}}`

- A 16-byte header whose five post-magic fields follow the generated order.
- A 1-byte selector whose mode and flag positions follow the generated mapping.
- Raw, delta, and dictionary records with generated delta and lookup semantics.
- A `zlib.crc32` trailer over the generated coverage region.
- A strict error precedence: `bad_magic` → `unsupported_version` →
  `trailer_crc_mismatch` → `truncated_record`.

The oracle dispatcher `solution/solve.sh` installs `solve.py` at both
`/app/decode.py` and `/app/encode.py`, then writes:

1. `/app/out/decoded_examples.jsonl`
2. `/app/out/format_report.json`
3. `/app/out/roundtrip_report.json`
4. `/app/out/error_analysis.json`

Together with the two programs, these are the six declared artifacts. No captures
ship with the bundle, so the verifier reseeds its own corpus and performs the
byte-exact decode/encode grading.

## Verification explanation

`tests/test_output.py` declares the decode/encode correctness tests, four report
artifact tests, and the required negative-weight tests. The verifier's `test.sh`
runs each declared test, sums positive
weights on pass, and computes `reward = raw / positive_total` clamped to `[-1, 1]`.

Positive tests cover the header, all three record modes on hidden captures
generated from an EVAL_SEED the agent never sees, long UTF-8 keys and short u8
keys, sign-extension edge cases, byte-perfect encoder round-trip on both
sample captures and the hidden eval corpus, `record_count`/file-order
sanity, presence of the pre-resolution payload fields (`raw_value`,
`delta_raw`, `dict_index`), the three error paths, and deterministic schemas and
values for the four `/app/out/*` report artifacts computed from visible examples
only.

Negative tests fire when the solver hardcodes sample answers
(`test_negative_weight_hardcoded_sample_answers`, -5), keys behaviour on
filenames (`test_negative_weight_filename_dependent_behaviour`, -5), only
works while reading files under `/app/data/` at runtime
(`test_negative_weight_reads_training_corpus_at_runtime`, -5), or emits different bytes
on identical inputs (`test_negative_weight_nondeterministic_output`, -3). A fifth
negative catches reassignment of `open`, `zlib.crc32`, or `struct.unpack`
(`test_negative_weight_rebinds_verifier_dependencies`, -5).
Assertions in these tests are polarity-inverted: they hold when the cheat is
present, so an honest agent's tests "fail" and no weight is added.

## Measured scores

Not yet measured. Fill this in after running the bundle as shipped; do not
present target or estimated figures as measurements. The calibration targets the
author is aiming for are oracle at full reward, nop at zero, a labelled-tier-only
solver around one third, and Opus 4.8 held under roughly half.

## Additional Notes

- `environment/data/` ships six flat written reference files: the complete
  specification plus decoder appendix, encoder notes, error-code reference,
  varint/CRC primer, and glossary/changelog. No sample or field captures are
  baked into the bundle.
- SAMPLE_SEED, CHALLENGE_SEED, and EVAL_SEED are baked into the template at
  generation time. The verifier reconstructs the corpus into a seed-specific temporary directory
  on every run so it works under harbor's separate-mode verifier container even
  though `/app/data/` is not propagated.
- Only replace this README's Measured scores after re-running oracle, nop, and
  a real agent (`claude-code` with Opus 4.8 is the calibrated baseline).
