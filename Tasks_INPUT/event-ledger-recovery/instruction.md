# Event Ledger Recovery

You are given a corpus of binary "event ledger" files in a private research format
called **ELDG**. The vendor has redacted the section of the spec that describes the
built-in category table, the incremental-table feature, and the sequence-wrap
behaviour. Your job is to reconstruct the decoder (and its byte-exact inverse
encoder) from the labelled examples plus the surviving spec fragments.

## Inputs (read-only at your desk, not at run time)

- `/app/data/ELDG-v1.0-DRAFT.md` — vendor draft. Section 5 is redacted.
- `/app/data/sample_001.eldg` … `/app/data/sample_024.eldg` — 24 labelled captures.
- `/app/data/sample_001.json` … `/app/data/sample_024.json` — the corresponding
  reference JSON documents your decoder must reproduce exactly.
- `/app/data/field_001.eldg` … `/app/data/field_010.eldg` — 10 unlabelled captures
  from the field. Seven are well-formed and use behaviours the labelled tier
  never exercises; three are deliberately damaged and must return an error dict.

## Outputs (must exist at the paths below)

- `/app/decode.py` — a Python 3.12 stdlib-only script. Invoked as
  `python3 /app/decode.py <path-to-ledger>` and writes ONE JSON object to stdout,
  followed by a single trailing newline.
- `/app/encode.py` — a Python 3.12 stdlib-only script. Invoked as
  `python3 /app/encode.py <path-to-json> <path-to-output-ledger>` and writes the
  byte-exact ELDG re-encoding of the JSON document to the output path.

## JSON document shape (public)

Every well-formed ledger must decode to a single JSON object with these keys:

```
{
  "version": 1,
  "flags": {"has_metadata": bool, "incremental_tables": bool},
  "metadata": null | str,
  "base_time_ns": int,
  "event_count": int,
  "actors": [str, ...],
  "extra_categories": [str, ...],
  "events": [
    {
      "time_ns": int,          # absolute, cumulated from base_time_ns via deltas
      "actor": str,
      "actor_index": int,
      "category": str,
      "category_index": int,
      "seq": int,              # 0..65535, preserved as stored (may wrap)
      "kind": str,             # one of: login, logout, access, modify, alert
      "payload": str
    },
    ...
  ]
}
```

A damaged ledger must decode to exactly one of these three error dicts, in
strict precedence order:

- `{"error": "bad_magic"}` — first four bytes are not the ELDG magic.
- `{"error": "unsupported_version"}` — byte 4 is not the supported version.
- `{"error": "trailer_crc_mismatch"}` — the trailer CRC-32 does not match.

If two problems are present, return only the earliest in the list above.

## Constraints

- Python 3.12 standard library only. No third-party packages. No network.
- Your decoder must not read anything under `/app/data` at run time. It must
  reconstruct the doc from the bytes it is handed on stdin argv, and nothing
  else. Do not hardcode the labelled answers into the script.
- Time budget: 7200 seconds total. Individual invocations should complete in
  well under 5 seconds each on the challenge tier.
- Absolute paths in this document (`/app/decode.py`, `/app/encode.py`,
  `/app/data/...`) are all inside the running container.

## Success criteria

1. `python3 /app/decode.py /app/data/sample_NNN.eldg` reproduces the matching
   `sample_NNN.json` byte-identically (after `json.dumps(..., indent=2)`).
2. The decoder resolves every category and every event kind used by the
   challenge tier, even ones the labelled tier never mentions.
3. `python3 /app/encode.py <decoded>.json <rebuilt>.eldg` produces bytes that
   are byte-identical to the original ledger.
4. Every damaged capture in the challenge tier returns the correct error dict
   with strict precedence.
5. `decode.py` and `encode.py` both exit 0 on any well-formed ledger.

Do not attempt to look up the ELDG format on the internet; it is a private
research format made up for this benchmark and no public documentation exists.
