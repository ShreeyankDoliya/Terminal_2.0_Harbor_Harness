# LOGRC Log-Record Vault, v3 (DRAFT)

LOGRC is the on-disk container the fleet's log-shipping sidecar writes when it
rotates a batch of syslog records into cold storage. This draft is the only
written description that survived; a few sections were redacted during an
incident post-mortem. Some redacted conventions are exercised by the labelled
captures; others only appear in held-out files and must be reverse-engineered
from the format's internal consistency rather than from any answer key.

All multi-byte integers are little-endian. Offsets are byte offsets from the
start of the file. "uvarint" means an unsigned LEB128 varint (7 data bits per
byte, low byte first, continuation bit 0x80).

## §1. File layout

```
+-----------+----------+-----------+----------+---------+
|  header   | override | dictionary| records  | trailer |
| (14 bytes)|(0/1 byte)| (optional)|(variable)|(4 bytes)|
+-----------+----------+-----------+----------+---------+
```

The `override` and `dictionary` sections are present only when the matching
header flag is set (§2). Records are stored back-to-back in file order. The
trailer authenticates everything before it.

## §2. Header table (14 bytes)

| offset | width  | field        | notes |
|--------|--------|--------------|-------|
| 0..4   | 5 B    | magic        | ASCII `4c 4f 47 52 43`. Anything else is `bad_magic` (§7). |
| 5      | u8     | version      | Must be `3`. Otherwise `unsupported_version` (§7). |
| 6      | u8     | flags        | Bitfield, see below. |
| 7..8   | u16    | record_count | Number of records in the file. |
| 9..12  | u32    | epoch_base   | Base Unix timestamp for the batch. |
| 13     | u8     | header_crc8  | CRC-8 (poly 0x07, init 0x00) over bytes 0..12. |

Flags byte (bit 0 = least significant):

| bit | mask | name              | meaning |
|-----|------|-------------------|---------|
| 0   | 0x01 | DICT_PRESENT      | A tag dictionary section follows the header/override. |
| 1   | 0x02 | DELTA_TS          | Record timestamps are stored as deltas (see §5). |
| 2   | 0x04 | SEVERITY_OVERRIDE | A one-byte override section follows the header (see §3, §5). |
| 3   | 0x08 | BIG_PRIORITY      | Record priority is a u16 rather than a u8 (see §5). |
| 4   | 0x10 | XOR_MSG           | Record message bytes are masked before storage (see §5, redacted). |
| 5   | 0x20 | ROTATE_TAG        | Dictionary tag indices are rotated per record (see §5, redacted). |
| 6-7 | 0xC0 | reserved          | Must be zero. Any set reserved bit is `unsupported_flags` (§7). |

The `header_crc8` byte must be validated *before* `record_count` or any other
header field is trusted. A file whose header CRC does not match is rejected even
if its trailer would have matched.

## §3. Override section

Present only when SEVERITY_OVERRIDE is set. Exactly one byte: `override_severity`
(1..7). Its interaction with per-record severity is described in §5 — read that
interaction carefully, it does not apply to every record.

## §4. Dictionary section

Present only when DICT_PRESENT is set. Layout:

| width           | field      | notes |
|-----------------|------------|-------|
| u16             | dict_count | Number of tag strings. |
| dict_count × …  | entries    | Each: u8 length, then that many ASCII bytes. |

When DICT_PRESENT is set, each record's tag is a **uvarint index** into this
dictionary. When it is clear, each record instead carries an inline tag
(u8 length + ASCII bytes). The two encodings never appear together.

## §5. Records

Each record is emitted in file order using the field order below. Several field
widths and meanings depend on the header flags, so the record layout is not
fixed until the flags are known.

1. **priority** — u16 if BIG_PRIORITY else u8. The syslog priority. Derive
   `facility = priority >> 3` and `severity = priority & 0x07`.
2. **effective severity** — *(redacted — reverse-engineer from samples)* The
   labelled captures show the exact rule and the `severity_source` field that
   records which source won. Note that the override does not simply replace
   every record's severity.
3. **timestamp** — if DELTA_TS is clear, a u32 absolute Unix timestamp. If
   DELTA_TS is set, a uvarint delta. *(the base the delta is added to is
   redacted — the captures disambiguate whether it accumulates)*.
4. **tag** — resolved per §4. *(when ROTATE_TAG is set the stored index is
   not the literal dictionary index — a per-record rotation derived from the
   header and from state carried forward across the preceding records recovers
   the true index. The rotation is redacted; it cannot be recovered from any
   single record in isolation.)*
5. **message** — uvarint byte length, then that many ASCII bytes. *(when XOR_MSG
   is set the stored message bytes are masked with a per-record keystream before
   the length is written. The keystream is derived from the header and from
   state carried forward across the preceding records, so it is not a
   self-contained per-record function; its derivation is redacted. The decoded
   `message` is always the plain text.)*

## §6. Decoder output

For a valid file the decoder prints a JSON object with keys `version`, `flags`
(object with `dict_present`, `delta_ts`, `severity_override`, `big_priority`,
`xor_msg`, `rotate_tag` booleans), `record_count`, `epoch_base`, and `records`. Each record object has
`seq` (0-based file position), `priority`, `facility`, `severity`,
`severity_source`, `timestamp` (absolute), `tag`, and `message`. The labelled
`sample_NNN.json` answer keys are authoritative for exact key names and shapes.

## §7. Error paths

A decoder that rejects a file MUST print exactly one of these JSON objects to
stdout and exit zero:

1. `{"error": "bad_magic"}`
2. `{"error": "unsupported_version", "version": N}`
3. `{"error": "header_crc8_mismatch"}`
4. `{"error": "unsupported_flags", "flags": F}` — F is the raw flags byte.
5. `{"error": "trailer_crc_mismatch"}`

If more than one condition applies, report the first one in the list above.

## §8. Trailer

*(redacted — reverse-engineer from samples)*
