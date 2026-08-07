# PARQM Evaluation Page, v1.0 (DRAFT)

PARQM is the columnar page our evaluation harness writes when it materialises a
run's results for offline scoring. This draft was reconstructed from a design
review after the writer was deleted. Parts that were never reviewed are marked
*(not documented in this draft)* and have to be recovered from the pages
shipped alongside this file.

Fixed-width integers are little-endian. Offsets are byte offsets from the
start of the file.

## 1. File layout

```
+-----------+---------------------+-----------------+---------+
|  header   | column descriptors  |  column blocks  | trailer |
| (12 bytes)|     (variable)      |   (variable)    |(4 bytes)|
+-----------+---------------------+-----------------+---------+
```

Descriptors follow the header back to back, one per column, in column order.
The column blocks occupy the rest of the file before the trailer, each exactly
as long as its descriptor declares. The order in which the blocks are laid
down is *(not documented in this draft)*. Every labelled page has exactly one
column, so no labelled page settles it.

## 2. Header table

| offset | width | field        | notes |
|--------|-------|--------------|-------|
| 0..4   | 5 B   | magic        | ASCII bytes `50 41 52 51 4d`. Any other value is `bad_magic` (section 6). |
| 5      | u8    | version      | Must be `4`. Any other value is `unsupported_version` (section 6). |
| 6..7   | u16   | flags        | Every bit is reserved in this version and must be zero. Any bit set is `reserved_flags_set` (section 6). |
| 8      | u8    | column_count | Number of columns. At least 1. |
| 9      | u8    | page_index   | Zero-based page number within the run. |
| 10..11 | u16   | row_count    | Rows in this page. Every column has exactly this many values. |

## 3. Column descriptors

| width          | field    | notes |
|----------------|----------|-------|
| u8             | name_len | Length in bytes of the ASCII name. |
| name_len bytes | name     | ASCII, not NUL-terminated. |
| u8             | type     | `0` int32, `1` boolean, `2` string. |
| u8             | encoding | `0` plain, `1` run-length, `2` dictionary. |
| u8             | flags    | Bit 0 set means the column is nullable. |
| u32            | data_len | Exact byte length of this column's block. |

Integer columns accept all three encodings. Boolean columns accept plain only.
String columns accept dictionary only. Any other pairing is
`unsupported_encoding` (section 6), and that check runs over every descriptor
before any block is read.

## 4. Column blocks

A nullable column's block starts with a bitmap of `ceil(row_count / 8)` bytes,
one bit per row in row order. Which end of a byte the first row occupies, and
which polarity means present, are *(not documented in this draft)*. Encoded
values follow the bitmap and are stored **only for the rows the bitmap marks
present**. A non-nullable column has no bitmap and stores one value per row.

Let `n` be the number of stored values for the column.

**Boolean, plain.** `ceil(n / 8)` bytes, one bit per stored value, in order,
using the same bit order as the bitmap.

**Integer, plain.** `n` int32 values in order.

**Integer, run-length.** Pairs of a run field and a signed value, repeated
until `n` values have been produced. The run field is not the run length
itself and the relationship is *(not documented in this draft)*; it is pinned
by the requirement that the expansion is exactly `n` values long. The run
field is an unsigned variable-length integer, seven bits per byte with the
continuation flag in the high bit and the least significant digit first. The
signed value beside it wraps the same encoding but is **not** zig-zag; how it
carries the sign is *(not documented in this draft)*.

**Integer or string, dictionary.** A `u16` entry count, then the entries, then
`n` bit-packed indices into them. Integer entries are int32 each; string
entries are a `u8` length followed by that many ASCII bytes. Indices are
packed with the same bit order as the bitmaps and the leftover bits of the
final byte are zero. The index width in bits is a function of the entry count
alone and is *(not documented in this draft)*; it is not always the smallest
width that can address the entries.

A column whose parsed contents do not consume exactly `data_len` bytes is
`column_length_mismatch` (section 6).

## 5. Trailer

Four bytes, little-endian, holding a two-lane additive check over every
preceding byte: for each byte lane A takes the byte and lane B takes lane A,
both reduced modulo a fixed prime below 2 to the 16 that is **not** the one
Adler-32 uses. The result packs lane B in the high half and lane A in the low
half. The modulus and both starting lane values are *(not documented in this
draft)* and are the same for every page.

## 6. Decoded shape and rejection paths

A decoded page reports `version`, `page_index`, `row_count` and one entry per
column carrying the column name, its type as the string `i32`, `bool` or
`str`, and its full value list of exactly `row_count` entries with JSON `null`
at every absent row.

A decoder that rejects a page prints exactly one of these and exits zero,
first match in this list winning:

1. `{"error": "bad_magic"}`
2. `{"error": "unsupported_version", "version": N}`
3. `{"error": "reserved_flags_set", "flags": F}`
4. `{"error": "trailer_check_mismatch"}`
5. `{"error": "unsupported_encoding", "column": I, "type": T, "encoding": E}`
6. `{"error": "column_length_mismatch", "column": I}`
