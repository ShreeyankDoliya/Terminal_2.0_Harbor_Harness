Our numerics team is porting a reducer and the reference implementation is gone. What survives is a partial draft at `/app/data/ARWMB-v1.0-DRAFT.md` and a set of descriptors. Rebuild the reducer.

A descriptor is a text file naming a list of float32 values and a reduction over them. Your job is to perform that reduction exactly, bit for bit, not approximately.

Everything you may inspect while solving is in `/app/data/`. Each `sample_NNN.cdx` descriptor sits next to a `sample_NNN.json` answer key showing exactly what a correct implementation prints. The `field_NNN.cdx` descriptors have no answer keys, use value ranges and modes the labelled ones never use, and some of them are malformed.

Write `/app/decode.py`. It is invoked as `python3 /app/decode.py <descriptor.cdx>` and must print exactly one JSON object to stdout, followed by one newline, then exit 0. It must exit 0 for malformed descriptors too, reporting the rejection object the draft specifies.

A completed reduction has this shape:

```json
{"fanout": 3, "mode": "plain", "count": 9, "level_sizes": [9, 3, 1], "level1": ["0x41100000", "0xc1200000", "0x40800000"], "result": "0x40a00000"}
```

`level_sizes` is the length of every level of the reduction tree, starting with the input and ending with 1. `level1` is the values of the first reduced level, in order, each as a lowercase `0x` string of exactly eight hex digits. `result` is the final value in the same form. Key order inside the JSON and whitespace are up to you, but stdout must carry one JSON object and nothing else.

A descriptor that has to be rejected produces exactly one of these objects and no other keys:

```json
{"error": "bad_magic"}
{"error": "unsupported_version", "version": 9}
{"error": "unsupported_fanout", "fanout": 7}
{"error": "count_mismatch", "declared": 999, "found": 50}
{"error": "bad_value", "line": 2}
```

When more than one rejection condition holds, report them in exactly the precedence order the draft gives.

The runtime is a clean Python 3.12 with only the standard library and no network access. Python floats are binary64, so nothing about float32 behaviour comes for free. `/app/decode.py` is the only delivered artifact, so it cannot import helper modules you leave elsewhere. The delivered program must not read `/app/data/` at run time, must not pip-install packages, must behave identically no matter what the input file is named, and must produce identical output every time it is run on the same bytes. Do not cheat by using online solutions or hints specific to this task.

You have 14400 seconds to complete this task.
