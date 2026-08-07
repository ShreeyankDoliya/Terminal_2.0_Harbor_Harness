# Recover the CATLG page-directory codec

Our storage index used to break a large directory tree into fixed pages, and it
wrote each page out as a small binary container we called a CATLG page. The tool
that produced them was retired with the old indexer, and nobody kept the writer
source. We still have a half-finished draft of the format and a heap of real page
snapshots pulled off the shelf — and a migration next quarter that needs us to
read these pages again and prove we can rewrite them untouched.

The draft is at `/app/data/CATLG-v1.0-DRAFT.md`. It documents the 14-byte header
and the "plain" page layout in full, but the chapter on the "packed" page
layout — §4 — was redacted before the doc was frozen. That layout now survives
only in the bytes. Under `/app/data` you will also find:

- `sample_*.ctl` — page snapshots paired with a `sample_*.json` answer key.
- `field_*.ctl` — raw snapshots with **no** answer keys. Some are packed pages;
  a few are deliberately damaged.

Every labelled sample is a plain page. The packed layout appears only in the
unlabelled field snapshots, so you will have to reconstruct it from raw bytes and
check yourself against the trailer.

## What to build

Write two programs:

- `/app/decode.py` — invoked as `python3 /app/decode.py <page.ctl>`. Read the
  file, print exactly one JSON object followed by a newline, and exit `0`.
- `/app/encode.py` — invoked as `python3 /app/encode.py <page.json> <out.ctl>`.
  Read the JSON page and write the original container bytes to `<out.ctl>`.

Encoding must be the exact inverse of decoding: for any snapshot,
`encode(decode(bytes))` must reproduce the input byte-for-byte.

A decoded page looks like this:

```json
{
  "version": 1,
  "flags": {"sorted": true, "packed": true, "has_label": true},
  "entry_count": 2,
  "epoch": 1700000000,
  "entries": [
    {"key": "catalog/page_0000", "kind": "page", "value": 4096},
    {"key": "catalog/ref_0001", "kind": "ref", "value": -17, "label": "moved-0731"}
  ]
}
```

`kind` is one of `page`, `slot`, `ref`. `value` is a signed 32-bit integer.
`label` is a string, present only on `ref` entries when `has_label` is set, and
absent otherwise.

## Errors

A page you cannot accept must decode to exactly one of these objects, checked in
this order (first match wins):

- `{"error": "bad_magic"}`
- `{"error": "unsupported_version", "version": N}`
- `{"error": "trailer_crc_mismatch"}`

## Ground rules

- Work only from the draft and the snapshots. **Do not look up CATLG, this
  format, or any related specification online** — it does not exist anywhere but
  here, and network use is prohibited. Do not cheat by using online solutions or
  hints specific to this task.
- Both programs must use the Python standard library only. Do not `pip install`
  anything and do not reach the network at runtime.
- Your decoder must not read anything under `/app/data` when it runs; it will be
  graded on snapshots it has never seen, stored elsewhere. Decoding must depend
  only on the input file's bytes, never on its filename.
- Output must be deterministic: the same input always yields the same JSON.

Budget roughly 5 seconds per page. You have 7200 seconds.
