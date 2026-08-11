# {{FORMAT_TAG}} Container Format, v1.0 (DRAFT)

Working draft of the {{FORMAT_TAG}} binary container. Several sections are still
redacted while the encoding stabilises - reverse-engineer the missing material
from the sample and field captures in `/app/data/` plus the worked examples in
§9. All multi-byte integers are little-endian. Offsets are byte offsets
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

{{GRAMMAR_HEADER_TABLE}}

## §3. Records - raw mode

Every record starts with a **1-byte selector** followed by a key and a payload.
The selector packs three fields:

{{GRAMMAR_SELECTOR_DOC}}

For **raw mode** (`mode == {{GRAMMAR_RAW_MODE_ID}}`) the record layout is:

| width                        | field       | notes |
|------------------------------|-------------|-------|
| u8                           | selector    | bits: `mode={{GRAMMAR_RAW_MODE_ID}}`, `WIDE_VALUE`, `LONG_KEY`. |
| 1 byte OR uvarint+UTF-8      | key         | one u8 when `LONG_KEY=0`; a uvarint length followed by that many UTF-8 bytes when `LONG_KEY=1`. |
| i32 LE (`WIDE_VALUE=1`) OR i16 LE (`WIDE_VALUE=0`) | value | signed. |

The decoded JSON object for a raw record is:

```json
{"key": <int or str>, "mode": "raw", "wide_value": true, "long_key": false,
 "raw_value": <int>, "value": <int>}
```

`value` equals `raw_value` in raw mode. Every `sample_NNN.{{FORMAT_EXT}}` uses
raw mode exclusively so the reader can verify the header, selector byte layout,
key encoding, and payload width in isolation before deriving §4-§6.

## §4. Delta mode

*(redacted - reverse-engineer from the mixed captures in `field_NNN.{{FORMAT_EXT}}`)*

## §5. Dictionary mode

*(redacted - reverse-engineer from the mixed captures in `field_NNN.{{FORMAT_EXT}}`)*

## §6. State semantics

*(redacted - the cumulator and dictionary state are established by whichever
record modes are in use; the raw-only samples do not exercise them)*

## §7. Error paths

A decoder that rejects a file MUST print exactly one of these JSON objects to
stdout and exit `0`:

1. `{"error": "bad_magic"}` - the first five bytes are not exactly `{{MAGIC_HEX}}`.
2. `{"error": "unsupported_version", "version": N}` - magic is correct but the
   version byte is not `{{VERSION_NUM}}`.
3. `{"error": "trailer_crc_mismatch"}` - magic and version are correct but the
   trailer check (§8) fails.

If more than one condition holds, report the first that matches in the order
above. Do not add any other keys or invent new error strings.

## §8. Trailer

The trailer is a single u32 LE holding `zlib.crc32` over {{GRAMMAR_CRC_DOC}}.

## §9. Worked examples

{{GRAMMAR_WORKED_EXAMPLES}}

### Reference bytes for an empty container

An empty container has `record_count = 0`, `base_value = 0`, `flags = 0x00`,
and no records. Its complete bytes, including the trailer, are:

```
{{GRAMMAR_EMPTY_HEX}}
```
