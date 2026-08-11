# SAVEG Container Format, v1.0 (DRAFT)

Working draft of the SAVEG binary container. Several sections are still
redacted while the encoding stabilises - reverse-engineer the missing material
from the sample and field captures in `/app/data/` plus the worked examples in
§9. All multi-byte integers are little-endian. Offsets are byte offsets
from the start of the file unless noted otherwise.

## §1. File layout

A SAVEG container is exactly:

```
+-----------+-------------+---------+
|  header   |    body     | trailer |
| (16 bytes)| (variable)  |(4 bytes)|
+-----------+-------------+---------+
```

The body holds `record_count` records back-to-back. The trailer binds the
header and body together.

## §2. Header table

| offset  | width   | field         | notes |
|---------|---------|---------------|-------|
| 0..4    | 5 bytes | magic         | ASCII bytes `4d 4f 56 45 31`. Any other value is `bad_magic` (§7). |
| 5..6    | u16 LE  | record_count  | Number of records that follow in the body. |
| 7..10   | i32 LE  | base_value    | Signed initial value used by some record modes. See §4. |
| 11..13  | 3 bytes | reserved      | Must be `0x00 0x00 0x00`. The trailer (§8) binds these bytes when the bundle uses full-prefix CRC coverage. |
| 14      | u8      | version       | Must be `2`. Any other value is `unsupported_version` (§7). |
| 15      | u8      | flags         | Reserved flag byte. Bit 0 has meaning; bits 1..7 must be `0`. See §6. |

## §3. Records - raw mode

Every record starts with a **1-byte selector** followed by a key and a payload.
The selector packs three fields:

- bits `0` and `3` carry the payload **mode** number (`1` = raw, other documented values are redacted). The lower listed bit contributes value 1 and the higher listed bit contributes value 2.
- bit `5` carries the `WIDE_VALUE` flag (raw mode only): `1` = 32-bit payload, `0` = 16-bit.
- bit `7` carries the `LONG_KEY` flag: `1` = varint-length UTF-8 key, `0` = 1-byte key.
- bits `1, 2, 4, 6` must be `0`.

For **raw mode** (`mode == 1`) the record layout is:

| width                        | field       | notes |
|------------------------------|-------------|-------|
| u8                           | selector    | bits: `mode=1`, `WIDE_VALUE`, `LONG_KEY`. |
| 1 byte OR uvarint+UTF-8      | key         | one u8 when `LONG_KEY=0`; a uvarint length followed by that many UTF-8 bytes when `LONG_KEY=1`. |
| i32 LE (`WIDE_VALUE=1`) OR i16 LE (`WIDE_VALUE=0`) | value | signed. |

The decoded JSON object for a raw record is:

```json
{"key": <int or str>, "mode": "raw", "wide_value": true, "long_key": false,
 "raw_value": <int>, "value": <int>}
```

`value` equals `raw_value` in raw mode. Every `sample_NNN.svg` uses
raw mode exclusively so the reader can verify the header, selector byte layout,
key encoding, and payload width in isolation before deriving §4-§6.

## §4. Delta mode

*(redacted - reverse-engineer from the mixed captures in `field_NNN.svg`)*

## §5. Dictionary mode

*(redacted - reverse-engineer from the mixed captures in `field_NNN.svg`)*

## §6. State semantics

*(redacted - the cumulator and dictionary state are established by whichever
record modes are in use; the raw-only samples do not exercise them)*

## §7. Error paths

A decoder that rejects a file MUST print exactly one of these JSON objects to
stdout and exit `0`:

1. `{"error": "bad_magic"}` - the first five bytes are not exactly `4d 4f 56 45 31`.
2. `{"error": "unsupported_version", "version": N}` - magic is correct but the
   version byte is not `2`.
3. `{"error": "trailer_crc_mismatch"}` - magic and version are correct but the
   trailer check (§8) fails.

If more than one condition holds, report the first that matches in the order
above. Do not add any other keys or invent new error strings.

## §8. Trailer

The trailer is a single u32 LE holding `zlib.crc32` over the full file prefix before the trailer: magic, all header fields and the body.

## §9. Worked examples

### Worked delta record

With a running value of `10`, delta -3 is signed-LEB128 byte `7d`; the resolved value becomes `7`. 
Its selector mode number is `2` and a short key `2a` follows selector byte `08`.

### Worked dictionary record

Given the prior resolved values `[11, 22, 33]`, payload index byte `02` selects `11` using backward indexing.
The resolved value and the next running value both become `11`. Its selector mode number is `0`.

### Reference bytes for an empty container

An empty container has `record_count = 0`, `base_value = 0`, `flags = 0x00`,
and no records. Its complete bytes, including the trailer, are:

```
4d 4f 56 45 31 00 00 00 00 00 00 00 00 00 02 00 6c fd 2d 97
```
