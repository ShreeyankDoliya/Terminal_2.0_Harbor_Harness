# WGHT1 Checkpoint Shard, v1.0 (DRAFT)

WGHT1 is the shard container our trainer writes when it checkpoints optimiser
state across data-parallel ranks. This draft was reconstructed from a design
review after the writer was deleted. Sections that were never reviewed are
marked *(not documented in this draft)* and have to be recovered from the
shards shipped alongside this file.

Fixed-width integers are little-endian. Offsets are byte offsets from the
start of the file.

## 1. File layout

```
+-----------+-----------+--------------+-------+---------+
|  header   |  records  | index table  | index | trailer |
| (12 bytes)|(variable) |  (variable)  | check |         |
+-----------+-----------+--------------+-------+---------+
```

There is no field pointing at the index table. It occupies the four bytes per
record immediately before the index check, which is itself immediately before
the four byte trailer, so its start is `len(file) - 8 - 4 * record_count`.

## 2. Header table

| offset | width | field        | notes |
|--------|-------|--------------|-------|
| 0..4   | 5 B   | magic        | ASCII bytes `57 47 48 54 31`. Any other value is `bad_magic` (section 6). |
| 5      | u8    | version      | Must be `3`. Any other value is `unsupported_version` (section 6). |
| 6..7   | u16   | flags        | Bit 0 set means the index table stores deltas rather than absolute offsets; see section 5. Every other bit is reserved and must be zero, and any reserved bit set is `reserved_flags_set` (section 6). |
| 8      | u8    | shard_index  | Zero-based rank that wrote this shard. |
| 9      | u8    | shard_total  | Number of shards in the checkpoint. |
| 10..11 | u16   | record_count | Number of records in the shard. |

## 3. Record layout

| width          | field    | notes |
|----------------|----------|-------|
| u8             | kind     | `0` dense, `1` sparse, `2` run-length. Any other value is `unsupported_record_kind` (section 6). |
| u8             | name_len | Length in bytes of the ASCII name. |
| name_len bytes | name     | ASCII, not NUL-terminated. |
| varint         | count    | Number of int32 values the record expands to. |
| variable       | payload  | See section 4. |

Every record expands to exactly `count` signed 32-bit values whatever its
kind.

Two variable-length encodings appear throughout. The unsigned one carries
seven bits per byte with a continuation flag, but the flag position and the
order of the seven-bit digits are *(not documented in this draft)*; values
below 128 occupy one byte and equal that byte, so the labelled shards only
show the single-byte case. The signed one wraps the unsigned one and is
**not** zig-zag; how it carries the sign is *(not documented in this draft)*,
and the labelled sparse shards are the only place it can be observed.

## 4. Payloads

**Kind 0, dense.** `count` int32 values, little-endian, in order.

**Kind 1, sparse.** Every position not carried by an entry holds zero.
Positions are grouped into fixed-size blocks of 64 positions. The payload is a
count of blocks, then for each block a block number, an entry count, and that
many entries, each a position field followed by a signed value. The position
field means one thing for the first entry of a block and another thing for
every later entry in the same block, so the accumulator does not run unbroken
across a record; the exact rule is *(not documented in this draft)*. Every
labelled sparse record fits inside a single block, so no labelled shard shows
what happens at a block boundary.

**Kind 2, run-length.** Pairs of a run field and a signed value, repeated
until `count` values have been produced. The run field is not the run length
itself; the relationship is *(not documented in this draft)* and is pinned by
the requirement that the expansion is exactly `count` values long. No labelled
shard contains a run-length record.

## 5. Index table and checks

The index table holds one `u32` per record. With bit 0 of `flags` clear each
entry is the absolute offset of the record with the same position. With bit 0
set the entries are stored differently and only reconstruct to those offsets
after a transformation that is *(not documented in this draft)*. An entry that
does not resolve to the start of its record is `index_offset_mismatch`
(section 6), checked only after the whole record region has been walked.

Both four byte checks are the same 32-bit rolling function: for each byte the
register is rotated left by seven bits, then the byte and the constant
`0x9E37` are added, all modulo 2 to the 32. Its initial register value is *(not
documented in this draft)* and is the same everywhere. The index check covers
the index table bytes alone. The trailer covers every byte before the index
table.

## 6. Rejection paths

A decoder that rejects a shard prints exactly one of the following JSON
objects and exits zero. When more than one condition holds, the first one in
this list wins:

1. `{"error": "bad_magic"}`
2. `{"error": "unsupported_version", "version": N}`
3. `{"error": "reserved_flags_set", "flags": F}` — `F` is the whole 16-bit flags field.
4. `{"error": "trailer_check_mismatch"}`
5. `{"error": "index_check_mismatch"}`
6. `{"error": "unsupported_record_kind", "record": I, "kind": K}`
7. `{"error": "index_offset_mismatch", "record": I}`

## 7. Worked example, dense

`sample_002.opt` is one dense record of a single value written by rank 0 of a
one-shard checkpoint:

```
57 47 48 54 31   magic
03               version
00 00            flags
00               shard_index
01               shard_total
01 00            record_count = 1
00               record 0 kind = dense
<u8 len> <name>  record 0 name
01               record 0 count = 1
<i32>            the one value
<u32>            index entry 0 = 12
<4 bytes>        index check
<4 bytes>        trailer
```
