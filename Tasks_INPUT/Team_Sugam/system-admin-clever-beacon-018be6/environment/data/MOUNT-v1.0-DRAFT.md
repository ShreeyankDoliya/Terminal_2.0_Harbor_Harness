# CRONT mount-table snapshot container — v1.0 (DRAFT, partially redacted)

> Status: **DRAFT**. Several subsections below were redacted before this copy
> was archived. The redacted mechanics are still exercised by the captures in
> this directory; recover them from the labelled and unlabelled samples.

`CRONT` is the on-disk container emitted by the fleet mount-snapshot daemon. A
snapshot records the mount table of one host at one instant. Every integer in
the container is little-endian unless stated otherwise.

## 1. Header (fixed, 16 bytes)

| Offset | Size | Field         | Notes                                             |
|-------:|-----:|---------------|---------------------------------------------------|
| 0      | 5    | magic         | ASCII `CRONT`                                      |
| 5      | 1    | version       | see §6                                            |
| 6      | 1    | flags         | bitfield, see §2                                  |
| 7      | 2    | entry_count   | u16, number of mount records                      |
| 9      | 4    | base_time     | u32, epoch seconds; per-entry times are deltas    |
| 13     | 3    | reserved      | zero on write; ignore on read                     |

## 2. Flag bits (header byte 6)

| Bit  | Mask   | Name              | Meaning                                       |
|-----:|-------:|-------------------|-----------------------------------------------|
| 0    | `0x01` | `HAS_OPTIONS`     | each record carries an fs-options string      |
| 1    | `0x02` | `PACKED`          | device paths use the packed layout (§4)       |
| 2    | `0x04` | `HAS_FSCK`        | each record carries dump/pass fsck bytes       |
| 3    | `0x08` | `ROT_INODE`       | stored `inode` is masked (see §5.3, redacted) |
| 4    | `0x10` | `MTIME_CHAIN`     | `mtime_delta` uses the chained form (§5.4, redacted) |
| 5    | `0x20` | `MP_TABLE`        | `mount_point` uses the intern table (§5.5, redacted) |

`flags` names in decoded output must always be present as booleans, regardless
of whether the bit is set. The decoded `flags` object carries one boolean per
bit above: `has_options`, `packed`, `has_fsck`, `rot_inode`, `mtime_chain`,
`mp_table`.

## 3. Records

`entry_count` records follow the header in file order. Each record is:

```
device      (path, §4)
mount_point (path, §4 — always uses the UNPACKED path form)
fstype      (1-byte length, then that many ASCII bytes)
size_bytes  (unsigned varint, §5.1)
inode       (unsigned varint, §5.1)
mtime_delta (signed varint, §5.2) — absolute mtime = base_time + mtime_delta
[fs_options] (unpacked path-style string, present only when HAS_OPTIONS)
[dump]       (1 byte, present only when HAS_FSCK)
[passno]     (1 byte, present only when HAS_FSCK)
```

Decoded record shape (all integers are ints, absolute values):

```json
{"device": "/dev/sda1", "mount_point": "/", "fstype": "ext4",
 "size_bytes": 250, "inode": 2, "mtime": 1700000042,
 "options": "rw,relatime", "dump": 0, "passno": 1}
```

`options` is `null` when `HAS_OPTIONS` is clear. `dump` and `passno` are `null`
when `HAS_FSCK` is clear.

## 4. Path encoding — REDACTED

Unpacked paths are: `1-byte length`, then that many ASCII bytes.

The **packed** device-path layout used when `PACKED` is set was redacted from
this draft. What survives of the note:

> …packed device paths are delta-coded against **the previous record's device
> path**… the first packed record cannot share anything… mount_point never uses
> the packed form…

Recover the exact packed byte layout from the captures.

## 5. Varints

### 5.1 Unsigned varint (LEB128)
Base-128, little-endian groups; low 7 bits are payload, high bit `0x80` means
"another byte follows".

### 5.2 Signed varint — REDACTED
The signed encoding used for `mtime_delta` was redacted. It is a standard
mapping onto the unsigned varint of §5.1; recover which one from the captures
(hint: deltas are small and both signs occur).

### 5.3 Inode masking (`ROT_INODE`) — REDACTED
When `ROT_INODE` is set, the `inode` field on the wire is not the plain value;
it is combined with a per-record mask before storage and must be recovered on
read. The decoded `inode` in the output is always the plain absolute value. The
exact mask derivation was redacted from this draft.

> …the mask is derived from fields already parsed within the same record and
> the record's position… recover it from the captures…

### 5.4 Chained mtime (`MTIME_CHAIN`) — REDACTED
When `MTIME_CHAIN` is set, the stored `mtime_delta` varint is not measured
against `base_time` directly; the per-record deltas are themselves chained
across records. The decoded `mtime` in the output is always absolute
(`base_time + resolved delta`). The exact chaining rule was redacted.

### 5.5 Mount-point intern table (`MP_TABLE`) — REDACTED
When `MP_TABLE` is set, `mount_point` values are not stored inline every time;
repeated paths are referenced through a small rolling intern table that only
remembers the most recent distinct entries, so a path that scrolls out of the
window is written inline again. The decoded `mount_point` in the output is always
the fully resolved absolute string. The exact window size and reference/inline
encoding were redacted from this draft.

> …only `mount_point` uses the table; `device` still follows §4 and `fstype`,
> `fs_options` are always inline… index 0 means a fresh inline entry… recover the
> window bookkeeping from the captures…

## 6. Versions

Only one `version` value is currently produced by the daemon and must be
accepted. Any other value is rejected as unsupported. (The accepted value is not
written here; read it from the captures.)

## 7. Trailer & integrity

The container ends with a 4-byte trailer: the CRC-32 (as used by `zlib.crc32`)
of every byte before the trailer, stored as u32.

## 8. Rejection rules

Reject and emit exactly one error object, in this precedence order:

1. `{"error": "bad_magic"}` — first 5 bytes are not `CRONT`.
2. `{"error": "unsupported_version", "version": N}` — version byte `N` is not
   the accepted value.
3. `{"error": "trailer_crc_mismatch"}` — stored CRC does not match.
