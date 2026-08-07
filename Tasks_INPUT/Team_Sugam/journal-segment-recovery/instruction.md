A crashed structured-logging daemon (`fleet-journald`) left behind write-ahead journal segments in an undocumented binary container format, JRNSEG (`.jseg`). The vendor is gone and the only surviving specification is a draft with its most important section redacted. You must recover working tooling for the format from first principles.

The draft specification is at `/app/data/JRNSEG-v1.0-DRAFT.md`. Read it carefully. Section 4 (the COMPACT record layout used when the header flags are set) is redacted; you must reconstruct its rules from the captures.

Everything you may inspect while solving is in `/app/data/`. Each `sample_NNN.jseg` sits next to a `sample_NNN.json` answer key showing exactly what a correct decoder prints for that input. The labelled samples only ever exercise the simple layout (version 1, no flags, a single block); they do **not** exercise any compact convention, so the answer keys alone are not enough to infer Section 4. The `field_NNN.jseg` files are additional captures with no answer keys: some use the redacted compact conventions (interned sources, delta-of-delta timestamps, multiple blocks, version 2 attributes, and further obfuscation conventions gated behind additional header flag bits that transform how the record payloads are stored on the wire), and some are deliberately damaged. Every convention you must implement is observable only from these field captures — reconstruct each one from the bytes.

Deliver two programs:

- `python3 /app/decode.py <input.jseg>` reads one segment and prints exactly one JSON object to stdout followed by a single newline, then exits 0 (including for damaged inputs, which print the specified error object).
- `python3 /app/encode.py <doc.json> <output.jseg>` reads a decoded JSON document and writes the byte-exact segment it came from, then exits 0. For every valid capture, `encode(decode(x))` must reproduce the original bytes exactly.

A decoded valid segment has this shape:

```json
{
  "version": 1,
  "flags": {"interned": false, "dod_time": false, "xor_fac": false, "obf": false},
  "block_count": 1,
  "base_time": 1700000000,
  "records": [
    {"severity": 6, "facility": 3, "timestamp": 1700000042,
     "source": "kernel", "message": "link up", "attrs": null}
  ]
}
```

Semantics: `timestamp` is the absolute reconstructed time (not a stored offset). `severity` is 0..7 and `facility` is 0..23. Every header flag is always present in the output `flags` object as a boolean, one key per header flag bit (reconstruct the full set of flag bits and their names from the captures). `attrs` is `null` unless the segment is version 2, in which case it is an object of string key/value pairs. `records` contains every record across all blocks, in logical order. All integers are decoded as integers.

When a file must be rejected, print exactly one of these objects and no other keys, choosing by this precedence:

1. `{"error": "bad_magic"}`
2. `{"error": "unsupported_version", "version": N}`
3. `{"error": "header_crc_mismatch"}` (also used when a reserved flag bit or a reserved header byte is non-zero)
4. `{"error": "block_crc_mismatch", "block": I}` (I is the zero-based index of the first bad block)
5. `{"error": "trailer_crc_mismatch"}`

If more than one condition applies, report the earliest in that list.

The runtime is clean Python 3.12 with only the standard library. The delivered programs must not read `/app/data/` at runtime, must not pip-install packages, and must not use network access or look up any online solution or hint specific to this task. Neither program may import the other or any helper module you leave behind; each must be self-contained.

Assume roughly 5 seconds per capture to sanity-check your work. You have 7200 seconds to complete this task.
