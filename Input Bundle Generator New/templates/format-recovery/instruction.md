Implement the codec for {{FORMAT_TAG}}, a proprietary {{CONTAINER_NOUN}}
container the {{PRODUCER_SYSTEM}} writes. The complete written specification is
at `/app/data/{{FORMAT_TAG}}-container-format.md`. It documents everything you
need: the 16-byte header (§1-§2), the three record modes — raw (§3), delta (§4)
and dictionary (§5) — the running-value and dictionary state semantics (§6), the
rejection rules (§7), the CRC trailer (§8), and worked byte-level examples (§9).

The main specification is accompanied by five flat, non-answer reference files:
`/app/data/{{FORMAT_TAG}}-decoder-appendix.md`,
`/app/data/{{FORMAT_TAG}}-encoder-notes.md`,
`/app/data/{{FORMAT_TAG}}-error-codes.md`,
`/app/data/{{FORMAT_TAG}}-varint-crc-primer.md`, and
`/app/data/{{FORMAT_TAG}}-glossary.md`. They restate implementation details,
error handling, and terminology, but no sample or field captures and no decoded
answer files are shipped. Your decoder and encoder are graded against captures
the verifier holds back, so implement the format from the written references
rather than by generalizing from any example set.

Produce all six required artifacts below, in addition to any scratch files you
use during development:

1. `/app/decode.py` — decoder CLI.
2. `/app/encode.py` — encoder CLI.
3. `/app/out/decoded_examples.jsonl` — JSONL decoding of your own visible
   illustrative examples only; do not include hidden or reseeded corpus answers.
4. `/app/out/format_report.json` — deterministic summary of the derived grammar,
   header layout, mode mapping, and visible-example mode counts.
5. `/app/out/roundtrip_report.json` — deterministic self-check showing each
   visible illustrative example satisfies `encode(decode(bytes)) == bytes`.
6. `/app/out/error_analysis.json` — deterministic summary showing the three
   documented error paths (`bad_magic`, `unsupported_version`,
   `trailer_crc_mismatch`) and their precedence.

For the two core programs, `/app/decode.py`, invoked as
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
not exist there and the network will not be reachable. Only the six artifact
paths listed above are graded; `/app/decode.py` and `/app/encode.py` cannot
import helper modules you write alongside them, and they cannot read `/app/data`
while they run. {{FORMAT_TAG}}
is invented for this task, so there is nothing about it to find online. The
verifier is adversarial: it checks for source code that reads the training
corpus at runtime, for behaviour that keys on the input filename, for
reassignment of the stdlib functions it relies on (`open`, `zlib.crc32`,
`struct.unpack`), and for output that changes between two runs on the same
input. Assume 5 seconds per capture.

You have {{AGENT_TIMEOUT_SEC_INT}} seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
