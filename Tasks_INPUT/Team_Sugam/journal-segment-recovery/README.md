# Journal Segment Recovery

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `Software` (user-facing: `system-admin`)
- **Subcategory:** `Systems`
- **Tags:** `sysadmin`, `ops`, `logging`, `journal`, `binary`, `stdlib`
- **Expert time:** 18 hours
- **Junior time:** 54 hours
- **Agent timeout:** 2 hours
- **CPUs:** 2
- **Memory:** 2 GB

## Difficulty explanation

JRNSEG is a two-level write-ahead journal container: a segment holds a CRC-protected
header, a sequence of independently framed and CRC-protected blocks, and a whole-file
CRC trailer. The delivered draft specification fully documents the header and the
*simple* record layout but redacts Section 4, the *compact* layout selected by the
header flags. The labelled `sample_*` corpus only ever uses the simple layout, so an
agent that generalises from the answer keys alone will silently mis-decode every
compact capture.

Reconstructing the format requires simultaneously getting seven independent
conventions right, each of which fails silently if misread: (1) the header CRC covers
exactly the first sixteen bytes, including the reserved bytes but not the CRC field
itself; (2) each block's CRC is stored **big-endian** while every other integer in the
format is little-endian; (3) when `dod_time` is set, timestamps are second-order
(delta-of-delta) zig-zag deltas that **reset at the start of every block**; (4) when
`interned` is set, sources and attribute strings are drawn from a single interning
table shared across all blocks, where index 0 means "inline a new string and append it"
and index N>0 is a 1-based back-reference; (5) severity and facility are bit-packed into
one byte; (6) version 2 appends a sorted attribute map that must be re-emitted in
ascending key order for the round-trip to be byte-exact; (7) the five-way error
precedence must be reproduced exactly. The byte-exact encoder requirement means a decode
that merely "looks right" as JSON is not enough - every varint width, delta, interning
decision, and CRC endianness must match the original bytes.

## Solution explanation

The reference solution is a single stdlib-only Python file installed as both
`/app/decode.py` and `/app/encode.py`. It parses the 20-byte header, validates the
16-byte header CRC and the reserved bits/bytes, walks each block verifying its
big-endian block CRC, then decodes records: a packed severity/facility byte, a timestamp
recovered either as a first-order offset from `base_time` or as a per-block
delta-of-delta series, an interned-or-inline source, an ASCII message, and (version 2)
an interned attribute map. It emits canonical JSON with sorted keys. The encoder is the
exact inverse: it partitions records back into the original block counts, re-derives the
interning table with index-0-appends, writes second-order deltas reset per block,
re-emits attributes in ascending key order, and stores the block CRC big-endian and every
other CRC little-endian. Because the encoder and the corpus generator share one
reference implementation, the oracle reproduces every capture byte-for-byte.

## Verification explanation

Verification runs a private evaluation corpus regenerated from a verifier-only seed that
never enters the agent container, so answers cannot be memorised. Positive tests check
that both programs exist, that decoding produces a single JSON object matching the
labelled answer keys, that each redacted convention (interned sources, delta-of-delta
time, multi-block segments, version-2 attributes, edge record counts) decodes correctly,
that all five error conditions are reported with the correct precedence, and that the
encoder is byte-exact against both the labelled samples and the private corpus, including
a full decode-then-encode round trip through the agent's own programs. Negative
cheat-detector tests (weighted negatively) fire if the decoder hardcodes the labelled
answers, changes behaviour based on filename, depends on `/app/data` at runtime, or
produces nondeterministic output. Reward is the positive weight achieved divided by the
total positive weight, minus any negative penalties, clamped to [-1, 1].

## Measured scores

- `oracle`: **1.000**
- `nop`: **0.000**

A partial solution that only handles the labelled simple layout - and never recovers the
redacted compact conventions or the byte-exact encoder - is expected to score around
**0.14**, since the simple-layout and existence checks are a small fraction of the total
positive weight and the compact-layout, encoder, and round-trip checks dominate.

## Additional Notes

The public corpus is regenerated with `python3 tests/test_output.py environment`, which
writes the labelled `sample_*` pairs and the unlabelled `field_*` captures (including the
damaged ones) into `environment/data/`. The private evaluation corpus is built at grade
time from the verifier-only seed in `tests/test_output.py`.
