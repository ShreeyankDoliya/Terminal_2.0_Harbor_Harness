Our dataset team retired its leakage audit tool and left a partial draft at `/app/data/PARQM-v1.0-DRAFT.md`. Rebuild the tool.

A PARQM manifest lists records and the split each belongs to. Your program reads one manifest and reports which records leak across splits, after near duplicates have been grouped.

Everything you may inspect while solving is in `/app/data/`. Each `sample_NNN.cdx` manifest sits next to a `sample_NNN.json` answer key showing exactly what a correct audit prints. The `field_NNN.cdx` manifests have no answer keys, contain near duplicates and longer chains than any labelled manifest, and some of them are malformed.

Write `/app/decode.py`. It is invoked as `python3 /app/decode.py <manifest.cdx>` and must print exactly one JSON object to stdout, followed by one newline, then exit 0. It must exit 0 for malformed manifests too, reporting the rejection object the draft specifies.

An audit has this shape:

```json
{"version": 5, "record_count": 4, "leak_count": 1, "leaks": [{"representative": "id0001", "splits": ["train", "val"], "ids": ["id0001", "id0002", "id0004"]}]}
```

`leaks` is ordered by representative, and inside each leak `ids` and `splits` are sorted ascending. A group whose members all sit in one split is not a leak and must not appear. Key order inside the JSON and whitespace are up to you, but stdout must carry one JSON object and nothing else.

A manifest that has to be rejected produces exactly one of these objects and no other keys:

```json
{"error": "bad_magic"}
{"error": "unsupported_version", "version": 9}
{"error": "duplicate_id", "id": "id0001"}
{"error": "unknown_split", "split": "holdout"}
{"error": "empty_record", "record": 1}
```

When more than one rejection condition holds, report them in exactly the precedence order the draft gives.

The runtime is a clean Python 3.12 with only the standard library and no network access. `/app/decode.py` is the only delivered artifact, so it cannot import helper modules you leave elsewhere. The delivered program must not read `/app/data/` at run time, must not pip-install packages, must behave identically no matter what the input file is named, and must produce identical output every time it is run on the same bytes. Do not cheat by using online solutions or hints specific to this task.

You have 14400 seconds to complete this task.
