# QTM Format Recovery

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `Software`
- **Tags:** <code>reverse-engineering</code> <code>binary-format</code> <code>bit-manipulation</code> <code>predictive-coding</code> <code>generalisation</code> <code>python</code>
- **Expert time:** 6 hours
- **Junior time:** 18 hours
- **Agent timeout:** 2 hours
- **CPUs:** 2
- **Memory:** 2 GB

## Difficulty explanation

QTM is invented, so nothing about it can be recalled — only derived. The
surviving specification documents the header, channel descriptors, checksum and
both error paths, then withholds all of section 4, which is the payload encoding
itself. Three traps hide there. The variable-length integers carry their
continuation flag in bit 0 rather than bit 7, so a ported protobuf LEB128 reader
decodes every value below 128 correctly and then diverges silently. Residuals are
zigzag-folded and predicted by second-order linear extrapolation rather than
first difference, so a delta decoder reproduces constant series perfectly and
fails on ramps. The predictor resets every 64 frames, and no labelled capture
reaches 64 frames — restarts are observable only in the unlabelled captures,
where nothing can be checked against. An agent can therefore fit all 24 answer
keys exactly and still fail every graded capture at frame 64. Six expert hours
reflects who does this in practice: firmware and instrumentation engineers
recovering data from equipment whose vendor no longer exists.

## Solution explanation

`solve.sh` copies `solve.py` to `/app/decode.py`, then decodes all 24 labelled
captures and diffs each against its answer key, failing loudly on any
disagreement. `solve.py` reads the 20-byte header with `struct`, verifies
`zlib.crc32` over the payload, and checks magic before checksum so a doubly
damaged file reports `bad_magic`. It parses one descriptor per channel, then
branches on the PACKED flag: clear means frame-major `int32` little-endian; set
means channel-major zigzag varint residuals, reconstructed as absolute at
keyframe offset 0, first difference at offset 1, and `2*v[i-1] - v[i-2]` beyond.
Timestamps are either `i * interval_us` or a trailing residual stream decoded the
same way.

## Verification explanation

Grading regenerates the evaluation corpus at verification time from `EVAL_SEED`,
which exists only in `tests/test_output.py` inside the verifier image. The
agent's container holds no graded input and no key for one, so memorising
outputs, enumerating answers, or editing `/app/data` all yield nothing. The
reference codec never enters the environment build context.

Fifteen deterministic tests carry weights in `{-5,-3,-1,1,3,5}`; reward is
passing weight over the positive total of 42, clamped to `[-1,1]`.
`tests/rubric.json` holds six judged criteria covering only what no assertion
settles, so the two channels never grade the same property twice.

Measured: oracle **1.000**, `nop` **0.000**. A decoder that hardcodes all 24
answer keys scores **0.214** — it keeps the error paths it implemented from the
documented section 6, but the `-5` hardcoding penalty cancels the `+5` it farms
from the keys. A decoder using protobuf varints and first-order deltas fails 8
of the 14 positive tests. Under the earlier all-or-nothing grader, Sonnet 4.5
passed 0 of 5 and Opus 4.5 passed 2 of 3.

## Additional Notes

The sample/challenge split is the difficulty, and it is fragile. Every labelled
capture is capped at 50 frames — below the 64-frame stride and deliberately not
equal to it, so the stride cannot be read off the longest labelled capture.
Adding one longer labelled capture silently destroys the task. The unlabelled
captures carry the long frame counts (88 to 512); the 128-frame ramp is the
intended lever, since on a linear series every residual is zero except at a
restart, so printing the non-zero positions yields `[0, 1, 64, 65]` directly.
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
