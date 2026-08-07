Our trainer checkpoints optimiser state into shards called WGHT1. The writer was deleted and the only surviving write-up is the partial draft at `/app/data/OPTST-v1.0-DRAFT.md`. Rebuild the reader.

Everything you may inspect while solving is in `/app/data/`. Each `sample_NNN.opt` shard sits next to a `sample_NNN.json` answer key showing exactly what a correct decoder prints for that shard. The `field_NNN.opt` shards have no answer keys, exercise parts of the format the labelled shards never reach, and some of them are damaged.

Write `/app/decode.py`. It is invoked as `python3 /app/decode.py <shard.opt>` and must print exactly one JSON object to stdout, followed by one newline, then exit 0. It must exit 0 for damaged shards too, reporting the rejection object the draft specifies.

A decoded shard has this shape:

```json
{"version": 3, "shard_index": 1, "shard_total": 2, "record_count": 1, "records": [{"name": "layer0.exp_avg.00", "kind": 1, "count": 5, "values": [0, -4211, 0, 0, 97]}]}
```

`records` holds exactly `record_count` objects in file order. `kind` is the record's storage kind as stored. `count` is the number of values the record expands to. `values` is that full expansion, always exactly `count` signed integers in order, whatever the storage kind was. Key order inside the JSON and whitespace are up to you, but stdout must carry one JSON object and nothing else.

A shard that has to be rejected produces exactly one of these objects and no other keys:

```json
{"error": "bad_magic"}
{"error": "unsupported_version", "version": 5}
{"error": "reserved_flags_set", "flags": 260}
{"error": "trailer_check_mismatch"}
{"error": "index_check_mismatch"}
{"error": "unsupported_record_kind", "record": 2, "kind": 6}
{"error": "index_offset_mismatch", "record": 1}
```

When more than one rejection condition holds, report them in exactly the precedence order the draft gives.

The runtime is a clean Python 3.12 with only the standard library and no network access. `/app/decode.py` is the only delivered artifact, so it cannot import helper modules you leave elsewhere. The delivered decoder must not read `/app/data/` at run time, must not pip-install packages, must behave identically no matter what the input file is named, and must produce identical output every time it is run on the same bytes. Do not cheat by using online solutions or hints specific to this task.

You have 14400 seconds to complete this task.
