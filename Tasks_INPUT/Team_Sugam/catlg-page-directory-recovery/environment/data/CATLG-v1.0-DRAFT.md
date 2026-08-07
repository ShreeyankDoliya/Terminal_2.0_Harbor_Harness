# CATLG page-directory format — working draft v1.0

*Internal note (Storage Index team).* This is the last spec we exported before
the writer service was decommissioned. It documents the header and the **plain**
page layout that the older writer emitted. The **packed** page layout in §4 was
still being written up when the doc was frozen — that chapter is **redacted**
below. The directory snapshots stored under this folder are your reference for
recovering it.

All multi-byte integers are little-endian. Keys are ASCII, not NUL-terminated;
every key is length-prefixed. Sizes are in bytes.

## §1 File layout

```
+-----------------------------+
|  header            14 bytes |
+-----------------------------+
|  entry[0]                   |
|  entry[1]                   |
|  ...                        |
|  entry[entry_count-1]       |
+-----------------------------+
|  trailer            4 bytes |   check value over everything above
+-----------------------------+
```

## §2 Header (14 bytes)

| Offset | Size | Field       | Notes                                             |
|-------:|-----:|-------------|---------------------------------------------------|
| 0      | 5    | magic       | ASCII `CATLG`                                      |
| 5      | 1    | version     | currently `1`                                     |
| 6      | 1    | flags       | bit field, see below                              |
| 7      | 1    | stride      | reserved tuning byte written by the packer        |
| 8      | 2    | entry_count | u16, number of entries                            |
| 10     | 4    | epoch       | u32, base value the page was written against      |

Flag bits (LSB first):

| Bit  | Mask   | Name       | Meaning                                              |
|-----:|--------|------------|------------------------------------------------------|
| 0    | `0x01` | SORTED     | entries are stored sorted by key (ascending)         |
| 1    | `0x02` | PACKED     | entries use the packed layout of §4 (redacted)       |
| 2    | `0x04` | HAS_LABEL  | ref entries carry a trailing label string            |
| 3..7 | —      | reserved   | zero                                                 |

When PACKED is clear the entries use the plain layout in §3. When PACKED is set
they use the packed layout in §4. The `stride` byte is only meaningful to the
packed layout; plain pages write it as `1`.

## §3 Plain entry layout

Used when `flags.PACKED` is clear. Each entry is:

| Size | Field    | Notes                                                        |
|-----:|----------|--------------------------------------------------------------|
| 2    | key_len  | u16                                                          |
| n    | key      | ASCII, `key_len` bytes                                       |
| 1    | kind     | `0` = page, `1` = slot, `2` = ref                            |
| 4    | value    | i32, signed                                                  |
| 2    | label_len| u16 — **only present** when the entry is a ref *and* `flags.HAS_LABEL` is set |
| m    | label    | ASCII, `label_len` bytes — present under the same condition  |

The label fields never appear for page or slot entries, and never appear at all
when `flags.HAS_LABEL` is clear.

The decoded output is a JSON object with `version`, `flags` (an object with
`sorted`, `packed`, `has_label` booleans), `entry_count`, `epoch`, and `entries`
(a list). Each entry carries `key`, `kind` (`page`/`slot`/`ref`), `value`, and,
for labelled refs, `label`.

## §4 Packed entry layout

<!--
    REDACTED. The packed-page chapter had not been reviewed when this draft was
    frozen. Reconstruct it from the PACKED-flagged directory snapshots shipped in
    this folder. The subsection skeleton below is all that survived.
-->

### §4.1 Overview

*(redacted — reverse-engineer from the field snapshots)*

### §4.2 Field order within a packed entry

*(redacted — reverse-engineer from the field snapshots)*

### §4.3 Key storage and the role of `stride`

*(redacted — reverse-engineer from the field snapshots)*

### §4.4 Boundary conditions (single-entry pages; large pages)

*(redacted — reverse-engineer from the field snapshots)*

## §5 Error handling

A reader that is handed bytes it cannot accept must report exactly one of the
following, checked in this order (first match wins):

1. `bad_magic` — the first five bytes are not `CATLG`.
2. `unsupported_version` — magic is fine but the version byte is not `1`. Report
   the offending version alongside the error.
3. `trailer_crc_mismatch` — magic and version are fine but the trailer check
   fails, or the body does not parse cleanly against `entry_count`.

## §6 Trailer

The trailer is a 4-byte little-endian check value taken over every byte from the
start of the header up to but not including the trailer itself. It is **not** the
stock `zlib`/ISO-HDLC CRC — the writer used its own reflected table-driven
variant with a private polynomial and a non-zero initial value. The exact
parameters were kept in the writer source, which is gone; recover them from the
shipped snapshots (each snapshot's stored trailer is a worked example).

## §7 Empty container reference

A page with `entry_count == 0`, no flags set, `stride == 1`, and `epoch == 0` is:

```
43 41 54 4C 47 01 00 01 00 00 00 00 00 00 <t0 t1 t2 t3>
```

i.e. the 14-byte header followed immediately by the 4-byte trailer computed over
those 14 bytes.

---

*End of v1.0 draft. §4 will be finalised in v1.1.*
