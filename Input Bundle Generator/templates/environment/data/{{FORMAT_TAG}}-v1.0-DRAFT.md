# {{FORMAT_TAG}} Container Format, v1.0 (DRAFT)

This draft describes the tiny starter format used by the bundle scaffolder. Authors should replace or redact sections when adapting the template to a real task.

All multi-byte integers are little-endian. Offsets are byte offsets from the start of the file unless noted otherwise.

## §1. File layout

A {{FORMAT_TAG}} container is exactly:

```
+-----------+-------------+---------+
|  header   |    body     | trailer |
| (7 bytes) | (variable)  |(4 bytes)|
+-----------+-------------+---------+
```

The body begins with an entry count and then stores that many entries. The trailer authenticates the header and body.

## §2. Header table

| offset | width   | field    | notes |
|--------|---------|----------|-------|
| 0..4   | 5 bytes | magic    | ASCII bytes `{{MAGIC_HEX}}`. Any other value is `bad_magic` (§5). |
| 5      | u8      | version  | Must be `{{VERSION_NUM}}`. Any other value is `unsupported_version` (§5). |
| 6      | u8      | reserved | Must be `0x00`. |

## §3. Body (entries)

The body starts immediately after the header:

| width  | field       | notes |
|--------|-------------|-------|
| u16 LE | entry_count | Number of entries that follow. |

Each entry is emitted back-to-back in file order:

| width           | field     | notes |
|-----------------|-----------|-------|
| u8              | key_len   | Length of the ASCII key in bytes. |
| key_len × bytes | key       | ASCII key bytes. |
| i32 LE          | value_i32 | Signed integer value. |

The decoder output is a JSON object with `version`, `entry_count`, and `entries`. Each entry has `key` and `value`.

## §4. Trailer

*(redacted — reverse-engineer from samples)*

## §5. Error paths

A decoder that rejects a file MUST print one of these JSON objects to stdout and exit zero:

1. `{"error": "bad_magic"}` — the first five bytes are not exactly `{{MAGIC_HEX}}`.
2. `{"error": "unsupported_version", "version": N}` — magic is correct but the version byte is not `{{VERSION_NUM}}`.
3. `{"error": "trailer_crc_mismatch"}` — magic and version are correct but the trailer check fails.

If multiple conditions apply, report the first condition in the list above.

## §6. Reference bytes for empty container

An empty container has `entry_count = 0` and no entries.  Its byte layout is:

```
<magic 5 bytes> <version=1 byte> <reserved=0x00> <entry_count=0x00 0x00> <crc32-le 4 bytes>
```

For this bundle's format: `{{MAGIC_HEX}} {{VERSION_NUM_HEX}} 00 00 00 <crc32>`.
The trailer is `zlib.crc32` over the concatenation of header + body, encoded as a little-endian u32.  Compute the empty-container reference by running:

```
python3 -c "import zlib, struct; hdr=bytes.fromhex('{{MAGIC_HEX}}'.replace(' ',''))+bytes([{{VERSION_NUM}}, 0])+b'\\x00\\x00'; print((hdr+struct.pack('<I', zlib.crc32(hdr))).hex(' '))"
```
