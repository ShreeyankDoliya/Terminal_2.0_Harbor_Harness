Our retrieval tier loads embeddings from a product-quantized store called VECTF. The writer was deleted and the only surviving write-up is the partial draft at `/app/data/VECTF-v1.0-DRAFT.md`. Rebuild the reader.

A VECTF record does not contain a vector. It contains one codebook index per subquantizer, and the vector has to be assembled from the codebook segments those indices select, then corrected by any residuals the record carries.

Everything you may inspect while solving is in `/app/data/`. Each `sample_NNN.inf` store sits next to a `sample_NNN.json` answer key showing exactly what a correct decoder prints for that store. The `field_NNN.inf` stores have no answer keys, use layouts the labelled stores never contain, and some of them are damaged.

Write `/app/decode.py`. It is invoked as `python3 /app/decode.py <store.inf>` and must print exactly one JSON object to stdout, followed by one newline, then exit 0. It must exit 0 for damaged stores too, reporting the rejection object the draft specifies.

A decoded store has this shape:

```json
{"version": 3, "subquantizers": 2, "sub_dim": 2, "centroids": 4, "record_count": 1, "records": [{"id": 100731, "vector": [512, -18, 3300, 7]}]}
```

`records` holds one object per record in file order, each with its identifier and its assembled vector of exactly `subquantizers * sub_dim` integers, in dimension order, with every residual correction already applied. Key order inside the JSON and whitespace are up to you, but stdout must carry one JSON object and nothing else.

A store that has to be rejected produces exactly one of these objects and no other keys:

```json
{"error": "bad_magic"}
{"error": "unsupported_version", "version": 7}
{"error": "reserved_flags_set", "flags": 288}
{"error": "trailer_check_mismatch"}
{"error": "code_out_of_range", "record": 0, "code": 6}
{"error": "residual_out_of_range", "record": 0, "position": 200}
```

When more than one rejection condition holds, report them in exactly the precedence order the draft gives.

The runtime is a clean Python 3.12 with only the standard library and no network access. `/app/decode.py` is the only delivered artifact, so it cannot import helper modules you leave elsewhere. The delivered decoder must not read `/app/data/` at run time, must not pip-install packages, must behave identically no matter what the input file is named, and must produce identical output every time it is run on the same bytes. Do not cheat by using online solutions or hints specific to this task.

You have 14400 seconds to complete this task.
