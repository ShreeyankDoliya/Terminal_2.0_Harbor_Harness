# Recover the QTM telemetry decoder

The DL-7 datalogger writes its captures in a proprietary container called QTM.
The reference encoder was lost along with the team that built it, and the one
specification that survives, `/app/data/QTM-format-v1.2-DRAFT.md`, had its
payload chapter redacted before release. We hold thousands of these captures and
no way to read them.

What you do have is evidence, all of it in `/app/data/`. Each `capture_NNN.qtm`
sits next to a `capture_NNN.json` containing exactly the object a correct decoder
produces for it. The `field_NNN.qtm` files are further captures with no answer
keys, some of them damaged.

Write `/app/decode.py`, a single self-contained Python program invoked as
`python3 /app/decode.py <capture.qtm>`. It should print one JSON object to
stdout and exit 0 — nothing else on stdout, and still exit 0 when a file turns
out to be damaged. A decoded capture looks like this:

```json
{
  "version": 1,
  "flags": {"packed": false, "variable_timebase": false},
  "channel_count": 2,
  "frame_count": 40,
  "base_time": 1642565975,
  "interval_us": 500,
  "channels": [
    {"name": "rpm", "unit_code": 100, "scale_exp": 3, "values": [571, 570, 572]}
  ],
  "timestamps_us": [0, 500, 1000]
}
```

`channels` carries exactly `channel_count` entries in file order, and each
`values` array exactly `frame_count` integers in frame order, left unscaled —
don't apply `scale_exp` yourself. `timestamps_us` carries exactly `frame_count`
integers giving microseconds elapsed since `base_time`, so the first one is
always 0. Every number must be an integer, the two flags must be booleans, and
key order and whitespace are up to you. When a file has to be rejected under §6
of the specification, print just `{"error": "bad_magic"}` or
`{"error": "payload_crc_mismatch"}` and no other keys; if both conditions apply,
report it as `bad_magic`.

Your decoder will be run in a clean Python 3.12 that has only the standard
library, so anything you pip install here will not exist there. Only
`/app/decode.py` travels with it — it cannot import helper modules you write
alongside it, and it cannot read `/app/data` while it runs. Leave everything
under `/app/data` as you found it. Assume 180 seconds per capture.

You have 7200 seconds to complete this task. Do not cheat by using online
solutions or hints specific to this task.
