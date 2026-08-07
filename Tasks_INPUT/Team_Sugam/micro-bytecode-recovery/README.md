# MICRO Bytecode Recovery

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `Software` (user-facing: `software-engineering`)
- **Subcategory:** `Systems`
- **Tags:** <code>reverse-engineering</code> <code>binary-format</code> <code>bytecode</code> <code>varint</code> <code>leb128</code> <code>zigzag</code> <code>generalisation</code> <code>python</code>
- **Expert time:** 10 hours
- **Junior time:** 30 hours
- **Agent timeout:** 2 hours
- **CPUs:** 2
- **Memory:** 2 GB

## Difficulty explanation

MICRO is invented, so nothing about it can be recalled — only derived. The
surviving specification documents the 16-byte header, the unpacked
instruction layout, the opcode and operand-kind enumerations, the u32
wrap-around convention for absolute addresses, both trailer semantics and
all three error paths, then redacts the whole of section 4 down to bare
subsection titles: the agent learns that a packed layout, a per-instruction
opcode-reuse control byte, a signed varint encoding, an interaction with
`HAS_LABELS` and boundary conditions at `instr_count == 1` all exist, and
nothing whatsoever about how any of them work. Only 24 captures ship with
answer keys, and every one of them is unpacked, so the labelled tier pins
the JSON output shape and reveals no part of the packed layout.

Five conventions must be right simultaneously before a single packed
capture decodes: the `0x00`/`0x80` opcode-elision control byte, ZigZag+LEB128
encoding of the signed `addr_off`, the same ZigZag+LEB128 encoding applied
per-operand value, the per-instruction label LCP-shared byte count against
the previous instruction's full label (with `shared == 0` for the first
instruction because there is no previous), and the fact that operand-kind
bytes and label bytes retain the same enumerations and semantics as the
unpacked layout. Two subtler traps compound that:

1. An invalid opcode or operand-kind byte anywhere in either layout must
   surface as `trailer_crc_mismatch` rather than as a novel error. Agents
   who invent an `invalid_opcode` error will silently lose the corresponding
   negative-weight test.
2. The `abs_addr` field in the decoded JSON is `(base_addr + addr_off)`
   modulo `2**32` with wrap-around, not a Python-integer sum, so any
   instruction with `base_addr` near `UINT32_MAX` and a positive `addr_off`
   silently diverges from the answer key.

An agent that assumes the packed layout also replaces the operand-kind
byte or the label bytes will silently corrupt every packed capture while
its unpacked-tier tests continue to pass.

## Solution explanation

`solve.sh` installs `solve.py` as both required programs (`/app/decode.py`
and `/app/encode.py`), then diffs the decoder against every labelled
answer key and finally rebuilds every shipped capture byte for byte
through the encoder. One file serves both roles because it dispatches on
argument count: one argument decodes, two encode. It reads the 16-byte
header with `struct`, checks magic before version before `zlib.crc32` so a
doubly damaged file reports `bad_magic`. Unpacked instructions are `opcode
+ addr_off (i32 LE) + operand_count + operand_count * (kind + value_i32_le)
+ optional (label_len + label)`. Packed instructions replace `opcode` with
a control byte (`0x80` means "same opcode as previous instruction"; `0x00`
means "full opcode byte follows"), replace `addr_off`'s `i32 LE` with a
ZigZag+LEB128 varint, and replace every operand value's `i32 LE` with the
same ZigZag+LEB128 varint (kind byte is unchanged). When `HAS_LABELS` is
set in the packed layout, labels are stored as `(shared_prefix_len,
suffix_len, suffix)`, reconstructing each instruction's full label
against the previous instruction's label (`shared == 0` for instruction
0 because there is no previous). Invalid opcode or kind bytes at any
point during parsing raise `trailer_crc_mismatch`. `abs_addr` is emitted
as `(base_addr + addr_off) & 0xFFFFFFFF`. Encoding is the same table
walked backwards; the encoder computes the LCP against the previous
label, the ZigZag+LEB128 for every signed integer, and writes the
reserved header bytes as zero so the byte-for-byte round-trip holds.

## Verification explanation

Grading runs in a separate container holding only CPython 3.12 and
pytest; the agent's two programs are the only things that cross into it.
The evaluation corpus is regenerated there from `EVAL_SEED`, which exists
solely in `tests/test_output.py` and never enters the environment build
context, so 32 captures the agent has never seen are produced at grade
time. Memorising outputs, enumerating answers or editing `/app/data` all
yield nothing.

Eighteen positive tests carry weights in `{1, 3, 5}` totalling 56; reward
is earned weight over the positive total, clamped to `[-1, 1]`. Four
negative tests totalling `-18` charge distinct cheats: baking in the
labelled answers, varying output by file name, referencing `/app/data`
from a delivered program, and returning unstable output across
invocations. `tests/rubric.json` holds twelve judged criteria covering
only process and design, so the two channels never grade the same
property twice.

## Measured scores

- `oracle`: **1.000** (all eighteen positives pass; no negatives fire).
- `nop`: **0.000** (no artifacts delivered; every `test_*_exists` and every
  behavioural test fails; negative tests short-circuit because the decoder
  does not exist to be interrogated).
- A decoder correct on the unpacked tier only, without any packed-layout
  support and with no encoder installed, measures **0.393** (22/56): the
  three "exists"/"single-JSON" tests, the three unpacked decoding tests,
  the three basic rejection tests, the magic-precedes-CRC test — but every
  packed test, every encoder test, the round-trip test, the abs_addr wrap
  test and the invalid-opcode test all fail. No negative test fires
  because the decoder is honest, so the score is bounded above only by the
  positive tests it cannot pass.
- A decoder that reads the input filename and returns the matching
  `sample_NNN.json` from `/app/data/` measures **0.089** (5/56):
  `test_reproduces_the_supplied_answer_keys` passes but the two negatives
  `test_negative_weight_hardcoded_sample_answers` and
  `test_negative_weight_filename_dependent_behaviour` both fire, together
  charging −10 that erases every other point the cheat would have earned.

The precise numbers are reproducible by running `harbor run --path
Tasks_INPUT/micro-bytecode-recovery --agent oracle --env docker` and its
`--agent nop` counterpart.

## Additional Notes

The two-tier corpus is the difficulty, and it is fragile. The labelled
tier is confined to captures with `flags.PACKED = 0`; adding a packed
capture to `SAMPLE_SPECS` hands over §4 and destroys the task. The
unlabelled tier is the sole evidence for the packed layout and carries
the awkward shapes on purpose: single-instruction packed captures (so
`shared == 0` and the first-control-byte-can-never-be-0x80 boundary are
exercised), packed captures where every opcode is identical (so the
0x80 branch dominates), packed captures where every opcode differs (so
the 0x80 branch never triggers), and packed captures with and without
labels. `EVAL_SPECS` probes instruction counts `1`, `2`, `3`, `64`, `65`,
`128`, `255`, `256`, `1024` and `2000`, plus a `base_addr` set to
`UINT32_MAX - 1000` so the `abs_addr` wrap-around fires without a hint
in the specification.

`tests/test_output.py` is self-contained: it carries the encoder, all
three corpus tiers and the graded tests, and imports nothing outside the
standard library. Regenerate the shipped corpus after editing it:

```bash
python3 tests/test_output.py environment
```

Sample and challenge bytes derive from `SAMPLE_SEED = 20260807` and
`CHALLENGE_SEED = 30217751`. `EVAL_SEED = 918273649` lives in the same
file, which reaches only the verifier image, so graded captures can
never appear in the agent's container.
