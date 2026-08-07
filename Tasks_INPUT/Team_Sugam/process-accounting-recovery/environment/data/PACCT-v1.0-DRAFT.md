# PACCT Process-Accounting Snapshot Format, v5 (DRAFT)

`PACCT` is the on-disk container the monitoring daemon wrote once per minute to
persist a snapshot of the live process table (a serialized `/proc`-style view).
This draft is the only surviving documentation. The team that maintained the
packed writer left, and **§4 (the packed entry layout) was never restored** — you
must reverse-engineer it from the captures under `/app/data/`.

All multi-byte integers are **little-endian**. All integers are **unsigned**
unless the field explicitly says signed. Offsets are byte offsets from the start
of the file unless noted otherwise.

## §1. File layout

A PACCT container is exactly:

```
+------------+-------------+---------+
|  header    |    body     | trailer |
| (24 bytes) | (variable)  |(4 bytes)|
+------------+-------------+---------+
```

The body is `entry_count` entries emitted back-to-back in file order. The
trailer authenticates header + body together.

## §2. Header table (24 bytes)

| offset | width  | field       | notes |
|--------|--------|-------------|-------|
| 0..4   | 5 B    | magic       | ASCII `4c 4f 47 52 43` (`LOGRC`). Any other value is `bad_magic` (§5). |
| 5      | u8     | version     | Must be `5`. Any other value is `unsupported_version` (§5). |
| 6      | u8     | flags       | Bitfield, see below. |
| 7      | u8     | page_kb     | RSS page size in KiB. Used as the RSS scaling factor (§3). |
| 8..9   | u16 LE | entry_count | Number of entries that follow. |
| 10..13 | u32 LE | base_pid    | Reference PID. Consumed by the packed layout (§4); ignored by the unpacked layout. |
| 14..21 | u64 LE | boot_time   | Unix epoch seconds of system boot. Each process start time is `boot_time + start_off`. |
| 22..23 | 2 B    | reserved    | Must be `0x00 0x00`. |

**flags byte (offset 6):**

| bit | mask | name         | meaning |
|-----|------|--------------|---------|
| 0   | 0x01 | HAS_CMDLINES | When clear, no command lines are stored anywhere in the body. When set, command lines may be present (see §3 for the unpacked gate). |
| 1   | 0x02 | DELTA_PIDS   | If set, entries use the **packed** layout (§4). If clear, entries use the **unpacked** layout (§3). |
| 2   | 0x04 | SCALED_RSS   | If set, `rss_kb = raw_rss * page_kb`. If clear, `rss_kb = raw_rss`. |

## §3. Unpacked entry layout (used when DELTA_PIDS is clear)

Each entry is:

| width           | field      | notes |
|-----------------|------------|-------|
| u32 LE          | pid        | Absolute process id. |
| u32 LE          | ppid       | Absolute parent process id. |
| u8              | state      | `0`=running, `1`=sleeping, `2`=stopped, `3`=zombie. |
| u16 LE          | raw_rss    | Resident pages. See SCALED_RSS for how this becomes `rss_kb`. |
| i32 LE          | start_off  | **Signed** offset added to `boot_time` to produce `start_time`. |
| u8              | name_len   | Length of the ASCII process name. |
| name_len × B    | name       | ASCII process name. |
| u8              | cmd_len    | **Present only when** `HAS_CMDLINES` is set **and** `state != zombie`. |
| cmd_len × B     | cmdline    | ASCII command line. Present under the same condition as `cmd_len`. |

When the cmdline fields are absent, the decoded `cmdline` is JSON `null`.

## §4. Packed entry layout (used when DELTA_PIDS is set)

*(redacted)*

The packed body serializes the same per-entry information as §3 — the decoded
document (§7) is identical in shape regardless of which layout produced it — but
the on-disk encoding differs and is not recorded in any surviving document. The
`base_pid` and `page_kb` header fields participate in this layout. Recover the
exact byte encoding from the packed captures under `/app/data/`.

## §5. Trailer

The trailer is `zlib.crc32` computed over the concatenation of header + body
(everything except the trailer itself), stored as a little-endian u32.

## §6. Error paths

A decoder that rejects a file MUST print exactly one of these JSON objects to
stdout and exit zero:

1. `{"error": "bad_magic"}` — the first five bytes are not exactly `4c 4f 47 52 43`.
2. `{"error": "unsupported_version", "version": N}` — magic is correct but the version byte `N` is not `5`.
3. `{"error": "trailer_crc_mismatch"}` — magic and version are correct but the trailer CRC does not match.

If multiple conditions apply, report the **first** one in the list above.

## §7. Decoded document shape

The decoder writes a single JSON object:

```json
{
  "version": 5,
  "flags": {"has_cmdlines": true, "delta_pids": false, "scaled_rss": true},
  "page_kb": 4,
  "entry_count": 2,
  "base_pid": 1000,
  "boot_time": 1700000000,
  "entries": [
    {"pid": 1, "ppid": 0, "state": "sleeping", "rss_kb": 2048,
     "start_time": 1700000005, "name": "init0", "cmdline": "init0 -D"},
    {"pid": 42, "ppid": 1, "state": "zombie", "rss_kb": 0,
     "start_time": 1699999990, "name": "sleep1", "cmdline": null}
  ]
}
```

`rss_kb` is the scaled value. `start_time` is absolute. `cmdline` is `null`
whenever no command line is stored for the entry.

## §8. Reference bytes for an empty unpacked container

An empty container has `entry_count = 0`, `flags = 0`, `page_kb = 4`,
`base_pid = 0`, `boot_time = 0`, and no entries. Compute its reference bytes with:

```
python3 -c "import zlib, struct; hdr=b'LOGRC'+bytes([5,0,4])+struct.pack('<H',0)+struct.pack('<I',0)+struct.pack('<Q',0)+b'\\x00\\x00'; print((hdr+struct.pack('<I', zlib.crc32(hdr))).hex(' '))"
```
