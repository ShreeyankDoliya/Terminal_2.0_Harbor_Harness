Recover the decoder for {{FORMAT_TAG}}, a tiny binary container used as a proof-of-concept task format. The draft format specification is at `/app/data/{{FORMAT_TAG}}-v1.0-DRAFT.md`.

Everything you may inspect while solving is in `/app/data/`. Each `sample_NNN.{{FORMAT_EXT}}` sits next to a `sample_NNN.json` answer key showing exactly what a correct decoder prints for that input. The `field_NNN.{{FORMAT_EXT}}` files are additional captures without answer keys; some are damaged.

Write `/app/decode.py`. It will be invoked as `python3 /app/decode.py <input.{{FORMAT_EXT}}>` and must print exactly one JSON object to stdout, followed by one newline, then exit 0. It must also exit 0 for damaged inputs and report the specified error JSON.

Decoded valid files must have this shape:

```json
{"version": 1, "entry_count": 2, "entries": [{"key": "alpha", "value": 7}, {"key": "beta", "value": -3}]}
```

`entries` contains exactly `entry_count` objects in file order. Keys are ASCII strings. Values are signed integers. Key order and whitespace inside the JSON are up to you, but stdout must contain one JSON object and no extra text.

When a file has to be rejected under the specification, print exactly one of these objects and no other keys: `{"error": "bad_magic"}`, `{"error": "unsupported_version", "version": N}`, or `{"error": "trailer_crc_mismatch"}`. If more than one condition applies, report them in that precedence order: bad magic, unsupported version, trailer CRC mismatch.

The runtime is clean Python 3.12 with only the standard library. `/app/decode.py` is the only delivered artifact, so it cannot import helper modules you leave elsewhere. The delivered decoder must not read `/app/data/` at runtime, must not pip-install packages, and must not use network access or online lookup for solutions or hints specific to this task.

You have 7200 seconds to complete this task.
