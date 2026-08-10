Recover the codec for {{FORMAT_TAG}}, a proprietary {{CONTAINER_NOUN}}
container the {{PRODUCER_SYSTEM}} writes. The team that built it is gone,
and the one surviving specification, `/app/data/{{FORMAT_TAG}}-v1.0-DRAFT.md`,
had three of its packed-layout chapters (§4, §5 and §6) redacted before
release. We hold thousands of these files and no way to read or write them.

Everything you have to work with is in `/app/data/`. The 24
`sample_NNN.{{FORMAT_EXT}}` captures exercise the documented raw-mode rules. The
ten `field_NNN.{{FORMAT_EXT}}` files exercise the redacted chapters; seven are
clean and three are damaged. Worked delta and dictionary examples appear in §9
of the draft specification. No decoded answer files are shipped.

Write two programs. `/app/decode.py`, invoked as
`python3 /app/decode.py <input.{{FORMAT_EXT}}>`, should print one JSON object to
stdout and exit 0, with nothing else on stdout, and still exit 0 when a file
turns out to be damaged. `/app/encode.py`, invoked as
`python3 /app/encode.py <document.json> <output.{{FORMAT_EXT}}>`, should read a
document in that same shape and write the container it came from, reproducing
the original file byte for byte. A decoded capture looks like this:

```json
{
  "version": 1,
  "flags": {"reserved_bit_0": false},
  "record_count": 2,
  "base_value": 0,
  "records": [
    {"key": 1, "mode": "raw", "wide_value": true, "long_key": false, "raw_value": 42, "value": 42},
    {"key": 2, "mode": "raw", "wide_value": true, "long_key": false, "raw_value": -3, "value": -3}
  ]
}
```

`records` carries exactly `record_count` objects in file order. `value` is
always the fully-resolved signed integer for that record. `raw_value` in raw
mode, `delta_raw` in delta mode and `dict_index` in dictionary mode carry the
pre-resolution payload, so the encoder can rebuild the file byte for byte. Keys
are integers when short and UTF-8 strings when long. Every number must be an
integer; key order and whitespace inside the JSON are up to you.

When a file has to be rejected under §7 of the specification, print exactly
`{"error": "bad_magic"}`, `{"error": "unsupported_version", "version": N}`, or
`{"error": "trailer_crc_mismatch"}` and no other keys. If more than one
condition applies, report it as `bad_magic` before `unsupported_version` before
`trailer_crc_mismatch`.

Both programs will be run against captures you have not seen, in a clean Python
3.12 that has only the standard library, so anything you pip install here will
not exist there and the network will not be reachable. Only `/app/decode.py` and
`/app/encode.py` travel with them, so they cannot import helper modules you write
alongside them, and they cannot read `/app/data` while they run. {{FORMAT_TAG}}
is invented for this task, so there is nothing about it to find online. The
verifier is adversarial: it checks for source code that reads the training
corpus at runtime, for behaviour that keys on the input filename, for
reassignment of the stdlib functions it relies on (`open`, `zlib.crc32`,
`struct.unpack`), and for output that changes between two runs on the same
input. Assume 5 seconds per capture.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
