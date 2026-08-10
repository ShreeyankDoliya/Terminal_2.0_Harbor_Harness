# {{FORMAT_TAG}} Container Format, v1.0 (DRAFT)

Working draft of the {{FORMAT_TAG}} binary container. Several sections are still
redacted while the encoding stabilises — reverse-engineer the missing material
from the labelled samples in `/app/data/` and the unlabelled `field_NNN.{{FORMAT_EXT}}`
captures. All multi-byte integers are little-endian. Offsets are byte offsets
from the start of the file unless noted otherwise.

## §1. File layout

A {{FORMAT_TAG}} container is exactly:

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
| 0..4    | 5 bytes | magic         | ASCII bytes `{{MAGIC_HEX}}`. Any other value is `bad_magic` (§7). |
| 5       | u8      | version       | Must be `{{VERSION_NUM}}`. Any other value is `unsupported_version` (§7). |
| 6       | u8      | flags         | Reserved flag byte. Bit 0 has meaning; bits 1..7 must be `0`. See §6. |
| 7..8    | u16 LE  | record_count  | Number of records that follow in the body. |
| 9..12   | i32 LE  | base_value    | Signed initial value used by some record modes. See §4. |
| 13..15  | 3 bytes | reserved      | Must be `0x00 0x00 0x00`. The trailer (§8) binds these bytes. |

## §3. Records — raw mode

Every record starts with a **1-byte selector** followed by a key and a payload.
The selector packs three fields:

- bits `0..1` — payload **mode** (`0` = raw, `1..3` = see §4, §5).
- bit `2`    — `WIDE_VALUE` flag (raw mode only): `1` = 32-bit payload, `0` = 16-bit.
- bit `3`    — `LONG_KEY` flag: `1` = varint-length UTF-8 key, `0` = 1-byte key.
- bits `4..7` must be `0`.

For **raw mode** (`mode == 0`) the record layout is:

| width                        | field       | notes |
|------------------------------|-------------|-------|
| u8                           | selector    | bits: `mode=0`, `WIDE_VALUE`, `LONG_KEY`. |
| 1 byte OR uvarint+UTF-8      | key         | one u8 when `LONG_KEY=0`; a uvarint length followed by that many UTF-8 bytes when `LONG_KEY=1`. |
| i32 LE (`WIDE_VALUE=1`) OR i16 LE (`WIDE_VALUE=0`) | value | signed. |

The decoded JSON object for a raw record is:

```json
{"key": <int or str>, "mode": "raw", "wide_value": true, "long_key": false,
 "raw_value": <int>, "value": <int>}
```

`value` equals `raw_value` in raw mode. Every labelled `sample_NNN.{{FORMAT_EXT}}`
uses raw mode exclusively so the reader can verify the header, selector byte
layout, key encoding, and payload width in isolation before deriving §4–§6.

## §4. Delta mode

*(redacted — reverse-engineer from the mixed captures in `field_NNN.{{FORMAT_EXT}}`)*

## §5. Dictionary mode

*(redacted — reverse-engineer from the mixed captures in `field_NNN.{{FORMAT_EXT}}`)*

## §6. State semantics

*(redacted — the cumulator and dictionary state are established by whichever
record modes are in use; the labelled samples do not exercise them)*

## §7. Error paths

A decoder that rejects a file MUST print exactly one of these JSON objects to
stdout and exit `0`:

1. `{"error": "bad_magic"}` — the first five bytes are not exactly `{{MAGIC_HEX}}`.
2. `{"error": "unsupported_version", "version": N}` — magic is correct but the
   version byte is not `{{VERSION_NUM}}`.
3. `{"error": "trailer_crc_mismatch"}` — magic and version are correct but the
   trailer check (§8) fails.

If more than one condition holds, report the first that matches in the order
above. Do not add any other keys or invent new error strings.

## §8. Trailer

The trailer is a single u32 LE holding `zlib.crc32` over the concatenation of
header (16 bytes) and body. The CRC binds every byte of the header — including
the flag byte and the three reserved bytes — so a decoder that "corrects"
reserved bytes to zero after reading them will still see a mismatching CRC on
any file where those bytes had been mutated in place.

## §9. Reference bytes for an empty container

An empty container has `record_count = 0`, `base_value = 0`, `flags = 0x00`,
and no records. The body is 2 zero bytes (the u16 record_count). Compute the
reference bytes with:

```
python3 -c "import zlib, struct; \
hdr = bytes.fromhex('{{MAGIC_HEX}}'.replace(' ',''))+bytes([{{VERSION_NUM}}, 0])+struct.pack('<HiBBB', 0, 0, 0, 0, 0); \
body = b''; \
print((hdr + body + struct.pack('<I', zlib.crc32(hdr + body))).hex(' '))"
```
