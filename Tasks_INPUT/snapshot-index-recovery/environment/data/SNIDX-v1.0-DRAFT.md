# SNIDX Container Format, v1.0 (DRAFT)

Internal specification of the snapshot-index container written by the FS-4
filesystem snapshot tool. This draft was prepared for review at the FS-4
handover and never finalised; §4 in particular was replaced with placeholder
headings before release.

All integers are little-endian and unsigned unless a line explicitly says
otherwise. Offsets are byte offsets from the start of the enclosing structure.

## §1. File layout

An SNIDX container is exactly the concatenation of:

```
+-----------+-------------+---------+
|  header   |   entries   | trailer |
| (16 bytes)| (variable)  |(4 bytes)|
+-----------+-------------+---------+
```

The header describes how many entries follow. Every entry is either UNPACKED
(§3) or PACKED (§4, redacted); which one is chosen for the whole file is
signalled by the header's `flags` byte. The trailer authenticates the file
with a CRC-32/ISO-HDLC checksum computed over every byte preceding it.

## §2. Header (16 bytes)

| offset | width       | field           | notes                                                                       |
|--------|-------------|-----------------|-----------------------------------------------------------------------------|
| 0..4   | 5 bytes     | magic           | ASCII bytes `S`, `N`, `I`, `D`, `X`. Any other value is `bad_magic` (§5).   |
| 5      | u8          | version         | Must be `1`. Any other value is `unsupported_version` (§5).                 |
| 6      | u8          | flags           | Bit 0 = HAS_TARGETS. Bit 1 = PACKED. Bits 2..7 are reserved and MUST be 0.  |
| 7..8   | u16 LE      | entry_count     | Number of entries. May be `0` (an empty container is legal).                |
| 9..12  | u32 LE      | base_time       | Unix-epoch seconds. Every entry's `mtime` is stored as an offset from this. |
| 13..15 | 3 bytes     | reserved        | Zero bytes. Decoders MAY check; encoders MUST write zeros here.             |

## §3. Entries — UNPACKED layout (flags.PACKED = 0)

Emitted back-to-back, `entry_count` of them, in file order. Each entry:

| width         | field         | notes                                                                                     |
|---------------|---------------|-------------------------------------------------------------------------------------------|
| u8            | name_len      | Length of the ASCII name in bytes. `1..255`. Zero-length names are not permitted.         |
| name_len × u8 | name          | ASCII bytes. Absolute-path convention (`/etc/hosts`) is customary; the format does not enforce it. |
| u8            | kind          | `0` = file, `1` = dir, `2` = symlink. Any other value is a decoder error.                 |
| u64 LE        | size          | File size in bytes. MUST be `0` when `kind` is not `file`.                                |
| i32 LE        | mtime_off     | Signed offset from `base_time`, in seconds. The absolute mtime is `base_time + mtime_off`. |
| u8            | target_len    | *Only present when `kind == symlink` AND `flags.HAS_TARGETS = 1`.* `0..255`.              |
| target_len ×u8| target        | *Only present when `kind == symlink` AND `flags.HAS_TARGETS = 1`.* ASCII bytes.           |

When `flags.HAS_TARGETS = 0`, symlinks omit both `target_len` and `target`. A
decoder MUST report `target = null` for symlink entries in that case; likewise
for entries whose kind is not `symlink`.

## §4. Entries — PACKED layout (flags.PACKED = 1)

<!-- REDACTED before release; §4 is being finalised for v1.1 and this
     placeholder will be replaced then. The four subsection headings below
     stand in for the missing prose. -->

### §4.1. Overview

*(redacted)*

### §4.2. Per-entry prefix representation

*(redacted)*

### §4.3. Interaction with `flags.HAS_TARGETS`

*(redacted)*

### §4.4. Boundary conditions (`entry_count == 1`; single-byte suffixes)

*(redacted)*

## §5. Error paths

A decoder that cannot parse the file MUST report one of these three errors as a
single-key JSON object on stdout and exit zero:

- `{"error": "bad_magic"}` — the first five bytes are not exactly `SNIDX`.
- `{"error": "unsupported_version", "version": N}` — the magic is correct but
  the version byte is not `1`. `N` is the integer value of the version byte.
- `{"error": "trailer_crc_mismatch"}` — the magic and version are correct but
  the trailer CRC does not match the CRC-32/ISO-HDLC of the preceding bytes.

If more than one condition applies to a file, the decoder reports whichever
comes first in the list above.

## §6. Trailer (4 bytes)

| offset | width  | field       | notes                                                     |
|--------|--------|-------------|-----------------------------------------------------------|
| 0..3   | u32 LE | trailer_crc | CRC-32/ISO-HDLC of every byte preceding the trailer.      |

The polynomial is `0xEDB88320` (little-endian), the standard used by `zlib`,
`gzip`, and `PNG`. Initial value `0xFFFFFFFF`, final XOR `0xFFFFFFFF`. Python's
`zlib.crc32(data) & 0xFFFFFFFF` returns exactly this quantity.

## §7. Reference values for interoperability

An empty container with `flags = 0` and `base_time = 0` is exactly:

```
53 4e 49 44 58 01 00 00 00 00 00 00 00 00 00 00 6b b7 5a 0a
```

(header `SNIDX\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00` followed by
trailer `0x0a5ab76b` little-endian). Decoders that fail to parse this file are
almost certainly getting the header or trailer wrong.

---

*End of v1.0 DRAFT. §4 will be finalised in v1.1.*
