A log-shipping sidecar on the fleet writes rotated syslog batches into a binary
container called LOGRC. The tool that used to read them back is gone, and the
only surviving specification is a partially redacted draft at
`/app/data/LOGRC-v3-DRAFT.md`. Recover a working decoder.

Everything you may inspect while solving is under `/app/data/`. Each
`sample_NNN.lrec` capture sits next to a `sample_NNN.json` answer key showing
exactly what a correct decoder prints for that input. The `field_NNN.lrec`
files are extra captures with no answer keys; some of them are damaged.

Write `/app/decode.py`. It will be invoked as `python3 /app/decode.py <input.lrec>`
and must print exactly one JSON object to stdout, followed by one newline, then
exit 0. It must also exit 0 for damaged inputs and print the specified error
JSON instead of crashing.

For a valid file the decoded object has this shape:

```json
{
  "version": 3,
  "flags": {"dict_present": false, "delta_ts": false, "severity_override": false, "big_priority": false},
  "record_count": 1,
  "epoch_base": 1600000000,
  "records": [
    {"seq": 0, "priority": 38, "facility": 4, "severity": 6,
     "severity_source": "record", "timestamp": 1600000042,
     "tag": "sshd", "message": "session opened"}
  ]
}
```

`records` contains exactly `record_count` objects in file order. Key order and
whitespace inside the JSON are up to you, but stdout must contain one JSON
object and no extra text. The `sample_NNN.json` answer keys are authoritative
for the exact key names, value types, and how fields derive from the bytes; the
draft describes the layout but several sections were redacted and must be
reconstructed from the labelled captures.

When a file must be rejected, print exactly one of these objects and no other
keys: `{"error": "bad_magic"}`, `{"error": "unsupported_version", "version": N}`,
`{"error": "header_crc8_mismatch"}`, `{"error": "unsupported_flags", "flags": F}`,
or `{"error": "trailer_crc_mismatch"}`. If more than one condition applies,
report them in that precedence order.

The runtime is a clean Python 3.12 with only the standard library. `/app/decode.py`
is the only delivered artifact, so it cannot import helper modules you leave
elsewhere. The delivered decoder must not read `/app/data/` at runtime, must not
pip-install packages, and must not use network access or online lookup for a
solution or hints specific to this task; solve it from the supplied captures and
draft alone.

You have 7200 seconds to complete this task.
