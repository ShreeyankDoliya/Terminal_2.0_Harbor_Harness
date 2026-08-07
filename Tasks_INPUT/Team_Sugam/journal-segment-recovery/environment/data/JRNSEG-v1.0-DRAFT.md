# JRNSEG Write-Ahead Journal Segment Format, v1.0 (DRAFT)

This is the partial vendor specification for the JRNSEG segment format emitted
by the `fleet-journald` structured-logging daemon before it was retired. The
compact-layout section (Section 4) was never finished and is redacted below;
its behaviour must be reconstructed from the captured segments.

All multi-byte integers are **little-endian** UNLESS a field is explicitly
marked big-endian. Offsets are byte offsets from the start of the file. All
strings are ASCII. A segment is laid out as:

```
+-------------+----------------------+-----------+
|   header    |         body         |  trailer  |
|  (20 bytes) |  (block_count blocks)| (4 bytes) |
+-------------+----------------------+-----------+
```

## Section 1. Segment header (20 bytes)

| offset | width   | field       | notes |
|--------|---------|-------------|-------|
| 0..4   | 5 bytes | magic       | ASCII `4a 52 4e 53 47` (`JRNSG`). Any other value is `bad_magic` (Section 6). |
| 5      | u8      | version     | `1` or `2`. Any other value is `unsupported_version` (Section 6). |
| 6      | u8      | flags       | Bit 0 = INTERNED, bit 1 = DOD_TIME, bit 2 = XOR_FAC (compact facility masking; see Section 4.4, redacted), bits 3..7 reserved and MUST be 0. |
| 7..8   | u16     | block_count | Number of blocks in the body. |
| 9..12  | u32     | base_time   | Reference epoch seconds for timestamp reconstruction. |
| 13..15 | 3 bytes | reserved    | MUST be `00 00 00`. |
| 16..19 | u32     | header_crc  | `zlib.crc32` of the **first 16 bytes** of the file (offsets 0..15 inclusive, i.e. magic through the three reserved bytes; the header_crc field itself is not covered). |

If any reserved flag bit (bits 3..7) is set, or the reserved bytes are not
`00 00 00`, or the header CRC does not match, the file is rejected with
`header_crc_mismatch` (Section 6).

## Section 2. Body and block framing

The body is `block_count` blocks laid out back-to-back. Each block is framed:

| width  | field     | notes |
|--------|-----------|-------|
| u16    | block_len | Byte length of the block payload (the records only; excludes this length field and the block CRC). |
| bytes  | payload   | `block_len` bytes of record data (Section 3 / Section 4). |
| u32    | block_crc | **BIG-ENDIAN** `zlib.crc32` computed over the two `block_len` bytes followed by the `payload` bytes. |

Note carefully: the block CRC is the only big-endian integer in the format.
If any block CRC does not match, the file is rejected with
`block_crc_mismatch` and the zero-based index of the offending block (Section 6).

The block payload itself begins with a record count:

| width | field     | notes |
|-------|-----------|-------|
| uleb  | rec_count | Unsigned LEB128 count of records in this block. |

`rec_count` records follow, concatenated in order.

## Section 3. Record layout (base / simple form)

Every record begins with a packed classification byte followed by its fields.
The *simple* form below applies when the INTERNED and DOD_TIME flags are both
clear and the version is 1. The compact form is described in Section 4.

| width | field   | notes |
|-------|---------|-------|
| u8    | packed  | Low 3 bits = severity (0..7). High 5 bits = facility (0..23). |
| sleb  | ts_off  | Signed LEB128 (zigzag) offset. Absolute `timestamp = base_time + ts_off`. |
| uleb  | src_len | Length of the ASCII source string. |
| bytes | source  | `src_len` ASCII bytes. |
| uleb  | msg_len | Length of the ASCII message string. |
| bytes | message | `msg_len` ASCII bytes. |

`severity` and `facility` are decoded as separate integer fields. Signed
LEB128 uses standard zigzag mapping (`(n << 1) ^ (n >> 63)` on encode).

## Section 4. Compact layout (REDACTED)

The following subsections describe the space-saving conventions selected by the
header flags and by version 2. This section of the draft was never completed.
Reconstruct the exact wire behaviour from the unlabelled `field_*` captures.

### Section 4.1 INTERNED sources and strings

*(redacted -- recover from the field_* captures)* When bit 0 of the header
flags is set, repeated strings are not stored verbatim on every use; a
segment-wide table is built as the body is walked. A stored reference is
resolved against only a bounded, moving portion of that table rather than the
whole of it, so the same literal string can be encoded differently at different
points in the segment, and a string that is no longer reachable is written out
again. Reconstruct the exact reference base and the size of the reachable
region from the unlabelled `field_*` captures.

### Section 4.2 DOD_TIME timestamps

*(redacted -- recover from the field_* captures)*

### Section 4.3 Version 2 attribute maps

*(redacted -- recover from the field_* captures)*

### Section 4.4 XOR_FAC facility masking

*(redacted -- recover from the field_* captures)* When bit 2 of the header
flags is set, the facility bits carried in each record's packed byte are not
stored verbatim; the `severity` low bits are unaffected. The mask applied to a
record is not constant: a base value is derived from the segment header and the
block's position, and it then evolves from record to record within a block as a
function of the records already seen, so two records with the same facility in
the same block can carry different stored bits. The evolving state is reset at
each block boundary. The decoded JSON gains a boolean `flags.xor_fac`.
Reconstruct the exact base derivation, the per-record evolution, and the reset
point from the unlabelled `field_*` captures.

## Section 5. Decoded JSON shape

A valid segment decodes to a single JSON object:

```json
{
  "version": 1,
  "flags": {"interned": false, "dod_time": false},
  "block_count": 1,
  "base_time": 1700000000,
  "records": [
    {
      "severity": 3,
      "facility": 4,
      "timestamp": 1700000042,
      "source": "kernel",
      "message": "link up",
      "attrs": null
    }
  ]
}
```

`records` lists every record across every block, in file order. `timestamp`
is always the absolute reconstructed value. `attrs` is `null` unless the
version is 2, in which case it is an object of string keys to string values.

## Section 6. Trailer and error precedence

The trailer is a u32 little-endian `zlib.crc32` computed over every byte of the
file that precedes the trailer (the whole file minus its last four bytes).

A decoder that rejects a file MUST print exactly one of the following JSON
objects to stdout and exit zero:

1. `{"error": "bad_magic"}` -- the first five bytes are not `4a 52 4e 53 47`.
2. `{"error": "unsupported_version", "version": N}` -- magic is valid but the version byte is not 1 or 2.
3. `{"error": "header_crc_mismatch"}` -- magic and version are valid but a reserved flag bit is set, the reserved bytes are non-zero, or the header CRC fails.
4. `{"error": "block_crc_mismatch", "block": i}` -- the header is valid but block `i` (zero-based) fails its CRC.
5. `{"error": "trailer_crc_mismatch"}` -- header and all blocks are valid but the whole-file trailer CRC fails.

If more than one condition applies, report the first one in the list above.
