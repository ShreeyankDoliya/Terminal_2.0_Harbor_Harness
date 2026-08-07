# PROCT Process-Table Snapshot Format, v1.0 (DRAFT, partially redacted)

This is the only surviving design note for PROCT, the on-disk container the
retired `fleet-snapshotd` agent wrote once per host per capture. Section 4 --
the per-record body encoding that the "compact" captures used -- was redacted
before the document was archived. The plain (uncompressed) record layout in
section 3 was left intact. You must recover section 4 from the captures.

All multi-byte integers are LITTLE-ENDIAN. Offsets are byte offsets from the
start of the file. All strings are ASCII.

## §1. File layout

```
+------------------+-----------------------+------------------+
|      header      |         body          |     trailer      |
|    (20 bytes)    | (proc_count records)  |    (4 bytes)     |
+------------------+-----------------------+------------------+
```

## §2. Header (fixed 20 bytes)

| offset | width | field       | notes |
|--------|-------|-------------|-------|
| 0..4   | 5s    | magic       | ASCII `PROCT` = `50 52 4f 43 54`. Otherwise `bad_magic` (§6). |
| 5      | u8    | version     | `1` or `2`. Otherwise `unsupported_version` (§6). |
| 6      | u8    | flags       | Bit0 `DELTA_PID`, bit1 `LCP_CMD`, bit2 `HAS_TID`. Bits 3..7 are reserved and MUST be 0. |
| 7..8   | u16   | proc_count  | Number of process records in the body. |
| 9..12  | u32   | boot_time   | Absolute epoch seconds of host boot. Per-record start times are offsets from this. |
| 13..15 | 3s    | reserved    | MUST be `00 00 00`. |
| 16..19 | u32   | header_crc  | `zlib.crc32` of the FIRST 16 header bytes (offsets 0..15, i.e. magic..boot_time). The 3 reserved bytes are NOT part of this CRC. |

Note carefully: `header_crc` covers offsets 0..15 inclusive (16 bytes), which
includes magic, version, flags, proc_count and boot_time, but STOPS before the
3 reserved bytes at offsets 13..15. (Offsets 13..15 fall inside the 16-byte
span, so they ARE covered; the bytes excluded are 16..19, the CRC field
itself.) The reserved bytes are validated separately by an exact `00 00 00`
compare, not by the CRC.

## §3. Body -- PLAIN record layout (flags all clear, version 1)

When `DELTA_PID`, `LCP_CMD` and `HAS_TID` are all clear and version is 1, each
of the `proc_count` records is exactly:

| width | field    | notes |
|-------|----------|-------|
| u32   | pid      | Process id. |
| u32   | ppid     | Parent process id. |
| u8    | state    | Low nibble = state code: 0=R 1=S 2=D 3=Z 4=T 5=I. High nibble = bit4 KERNEL_THREAD, bit5 SESSION_LEADER, bit6 TRACED, bit7 reserved (MUST be 0). |
| sleb  | start_off| Signed LEB128 (zigzag). Absolute start = `boot_time + start_off`. |
| uleb  | rss_pages| Unsigned LEB128, count of 4096-byte pages. JSON emits `rss_bytes = rss_pages * 4096`. |
| uleb  | cmd_len  | Unsigned LEB128 length of the command string. |
| cmd_len bytes | cmd | ASCII command line. |

The labelled `sample_NNN.psnp` / `sample_NNN.json` pairs are all plain,
version-1 captures, so they exercise exactly this layout and nothing more.

## §4. Body -- COMPACT record layout  *(REDACTED)*

*(The subsection that documented the flag-driven and version-2 encodings was
removed before archival. Only the surviving subsection headers are shown. The
`field_NNN.psnp` captures set these flags / use version 2, and are NOT
labelled. Recover the exact byte encodings from them.)*

- §4.1 `DELTA_PID` set -- *(redacted: the `pid` field is no longer stored as a
  plain u32.)*
- §4.2 `LCP_CMD` set -- *(redacted: the `cmd` field no longer stores the full
  string.)*
- §4.3 `HAS_TID` set -- *(redacted: an additional per-record column appears.)*
- §4.4 version 2 -- *(redacted: an additional trailing per-record field
  appears; absent in version 1.)*

Every other field in a record (ppid, state, start_off, rss_pages) keeps its
§3 meaning and position regardless of flags or version.

## §5. Decoded JSON shape

`python3 /app/decode.py <file.psnp>` prints exactly one JSON object followed by
a newline, keys sorted, all numbers integers:

```
{
  "version": 1,
  "flags": {"delta_pid": false, "lcp_cmd": false, "has_tid": false},
  "proc_count": 1,
  "boot_time": 1650000000,
  "processes": [
    {
      "pid": 1, "ppid": 0, "state": "S",
      "kernel_thread": false, "session_leader": true, "traced": false,
      "start": 1650000003, "rss_bytes": 8192,
      "cmd": "/usr/lib/systemd/systemd",
      "tid": null, "nice": null
    }
  ]
}
```

`tid` is `null` unless `HAS_TID` is set; `nice` is `null` unless version is 2.
`state` is the single-letter code. `rss_bytes` is always a multiple of 4096.

## §6. Trailer and error precedence

The trailer is a u32 `file_crc` = `zlib.crc32` of every preceding byte (the
full header plus the whole body).

A decoder that rejects a file MUST print exactly one of these JSON objects and
exit 0. When more than one applies, report the FIRST in this order:

1. `{"error": "bad_magic"}` -- bytes 0..4 are not `PROCT`.
2. `{"error": "unsupported_version", "version": N}` -- version is not 1 or 2.
3. `{"error": "header_crc_mismatch"}` -- `header_crc` does not match, OR a
   reserved flag bit is set, OR the reserved bytes are not `00 00 00`.
4. `{"error": "trailer_crc_mismatch"}` -- the trailer `file_crc` does not match.
