A retired fleet-monitoring agent, `fleet-snapshotd`, wrote a per-host binary
process-table snapshot format called **PROCT** (extension `.psnp`). The team
that built it has left, and the only surviving design note --
`/app/data/PROCT-v1.0-DRAFT.md` -- has its most important section (the compact
record encoding, section 4) redacted. Your job is to recover working tooling
for the format.

Everything you may inspect while solving is in `/app/data/`:

- `sample_NNN.psnp` each sit next to a `sample_NNN.json` answer key showing
  exactly what a correct decoder must print for that input. **Every labelled
  sample is a *plain*, version-1 capture** (all flag bits clear), so the
  samples only exercise section 3 of the spec.
- `field_NNN.psnp` are additional captures with **no answer keys**. Some set
  the `DELTA_PID` / `LCP_CMD` / `HAS_TID` flags, some are version 2, and a few
  are deliberately damaged. The redacted section-4 conventions can only be
  reverse-engineered from these.

Deliver **two** programs:

- `python3 /app/decode.py <input.psnp>` -- prints exactly one JSON object to
  stdout followed by one newline, then exits 0 (including for damaged inputs,
  which print the specified error object).
- `python3 /app/encode.py <doc.json> <output.psnp>` -- reads a JSON document in
  the decoder's output shape and writes a `.psnp` file that is **byte-for-byte
  identical** to the original capture. Encoding then decoding (and decoding then
  encoding) must round-trip exactly.

A decoded valid file has this shape (keys sorted here for clarity; integers
only; `tid` is null unless `HAS_TID`, `nice` is null unless version 2):

```json
{
  "version": 1,
  "flags": {"delta_pid": false, "lcp_cmd": false, "has_tid": false},
  "proc_count": 1,
  "boot_time": 1650000000,
  "processes": [
    {"pid": 1, "ppid": 0, "state": "S", "kernel_thread": false,
     "session_leader": true, "traced": false, "start": 1650000003,
     "rss_bytes": 8192, "cmd": "/usr/lib/systemd/systemd",
     "tid": null, "nice": null}
  ]
}
```

Semantics you must honor: `boot_time` is absolute epoch seconds and each
record's `start` is an absolute time; `rss_bytes` is always a multiple of 4096;
`state` is the single-letter code; the three `flags` booleans and both
`tid`/`nice` fields are always present in the JSON (null when not applicable).

When a file must be rejected, print exactly one of these objects and no other
keys, and still exit 0: `{"error": "bad_magic"}`,
`{"error": "unsupported_version", "version": N}`,
`{"error": "header_crc_mismatch"}`, or `{"error": "trailer_crc_mismatch"}`. If
more than one condition applies, report them in that precedence order: bad
magic, then unsupported version, then header CRC mismatch, then trailer CRC
mismatch. A set reserved flag bit or a non-zero reserved header byte counts as
a header CRC mismatch.

The runtime is clean Python 3.12 with only the standard library. `/app/decode.py`
and `/app/encode.py` are the only delivered artifacts, so they cannot import
helper modules you leave elsewhere. The delivered programs must not read
`/app/data/` at runtime, must not pip-install packages, and must not use network
access or look up any online solution or hint specific to this task.

Assume roughly 5 seconds of wall-clock cost per capture you inspect by hand. You
have 7200 seconds to complete this task.
