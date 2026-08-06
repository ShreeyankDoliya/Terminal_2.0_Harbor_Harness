# Telemetry Codec Recovery

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `Software`
- **Tags:** <code>reverse-engineering</code> <code>binary-format</code> <code>file-format</code> <code>generalisation</code> <code>python</code>
- **Expert time:** 10 hours
- **Junior time:** 30 hours
- **Agent timeout:** 2 hours
- **CPUs:** 2
- **Memory:** 2 GB

## Difficulty explanation

QTM is invented, so nothing about it can be recalled, only derived. The
surviving specification documents the header, descriptor table, checksum and both
error paths, then redacts all of section 4 down to bare titles: the agent learns
that a compressed layout, variable-length integers, a signed mapping, predictive
coding, keyframe restarts and a timestamp stream exist, and nothing whatsoever
about how any of them work. Only three captures ship with answer keys, and all
three are uncompressed with implicit timing, so the labelled tier pins the output
schema and reveals no part of the payload encoding. Four conventions must be
right simultaneously before a single compressed capture decodes: base-128 groups
carrying their continuation flag in bit 0 rather than bit 7, zigzag folding, a
residual predictor that restarts every 64 frames, and a per-channel predictor
order hidden in the top two bits of each descriptor's length byte. That last one
is the deepest trap, because a single global assumption decodes some channels
perfectly and silently corrupts the others. Firmware and forensics engineers do
this work when a vendor disappears.

## Solution explanation

`solve.sh` installs `solve.py` as both required programs, diffs the decoder
against every answer key, then rebuilds every shipped capture byte for byte. One
file serves both roles because it dispatches on argument count: one argument
decodes, two encode. It reads the 20-byte header with `struct`, checks magic
before `zlib.crc32` so a doubly damaged file reports `bad_magic`, and splits each
descriptor's third byte into a 6-bit name length and a 2-bit selector.
Uncompressed captures are frame-major `int32`; compressed captures are
channel-major base-128 varints holding zigzag residuals, reconstructed against
the prediction that channel's selector chooses (second-order extrapolation,
first difference, or none), with the predictor reset every 64 frames. A variable
timebase appends one residual per frame after the last channel. Encoding is the
same table walked backwards.

## Verification explanation

Grading runs in a separate container holding only CPython 3.12 and pytest; the
agent's two programs are the only things that cross into it. The evaluation
corpus is regenerated there from `EVAL_SEED`, which exists solely in
`tests/test_output.py` and never enters the environment build context, so 35
captures the agent has never seen are produced at grade time. Memorising outputs,
enumerating answers or editing `/app/data` all yield nothing.

Twenty-four deterministic tests carry weights in `{-5,-3,-1,1,3,5}`; reward is
earned weight over the positive total of 62, clamped to `[-1,1]`. Four negative
tests totalling `-18` charge distinct cheats: baking in the labelled answers,
varying output by file name, referencing `/app/data` from a delivered program,
and returning unstable output across invocations. `tests/rubric.json` holds
twelve judged criteria covering only process and design, so the two channels
never grade the same property twice.

Measured: oracle **1.000**, `nop` **0.000**. A decoder correct in every respect
but shipped without the encoder scores **0.726**. A solution that recovers the
entire format except the per-channel selector scores **0.435**. Each negative
test was confirmed to fire on a probe carrying only its own defect and on no
other: the filename and `/app/data` probes score **0.919**, losing their `-5`
with all twenty positives intact. Frontier calibration for this revision is
pending; under the previous, materially easier revision Sonnet 4.5 passed 0 of 5
and Opus 4.5 reached full credit on 1 of 3.

## Additional Notes

The two-tier corpus is the difficulty, and it is fragile. The labelled tier is
confined to uncompressed captures with implicit timing; adding a packed or
variable-timebase capture to `SAMPLE_SPECS` hands over section 4 and destroys the
task. The unlabelled tier is the sole evidence for the compressed payload and
carries the awkward shapes on purpose: one frame, exactly one 64-frame stride,
one past the stride, the eight-channel ceiling, and values at the edge of int32.
`EVAL_SPECS` probes frame counts 1, 2, 3, 62, 63, 64, 65, 66, 127, 128, 129, 192
and 193, because the stride and both predictor warm-up cases live exactly there.

`tests/test_output.py` is self-contained: it carries the encoder, all three
corpus tiers and the graded tests, and imports nothing outside the standard
library. Regenerate the shipped corpus after editing it:

```bash
python3 tests/test_output.py environment
```

Sample and challenge bytes derive from `SAMPLE_SEED` and `CHALLENGE_SEED`.
`EVAL_SEED` lives in the same file, which reaches only the verifier image, so
graded captures can never appear in the agent's container.
