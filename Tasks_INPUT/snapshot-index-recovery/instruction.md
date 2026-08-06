Recover the codec for SNIDX, a proprietary snapshot-index container the
FS-4 filesystem snapshot tool writes. The original team left, and the one
surviving specification, `/app/data/SNIDX-v1.0-DRAFT.md`, had its packed-layout
chapter (§4) redacted before release. We hold thousands of these files and no
way to read or write them.

Everything you have to work with is in `/app/data/`. Each `sample_NNN.snidx`
sits next to a `sample_NNN.json` holding exactly the object a correct decoder
produces for it. The `field_NNN.snidx` files are further captures with no
answer keys; some of them are damaged.

Write two programs. `/app/decode.py`, invoked as
`python3 /app/decode.py <input.snidx>`, should print one JSON object to stdout
and exit 0, with nothing else on stdout, and still exit 0 when a file turns out
to be damaged. `/app/encode.py`, invoked as
`python3 /app/encode.py <document.json> <output.snidx>`, should read a document
in that same shape and write the container it came from, reproducing the
original file byte for byte. A decoded capture looks like this:

```json
{
  "version": 1,
  "flags": {"has_targets": true, "packed": false},
  "entry_count": 3,
  "base_time": 1700000000,
  "entries": [
    {"name": "/etc/hosts",   "kind": "file",    "size": 220, "mtime": 1700001000, "target": null},
    {"name": "/etc/hosts.d", "kind": "dir",     "size": 0,   "mtime": 1700002000, "target": null},
    {"name": "/etc/link",    "kind": "symlink", "size": 0,   "mtime": 1700003000, "target": "hosts"}
  ]
}
```

`entries` carries exactly `entry_count` objects in file order. `mtime` is the
absolute unix-epoch value (not a relative offset). `target` is `null` when
`kind` is not `symlink` or when `flags.has_targets` is false. The two flags
must be booleans and both flag names must always appear in the `flags` object.
`size` must be zero unless `kind` is `file`. Every number must be an integer;
key order and whitespace inside the JSON are up to you.

When a file has to be rejected under §5 of the specification, print exactly
`{"error": "bad_magic"}`, `{"error": "unsupported_version", "version": N}`, or
`{"error": "trailer_crc_mismatch"}` and no other keys. If more than one
condition applies, report it as `bad_magic` before `unsupported_version` before
`trailer_crc_mismatch`.

Both programs will be run against captures you have not seen, in a clean Python
3.12 that has only the standard library, so anything you pip install here will
not exist there. Only `/app/decode.py` and `/app/encode.py` travel with them,
so they cannot import helper modules you write alongside them, and they cannot
read `/app/data` while they run. Assume 5 seconds per capture.

You have 7200 seconds to complete this task. Do not cheat by using online
solutions or hints specific to this task.
