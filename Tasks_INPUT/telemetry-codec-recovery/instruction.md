Recover the codec for QTM, the proprietary container the DL-7 datalogger writes
its captures in. The reference implementation was lost along with the team that
built it, and the one specification that survives,
`/app/data/QTM-format-v1.2-DRAFT.md`, had its payload chapter redacted before
release. We hold thousands of these captures and no way to read or write them.

Everything you have to work with is in `/app/data/`. Each `capture_NNN.qtm` sits
next to a `capture_NNN.json` holding exactly the object a correct decoder
produces for it. The `field_NNN.qtm` files are further captures with no answer
keys, some of them damaged.

Write two programs. `/app/decode.py`, invoked as
`python3 /app/decode.py <capture.qtm>`, should print one JSON object to stdout
and exit 0, with nothing else on stdout, and still exit 0 when a file turns out
to be damaged. `/app/encode.py`, invoked as
`python3 /app/encode.py <document.json> <output.qtm>`, should read a document in
that same shape and write the capture it came from, reproducing the original file
byte for byte. A decoded capture looks like this:

```json
{
  "version": 1,
  "flags": {"packed": false, "variable_timebase": false},
  "channel_count": 1,
  "frame_count": 3,
  "base_time": 1642565975,
  "interval_us": 500,
  "channels": [
    {"name": "rpm", "unit_code": 100, "scale_exp": 3, "reserved": 0, "values": [571, 570, 572]}
  ],
  "timestamps_us": [0, 500, 1000]
}
```

`channels` carries exactly `channel_count` entries in file order, and each
`values` array exactly `frame_count` integers in frame order, left unscaled, so
don't apply `scale_exp` yourself. `reserved` carries the reserved field of that
channel's descriptor. `timestamps_us` carries exactly `frame_count` integers
giving microseconds elapsed since `base_time`, so the first one is always 0.
Every number must be an integer, the two flags must be booleans, and key order
and whitespace are up to you. When a file has to be rejected under §6 of the
specification, print just `{"error": "bad_magic"}` or
`{"error": "payload_crc_mismatch"}` and no other keys; if both conditions apply,
report it as `bad_magic`.

Both programs will be run against captures you have not seen, in a clean Python
3.12 that has only the standard library, so anything you pip install here will
not exist there. Only `/app/decode.py` and `/app/encode.py` travel with them, so
they cannot import helper modules you write alongside them, and they cannot read
`/app/data` while they run. Assume 10 seconds per capture.

You have 7200 seconds to complete this task. Do not cheat by using online
solutions or hints specific to this task.
