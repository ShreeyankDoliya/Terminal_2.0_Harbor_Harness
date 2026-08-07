# System Admin Logrec Vault 01

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `Software` (user-facing: `system-admin`)
- **Subcategory:** `Systems`
- **Tags:** ["sysadmin", "log-parsing", "ops", "binary", "reverse-engineering", "python", "stdlib"]
- **Expert time:** 4 hours
- **Junior time:** 12 hours
- **Agent timeout:** 2 hours
- **CPUs:** 2
- **Memory:** 2 GB
- **Generator seed:** `00000000000abe7f`

## Difficulty explanation

LOGRC v3 has no single fixed record layout: four independent header flags
(`DICT_PRESENT`, `DELTA_TS`, `SEVERITY_OVERRIDE`, `BIG_PRIORITY`) each change how
the body is parsed, giving sixteen structural variants. The labelled samples show
each flag in isolation plus a couple of pairs, but never combine all of them, so a
decoder that overfits the samples fails the held-out eval corpus that does. Three
of the interactions are engineered to mirror real config-precedence bugs and are
easy to implement plausibly-but-wrongly:

- **Delta timestamps accumulate.** Under `DELTA_TS`, each record's varint is a
  delta from the *previous record's absolute timestamp* (the first from
  `epoch_base`), not a delta from `epoch_base` every time. Treating every delta as
  relative to `epoch_base` passes single-record samples and fails multi-record ones.
- **Severity override is conditional.** The global `override_severity` replaces a
  record's severity *only when that record's own severity is 0*; otherwise the
  record's severity wins. The output records which source won via `severity_source`.
  Applying the override to every record looks reasonable and is wrong.
- **A header CRC-8 gates the header.** Byte 13 is a CRC-8 over bytes 0..12 and must
  be validated before `record_count` is trusted, and it sits in a five-way error
  precedence (`bad_magic` > `unsupported_version` > `header_crc8_mismatch` >
  `unsupported_flags` > `trailer_crc_mismatch`). Checking the trailer CRC first, or
  forgetting the header CRC entirely, misclassifies damaged captures.

Add variable-width priority (u8 vs u16), tag encoding that switches between a
dictionary index and an inline string, and a strict error precedence, and the
task requires careful reverse engineering from the captures rather than a literal
reading of the redacted draft.

## Solution explanation

Validate the header in order: magic, version (must be 3), CRC-8 over bytes 0..12,
reserved flag bits, then the trailing CRC-32 over all but the last four bytes.
Read the optional one-byte severity override and the optional tag dictionary.
For each record, read priority (u16 under `BIG_PRIORITY`, else u8) and derive
`facility = priority >> 3`, `severity = priority & 7`; apply the override only when
that severity is 0 and set `severity_source`. Read the timestamp as an absolute
u32, or under `DELTA_TS` as an unsigned LEB128 varint added to a running previous
absolute timestamp seeded from `epoch_base`. Resolve the tag by dictionary index
or inline length-prefixed ASCII, then read a uvarint-length ASCII message. Emit
the five error objects in the specified precedence. `solution/solve.py` is the
reference implementation and is copied to `/app/decode.py` by `solution/solve.sh`.

## Verification explanation

The verifier builds in a separate image and runs the weighted tests in
`tests/test_output.py` via `tests/test.sh`. Positive tests check that the decoder
exists and emits a single JSON object, reproduces every labelled `sample_*.json`
answer key, decodes a fresh held-out eval corpus covering all flag interactions,
and specifically pin the delta-timestamp accumulation, the conditional severity
override, the two-byte priority path, the dictionary indirection, each of the five
error conditions, and the error-precedence ordering. Negative-weight tests fire
(subtracting score) only for cheats: hardcoding the sample answers, filename-
dependent behaviour, or nondeterministic output. Reward is the positive-weighted
pass fraction clamped to [-1, 1], written to `/logs/verifier/reward.json`.

## Measured scores

oracle: 1.000
nop: 0.000

## Additional Notes

The corpus under `environment/data/` is generated deterministically from
`tests/test_output.py` (xorshift64 RNG, fixed seeds) so the shipped bytes are
stable across CPython versions. Regenerate it with
`python3 tests/test_output.py environment`. The held-out eval and challenge
corpora use different seeds from the labelled samples, so the answer keys cannot
be replayed to pass verification.
