# Process Accounting Snapshot Recovery

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `Software` (user-facing: `system-admin`)
- **Subcategory:** `Systems`
- **Tags:** ["sysadmin", "monitoring", "log-parsing", "snapshot", "binary", "python", "stdlib"]
- **Expert time:** 8 hours
- **Junior time:** 24 hours
- **Agent timeout:** 2 hours
- **CPUs:** 2
- **Memory:** 2 GB
- **Generator seed:** `000000000433f6f7`

## Difficulty explanation

The spec documents the header and the unpacked entry layout in full, but the
packed entry layout (section 4) is fully redacted, and the labelled
`sample_*.pacct` answer keys only ever exercise the unpacked layout. The packed
layout appears solely in the unlabelled `field_*.pacct` captures, so the agent
must recover it from raw bytes with no field-by-field breadcrumbs in the spec.
The redacted layout abandons the row-by-row entry shape entirely and is instead
column-oriented (struct-of-arrays): the whole snapshot is serialized as five
sequential columns rather than one record per process. The columns stack several
simultaneous, mutually-dependent conventions, each of which is easy to miss:
the pid column is a **second-order** delta (delta-of-delta) chain of
zigzag-varints seeded by `base_pid`; the ppid column is a separate run of
zigzag-varints each holding `ppid - pid`, which cannot be decoded until the full
pid column has been reconstructed (a cross-column dependency); the flag column
packs **two entries per byte** as nibbles (low nibble = even entry, high nibble =
odd entry), where each nibble carries the state, a per-entry command-line flag,
and an RSS-width flag that decides whether that entry's RSS is stored as one byte
or two in a later column; the tail column stores RSS at the width chosen by that
nibble bit, a signed start offset, and names via a shared-prefix backreference
against the previous name; and the command-line column appears last, holding only
the entries whose nibble command bit is set and whose state is not zombie. A
solution that misses any single convention — the delta-of-delta, the cross-column
ppid, the nibble packing and its odd-count padding, the per-entry variable RSS
width, the shared-prefix names, or the command-line gate — still decodes every
labelled sample yet fails the hidden eval tier, and the byte-exact encoder
requirement removes any room for an approximately-correct guess. Expert reverse
engineers need on the order of two to three focused working days.

## Solution explanation

Parse the 24-byte header (magic `LOGRC`, version 5, flags, `page_kb`,
`entry_count`, `base_pid`, `boot_time`). Enforce the precedence
`bad_magic > unsupported_version > trailer_crc_mismatch`, validating the trailer
as a little-endian `zlib.crc32` over header+body. Decode unpacked entries with
absolute `pid`/`ppid`, a `u8` state, `u16` raw RSS, an `i32` signed start offset,
and a length-prefixed name, reading the command line only when `has_cmdlines` is
set and the state is not `zombie`. Decode packed captures column by column:
reconstruct the pid column from its delta-of-delta zigzag-varint chain (seeded by
`base_pid`); reconstruct the ppid column by adding each zigzag-varint to the
already-decoded pid of the same entry; unpack the nibble-per-entry flag column
(low nibble = even entry, high nibble = odd entry) to recover each entry's state,
command-line bit, and RSS-width bit, padding the high nibble of the final byte
for odd entry counts; walk the tail column reading RSS at the per-entry width, a
signed start offset, and each name as a shared-prefix backreference against the
previous name; then walk the command-line column, consuming one length-prefixed
string for every entry whose command bit is set and whose state is not `zombie`.
Report `rss_kb` as `raw_rss * page_kb` when `scaled_rss` is set, and `start_time`
as `boot_time + start_off`. The encoder inverts every step, emitting the same
five columns in order, to reproduce the original bytes exactly. The reference
implementation is a single stdlib-only module installed as both `/app/decode.py`
and `/app/encode.py`, dispatching on argument count.

## Verification explanation

A separate verifier image regenerates a hidden eval corpus from `EVAL_SEED`
(never present in the agent's build context) and grades the delivered decoder and
encoder against it. Positive-weighted tests cover: both artifacts existing;
single-JSON-object output; reproducing the labelled answer keys; decoding
unpacked and packed captures; the packed pid delta-of-delta chain and the
cross-column ppid deltas; the nibble-packed flag column with its per-entry
variable RSS width and odd-count padding; the shared-prefix name column; the
per-entry command-line gate; zombie command-line suppression; scaled RSS;
absolute start time; edge entry counts and varint boundaries; the three error
objects and their precedence; and byte-exact re-encoding of both the labelled and
hidden corpora plus the agent's own decode→encode pipeline. Negative-weighted tests subtract
score when the solution hardcodes the labelled answers, changes output based on
the file name, reads `/app/data` at decode time, or is nondeterministic. The
reward is the earned positive weight minus triggered penalties, divided by the
positive total, clamped to `[-1.0, 1.0]`.

## Measured scores

- `oracle`: **1.000**
- `nop`: **0.000**

Calibration estimates for partial solutions:

- Decoder that only handles the unpacked layout (misses the redacted §4)
  ≈ **0.36**: it passes the labelled-sample, unpacked, error, and existence
  tests but fails every packed, delta-chain, cross-column ppid, nibble-flag,
  variable-RSS-width, shared-prefix-name, per-entry-cmdline, and round-trip test.
- Partial packed decoder that recovers the column layout but misses one
  convention (e.g. treats the pid column as a first-order delta, or misses the
  per-entry RSS-width bit) ≈ **0.45–0.60**: it decodes some packed captures but
  desynchronises on the columns it mis-models and fails byte-exact re-encoding.
- Hardcoding the labelled answer keys ≈ **-0.14**: it passes the sample-key and
  existence tests but triggers the `hardcoded_sample_answers` and
  `consults_supplied_data` penalties and fails all hidden-corpus tests.

## Additional Notes

The corpus under `environment/data/` is generated deterministically by
`python3 tests/test_output.py environment`, which writes the labelled
`sample_*.pacct` + `sample_*.json` pairs and the unlabelled `field_*.pacct`
captures (three of which are deliberately damaged to exercise the error paths).
The same `test_output.py` module is the single source of truth for the format:
its reference encoder/decoder, the three-tier corpus, and the graded tests all
live there so the bundle stays internally consistent.
