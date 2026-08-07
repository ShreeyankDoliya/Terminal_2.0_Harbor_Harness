Recover the codec for CRONT, a proprietary mount-table snapshot container that
a decommissioned fleet-inventory agent wrote on every host. The team that built
it is gone, and the one surviving specification,
`/app/data/MOUNT-v1.0-DRAFT.md`, had several chapters redacted before it was
archived — the record-packing layout (§4), the signed-varint mapping (§5.2), and
the inode-masking, chained-mtime and mount-point-intern conventions (§5.3–§5.5)
survive only as vague hints. We hold large numbers of these captures and no way to
read or write them.

Everything you may work with is in `/app/data/`. Each `sample_NNN.lrec` sits
next to a `sample_NNN.json` holding exactly the object a correct decoder
produces for it. The `field_NNN.lrec` files are further captures with no answer
keys; some of them are deliberately damaged. The labelled samples do not cover
every layout the format uses, so treat the unlabelled captures and the redacted
specification as the real source of truth.

Write two programs. `/app/decode.py`, invoked as
`python3 /app/decode.py <input.lrec>`, must print exactly one JSON object to
stdout followed by a single newline and exit 0, with nothing else on stdout,
and must still exit 0 when a capture turns out to be damaged. `/app/encode.py`,
invoked as `python3 /app/encode.py <document.json> <output.lrec>`, must read a
document in that same shape and write the container it came from, reproducing
the original file byte for byte. A decoded capture looks like this:

```json
{
  "version": 2,
  "flags": {"has_options": true, "packed": false, "has_fsck": true,
            "rot_inode": false, "mtime_chain": false, "mp_table": false},
  "entry_count": 2,
  "base_time": 1700000000,
  "entries": [
    {"device": "/dev/sda1", "mount_point": "/", "fstype": "ext4",
     "size_bytes": 512000, "inode": 2, "mtime": 1700000450,
     "options": "rw,relatime", "dump": 0, "passno": 1},
    {"device": "/dev/sda2", "mount_point": "/home", "fstype": "xfs",
     "size_bytes": 1048576, "inode": 131, "mtime": 1699999820,
     "options": "rw,nosuid", "dump": 0, "passno": 2}
  ]
}
```

`entries` carries exactly `entry_count` objects in file order. All six flag
names must always appear in `flags` as booleans. `mtime` is the absolute
unix-epoch value, not a stored offset. `options` is `null` unless
`flags.has_options` is true; `dump` and `passno` are both `null` unless
`flags.has_fsck` is true. Every number must be an integer; key order and
whitespace inside the JSON are up to you.

When a capture has to be rejected under §8 of the specification, print exactly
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
solutions, and do not look up or search for hints specific to this task.
