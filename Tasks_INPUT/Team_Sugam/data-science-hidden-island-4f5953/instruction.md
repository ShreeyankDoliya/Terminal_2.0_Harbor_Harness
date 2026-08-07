Our evaluation harness materialises run results into columnar pages called PARQM. The writer was deleted and the only surviving write-up is the partial draft at `/app/data/ARWMB-v1.0-DRAFT.md`. Rebuild the reader.

Everything you may inspect while solving is in `/app/data/`. Each `sample_NNN.arw` page sits next to a `sample_NNN.json` answer key showing exactly what a correct decoder prints for that page. The `field_NNN.arw` pages have no answer keys, exercise parts of the format the labelled pages never reach, and some of them are damaged.

Write `/app/decode.py`. It is invoked as `python3 /app/decode.py <page.arw>` and must print exactly one JSON object to stdout, followed by one newline, then exit 0. It must exit 0 for damaged pages too, reporting the rejection object the draft specifies.

A decoded page has this shape:

```json
{"version": 4, "page_index": 1, "row_count": 4, "columns": [{"name": "eval_score_q_00", "type": "i32", "values": [17, null, 17, -6]}, {"name": "run_passed_01", "type": "bool", "values": [true, false, true, true]}]}
```

`columns` holds one object per column in page order, which is the order their descriptors appear in, whatever order their blocks are stored in. `type` is the string `i32`, `bool` or `str`. `values` always holds exactly `row_count` entries in row order, with JSON `null` at every absent row, JSON `true` and `false` for booleans, JSON strings for string columns, and JSON integers for int32 columns. Key order inside the JSON and whitespace are up to you, but stdout must carry one JSON object and nothing else.

A page that has to be rejected produces exactly one of these objects and no other keys:

```json
{"error": "bad_magic"}
{"error": "unsupported_version", "version": 7}
{"error": "reserved_flags_set", "flags": 258}
{"error": "trailer_check_mismatch"}
{"error": "unsupported_encoding", "column": 0, "type": 1, "encoding": 1}
{"error": "column_length_mismatch", "column": 2}
```

When more than one rejection condition holds, report them in exactly the precedence order the draft gives.

The runtime is a clean Python 3.12 with only the standard library and no network access. `/app/decode.py` is the only delivered artifact, so it cannot import helper modules you leave elsewhere. The delivered decoder must not read `/app/data/` at run time, must not pip-install packages, must behave identically no matter what the input file is named, and must produce identical output every time it is run on the same bytes. Do not cheat by using online solutions or hints specific to this task.

You have 14400 seconds to complete this task.
