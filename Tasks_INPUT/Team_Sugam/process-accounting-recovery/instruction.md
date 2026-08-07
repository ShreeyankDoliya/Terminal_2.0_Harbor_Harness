A monitoring daemon persisted the live process table once per minute into a
proprietary binary container called **PACCT** (a serialized `/proc`-style
snapshot). The team that wrote the *packed* variant left, and the only surviving
documentation — `/app/data/PACCT-v1.0-DRAFT.md` — has its packed entry layout
(§4) redacted. Recover a full decoder **and** encoder for the format.

Everything you may inspect while solving is under `/app/data/`. Each
`sample_NNN.pacct` sits next to a `sample_NNN.json` answer key showing exactly
what a correct decoder prints for that capture. The `field_NNN.pacct` files are
extra captures without answer keys; some are deliberately damaged. The labelled
samples only ever use the **unpacked** layout — the packed layout appears only in
the unlabelled field captures, so you must reverse-engineer §4 from bytes.

## Deliverables

Write two stdlib-only Python 3.12 files:

- `/app/decode.py`, invoked as `python3 /app/decode.py <input.pacct>`. It prints
  exactly one JSON object to stdout followed by one newline, then exits 0 — for
  valid **and** damaged inputs.
- `/app/encode.py`, invoked as `python3 /app/encode.py <doc.json> <out.pacct>`.
  It reads a decoded document (the shape below) and writes the original bytes.
  `encode(decode(x))` must equal `x` byte-for-byte for every well-formed capture,
  including packed ones.

## Decoded document shape

```json
{
  "version": 5,
  "flags": {"has_cmdlines": true, "delta_pids": false, "scaled_rss": true},
  "page_kb": 4,
  "entry_count": 1,
  "base_pid": 1000,
  "boot_time": 1700000000,
  "entries": [
    {"pid": 1, "ppid": 0, "state": "sleeping", "rss_kb": 2048,
     "start_time": 1700000005, "name": "init0", "cmdline": "init0 -D"}
  ]
}
```

`entries` holds exactly `entry_count` objects in file order. `state` is one of
`running`, `sleeping`, `stopped`, `zombie`. `rss_kb` is the scaled value
(`raw_rss * page_kb` when `scaled_rss`, else `raw_rss`). `start_time` is absolute
(`boot_time` plus the stored signed offset). `cmdline` is `null` when no command
line is stored for that entry. Whitespace and key order inside the JSON are up to
you, but stdout must contain exactly one JSON object and nothing else.

## Errors

When a capture must be rejected, print exactly one of these objects and no other
keys, then exit 0:

- `{"error": "bad_magic"}`
- `{"error": "unsupported_version", "version": N}`
- `{"error": "trailer_crc_mismatch"}`

If more than one condition applies, report them in this precedence order: bad
magic, then unsupported version, then trailer CRC mismatch.

## The redacted §4

The unpacked layout in §3 is fully documented. The packed layout (used when the
`DELTA_PIDS` flag is set) produces the same decoded document but stores it with a
different on-disk encoding that no surviving document describes. The packed field
captures are the only evidence for it; every packed capture round-trips through a
correct decoder and encoder, so a layout is correct only if it reproduces those
captures byte-for-byte. Deduce §4 from that evidence; do not invent structure the
captures do not require.

## Runtime constraints

The runtime is clean Python 3.12 with only the standard library. `/app/decode.py`
and `/app/encode.py` are the only delivered artifacts, so they cannot import
helper modules you leave elsewhere. The delivered tools must not read `/app/data/`
at runtime, must not depend on the input file's name, must not pip-install
packages, must be deterministic, and must not use network access or online
lookup for solutions or hints specific to this task. Each capture decodes in well
under 5 seconds.

You have 7200 seconds to complete this task.
