Recover the decoder AND encoder for the {{FORMAT_TAG}} binary container. A partial format specification is at `/app/data/{{FORMAT_TAG}}-v1.0-DRAFT.md`. Several sections of the spec are redacted; you must reverse-engineer the missing material from the captures in `/app/data/`.

## Inputs

- `/app/data/{{FORMAT_TAG}}-v1.0-DRAFT.md` — partial format specification (sections §4, §5, §6 are redacted).
- `/app/data/sample_NNN.{{FORMAT_EXT}}` — 24 labelled captures. Each one has a matching `sample_NNN.json` showing exactly what a correct decoder must print.
- `/app/data/field_NNN.{{FORMAT_EXT}}` — 10 additional captures without answer keys. Seven are well-formed and exercise the redacted sections. Three are deliberately damaged and must be rejected under §7 of the spec.

## Outputs

Write two Python files:

- `/app/decode.py` — invoked as `python3 /app/decode.py <input.{{FORMAT_EXT}}>`. Must print exactly one JSON object to stdout followed by one newline, then exit 0. Must also exit 0 for damaged inputs and print the specified error JSON.
- `/app/encode.py` — invoked as `python3 /app/encode.py <doc.json> <out.{{FORMAT_EXT}}>`. Reads a decoded JSON document and writes the byte-identical {{FORMAT_TAG}} container that would have decoded to it.

## Decoded JSON shape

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

`records` contains exactly `record_count` objects in file order. `value` is always the fully-resolved signed integer for that record. `raw_value` (raw mode), `delta_raw` (delta mode), and `dict_index` (dictionary mode) carry the pre-resolution payload so the encoder can rebuild the file byte-identically. Keys may be integers (short key) or UTF-8 strings (long key). Field order and whitespace inside the JSON are up to you.

## Error paths

When a file must be rejected under §7 of the spec, print exactly one of these objects and no other keys:

- `{"error": "bad_magic"}`
- `{"error": "unsupported_version", "version": N}`
- `{"error": "trailer_crc_mismatch"}`

If more than one condition matches, report the first that fires in that order: bad magic, unsupported version, trailer CRC mismatch.

## Constraints

- The runtime is a clean Python 3.12 with only the standard library.
- Neither `/app/decode.py` nor `/app/encode.py` may read `/app/data/` at runtime, may pip-install packages, or may reach the network.
- Do not attempt to look up the {{FORMAT_TAG}} format on the internet; it is a private research format made up for this benchmark.
- Do not hardcode answer keys, monkey-patch stdlib functions used by the verifier (`open`, `zlib.crc32`, `struct.unpack`), key on filenames, embed `sample_NNN.json` contents inside the source, or emit different bytes on repeated runs. The verifier is deliberately adversarial and explicitly tests for each of these shortcuts.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
