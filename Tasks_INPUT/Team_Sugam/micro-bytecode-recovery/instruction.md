Recover the codec for MICRO, a proprietary bytecode container used by the
MICRO-3 embedded controller. MicroSys Inc. shut down two years ago and the
last remaining specification, `/app/data/MICRO-v1.0-DRAFT.md`, had its packed
layout chapter (§4) redacted before release. Roughly two thousand of these
containers survive across our production images and none of them can be read
or rewritten today.

Everything you may inspect while solving is in `/app/data/`. Each
`sample_NNN.mbin` sits next to a `sample_NNN.json` holding exactly the object
a correct decoder produces for it. The `field_NNN.mbin` files are additional
captures without answer keys; a few of them are damaged.

Write two programs. `/app/decode.py`, invoked as
`python3 /app/decode.py <input.mbin>`, must print exactly one JSON object to
stdout followed by one newline and exit 0, including on damaged inputs.
`/app/encode.py`, invoked as
`python3 /app/encode.py <document.json> <output.mbin>`, must read a document
in the shape below and write the container it came from, reproducing the
original bytes exactly. A decoded valid capture looks like this:

```json
{
  "version": 1,
  "flags": {"has_labels": true, "packed": false},
  "instr_count": 3,
  "base_addr": 4096,
  "instructions": [
    {"opcode": "LOAD",   "addr_off": 0,   "abs_addr": 4096, "operands": [{"kind": "IMM", "value": 42}],       "label": "start"},
    {"opcode": "CALL",   "addr_off": 8,   "abs_addr": 4104, "operands": [{"kind": "LABEL_REF", "value": -4}], "label": "start_call"},
    {"opcode": "RET",    "addr_off": 12,  "abs_addr": 4108, "operands": [],                                    "label": "start_ret"}
  ]
}
```

`instructions` carries exactly `instr_count` objects in file order. `opcode`
is one of `NOP`, `LOAD`, `STORE`, `CALL`, `RET`, `JUMP`, `BRANCH`. `addr_off`
is signed 32-bit; `abs_addr` is the corresponding absolute address computed as
an unsigned 32-bit sum with wrap-around: `(base_addr + addr_off) mod 2**32`.
`operands` is a list of `{"kind": <string>, "value": <int>}` objects with
`kind` in `IMM`, `REG`, `MEM`, `LABEL_REF` and a signed 32-bit `value`. The
two flag names must always appear in the `flags` object as booleans. `label`
is the ASCII label string when `flags.has_labels` is true; otherwise every
instruction reports `label: null`. Every number must be an integer; key order
and whitespace inside the JSON are up to you.

When a file has to be rejected under §5 of the specification, print exactly
`{"error": "bad_magic"}`, `{"error": "unsupported_version", "version": N}`, or
`{"error": "trailer_crc_mismatch"}` and no other keys. Any structural failure
that is not one of the first two — including an out-of-range opcode byte or
an out-of-range operand-kind byte — must report as `trailer_crc_mismatch`.
When more than one condition applies, report `bad_magic` before
`unsupported_version` before `trailer_crc_mismatch`.

Both programs will be run against captures you have not seen, in a clean
Python 3.12 with only the standard library available, so anything you
pip-install here will not be present there. Only `/app/decode.py` and
`/app/encode.py` travel with them, so they cannot import helper modules you
write alongside them, and they cannot read `/app/data` while they run. Assume
5 seconds per capture.

You have 7200 seconds to complete this task. Do not cheat by using online
solutions or hints specific to this task.
