Our tokeniser was lost in a port and the only surviving write-up is the partial draft at `/app/data/TENSF-v1.0-DRAFT.md`. Rebuild it.

A PREDX file is a self-contained tokenising job: it gives a vocabulary, a ranked merge table and a list of words. Your program reads one such file and reports how each word tokenises.

Everything you may inspect while solving is in `/app/data/`. Each `sample_NNN.prd` job sits next to a `sample_NNN.json` answer key showing exactly what a correct program prints. The `field_NNN.prd` jobs have no answer keys, use longer words and larger merge tables than any labelled job, and some of them are malformed.

Write `/app/decode.py`. It is invoked as `python3 /app/decode.py <job.prd>` and must print exactly one JSON object to stdout, followed by one newline, then exit 0. It must exit 0 for malformed jobs too, reporting the rejection object the draft specifies.

A completed job has this shape:

```json
{"version": 1, "vocab_size": 7, "merge_count": 3, "query_count": 1, "results": [{"word": "abcab", "pieces": ["ab", "c", "ab"], "ids": [5, 3, 5]}]}
```

`results` holds one entry per query in file order, each with the original word, the surviving pieces in order, and the identifier of each piece. Key order inside the JSON and whitespace are up to you, but stdout must carry one JSON object and nothing else.

A job that has to be rejected produces exactly one of these objects and no other keys:

```json
{"error": "bad_magic"}
{"error": "unsupported_version", "version": 9}
{"error": "duplicate_rank", "rank": 0}
{"error": "unknown_piece", "piece": "ic"}
{"error": "empty_query", "query": 1}
```

When more than one rejection condition holds, report them in exactly the precedence order the draft gives.

The runtime is a clean Python 3.12 with only the standard library and no network access. `/app/decode.py` is the only delivered artifact, so it cannot import helper modules you leave elsewhere. The delivered program must not read `/app/data/` at run time, must not pip-install packages, must behave identically no matter what the input file is named, and must produce identical output every time it is run on the same bytes. Do not cheat by using online solutions or hints specific to this task.

You have 14400 seconds to complete this task.
