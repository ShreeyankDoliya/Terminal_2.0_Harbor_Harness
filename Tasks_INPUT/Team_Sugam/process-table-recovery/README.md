# Process Table Recovery

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `Software` (user-facing: `system-admin`)
- **Subcategory:** `Systems`
- **Tags:** `sysadmin`, `ops`, `snapshot`, `binary`, `stdlib`
- **Expert time:** 16 hours
- **Junior time:** 48 hours
- **Agent timeout:** 2 hours
- **CPUs:** 2
- **Memory:** 2 GB
- **Generator seed:** `00000000047111ef`

## Difficulty explanation

The only surviving PROCT design note redacts section 4 -- the entire compact
record encoding -- and every labelled sample deliberately uses the plain,
version-1 layout. The answer keys therefore never reveal the hard cases. The
solver must infer four independent, silent conventions purely from unlabelled
field captures: zigzag/LEB128 delta-coded PIDs (`DELTA_PID`), LEB128
prefix-compressed command strings (`LCP_CMD`), an optional per-record thread-id
column (`HAS_TID`), and a version-2 trailing signed nice byte. Compounding
traps include a header CRC that covers a 16-byte prefix, reserved flag bits and
reserved header bytes that must be rejected as header CRC mismatches, a strict
four-way error precedence, and a byte-exact encoder that must reproduce every
LEB128 and prefix-compression choice. Any one convention decoded wrong silently
fails the hidden eval corpus while still passing the labelled samples.

## Solution explanation

Read `/app/data/PROCT-v1.0-DRAFT.md` to fix the 20-byte header, the
`header_crc` span (crc32 of the first 16 bytes), the plain record layout, the
JSON shape, and the error precedence, and confirm the plain path against the
labelled sample/answer pairs. Then reverse-engineer section 4 from the field
captures. Implement `decode()` with strict error precedence
(`bad_magic` > `unsupported_version` > `header_crc_mismatch`, which also fires
on set reserved bits or non-zero reserved bytes, > `trailer_crc_mismatch`),
always exiting 0, and implement `encode()` as its exact inverse using
`zlib.crc32` and `struct`. The reference solution is a single stdlib-only
program installed as both `/app/decode.py` and `/app/encode.py`.

## Verification explanation

A separate verifier image regenerates a private eval corpus from a seed that
never enters the agent container, covering every flag/version combination and
edge process counts. Positive tests check that both programs exist, that decoder
output is a single JSON object, that the labelled keys reproduce, that each
redacted convention and the plain layout decode correctly, that all four error
paths and their precedence hold, and that the encoder is byte-exact against the
labelled samples and the private eval corpus, including a full decode-then-encode
round trip through the agent's own programs. Negatively-weighted tests detect
hardcoded answers, filename-dependent behaviour, runtime dependence on
`/app/data`, and nondeterministic output.

## Measured scores

- `oracle`: **1.000**
- `nop`: **0.000**

Partial-credit estimates for a decoder that only handles the plain labelled
layout (no section-4 conventions, no encoder) land near **0.14** of the positive
weight, since the delta/lcp/tid/version-2/encoder/round-trip checks dominate the
weighting.

## Additional Notes

The compact section-4 conventions appear only in the unlabelled `field_*`
captures and in the verifier-only eval corpus, so reproducing the labelled
answer keys is necessary but far from sufficient. Regenerate `environment/data/`
with `python3 tests/test_output.py environment` after any change to the format
or seeds.
