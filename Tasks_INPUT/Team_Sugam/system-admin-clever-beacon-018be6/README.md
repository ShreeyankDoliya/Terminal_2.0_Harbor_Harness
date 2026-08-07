# System Admin Clever Beacon 018be6

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `Software` (user-facing: `system-admin`)
- **Subcategory:** `Systems`
- **Tags:** <code>reverse-engineering</code> <code>binary-format</code> <code>sysadmin</code> <code>generalisation</code> <code>python</code>
- **Expert time:** 16 hours
- **Junior time:** 32 hours
- **Agent timeout:** 2 hours
- **CPUs:** 2
- **Memory:** 2 GB
- **Generator seed:** `000000011f018be6`

## Difficulty explanation

CRONT is invented, so nothing about it can be recalled — only derived. The
surviving specification documents the 16-byte header, the three flag bits, the
unpacked record layout, the trailer and all three error paths, but redacts its
record-packing chapter (§4) down to bare hints and elides the signed-varint
mapping in §5.2. Before a single packed capture decodes, the agent must
independently reconstruct four conventions that are never spelled out and must
all be right at once:

- `size_bytes` and `inode` are LEB128 unsigned varints, not fixed-width ints,
  so record length is data-dependent and cannot be scanned by offset.
- `mtime` is stored as a **signed** delta from `base_time` under a zigzag
  mapping; a decoder that reads it as an unsigned varint corrupts every
  capture whose delta is negative.
- The device path is delta-packed under `FLAG_PACKED`: a shared-byte count
  taken as the longest common prefix against the **previous** record's device
  path, then a suffix, with the first packed record forced to `shared == 0`
  because there is no previous path.
- `mount_point`, `fstype` and `options` are **never** packed, even when
  `FLAG_PACKED` is set — only the device path is.

The two-tier corpus is the deepest trap. Every labelled `sample_NNN` capture is
unpacked (`flags.packed = false`) with no varint-wide fields and no negative
`mtime` deltas, so an agent that generalises only from the answer keys pins the
JSON output shape but never observes the packed layout, the varints or the
signed delta. It then silently mis-decodes every packed field capture and every
graded evaluation capture while its unpacked-tier checks keep passing.

## Solution explanation

`solve.sh` installs `solve.py` as both required programs (`/app/decode.py` and
`/app/encode.py`), diffs the decoder against every shipped answer key, then
rebuilds every capture byte for byte through the encoder. One file serves both
roles because it dispatches on argument count: one argument decodes, two encode.
It reads the 16-byte header with `struct`, checks magic before version before
`zlib.crc32` so a doubly damaged file reports `bad_magic`. Each record decodes
the device path (delta-packed against the previous device when `FLAG_PACKED` is
set, else length-prefixed), then the always-unpacked `mount_point` and
`fstype`, then `size_bytes` and `inode` as LEB128 unsigned varints, then the
`mtime` delta as a zigzag signed varint added to `base_time`, then `options`
when `FLAG_HAS_OPTIONS` is set, then `dump` and `passno` bytes when
`FLAG_HAS_FSCK` is set. Encoding walks the same table backwards, recomputing the
longest common prefix against the previous device path (`shared` is 0 for the
first record) and re-emitting the identical varints, so the round-trip is
byte-exact.

## Verification explanation

Grading runs in a separate container holding only CPython 3.12 and pytest; the
agent's two programs are the only things that cross into it. The evaluation
corpus is regenerated there from `EVAL_SEED`, which exists solely in
`tests/test_output.py` and never enters the environment build context, so
captures the agent has never seen — packed layouts, wide varints and both-sign
`mtime` deltas at edge entry counts — are produced at grade time. Memorising
outputs, enumerating answers or editing `/app/data` all yield nothing.

Sixteen positive tests carry weights in `{1, 3, 5}` totalling 50; reward is
earned weight over the positive total, clamped to `[-1, 1]`. Four negative
tests totalling `-18` charge distinct cheats: baking in the labelled answers,
varying output by file name, referencing `/app/data` from a delivered program,
and returning unstable output across invocations. `tests/rubric.json` holds
twelve judged criteria covering only process and design, so the two channels
never grade the same property twice.

## Measured scores

- `oracle`: **1.000** (all sixteen positives pass; no negatives fire).
- `nop`: **0.000** (no artifacts delivered; every "test_*_exists" and every
  behavioural test fails; negative tests short-circuit because the decoder does
  not exist to be interrogated).
- A decoder correct on the unpacked tier only, without packed-layout, varint or
  signed-delta support, is estimated at **≈0.42** (the unpacked-shape and error
  positives pass, but the packed, varint, signed-delta and eval positives all
  fail).
- A decoder that hardcodes the labelled answer keys and returns them by name is
  estimated at **≈-0.14** (labelled positives pass, but
  `test_negative_weight_hardcoded_sample_answers` at `-5` fires and the eval
  positives all fail; the encoder tests also fail).

The precise numbers are reproducible by running `harbor run --path
Tasks_INPUT/system-admin-clever-beacon-018be6 --agent oracle --env docker` and
its `--agent nop` counterpart.

## Additional Notes

The two-tier corpus is the difficulty, and it is fragile. The labelled tier is
confined to captures with `flags.packed = false`, no wide varints and no
negative `mtime` deltas; adding any of those to `SAMPLE_SPECS` hands over §4 and
§5.2 and destroys the task. The unlabelled `field_NNN` tier is the sole evidence
for the packed layout and the varints, and carries the awkward shapes on
purpose: one packed record (so `shared == 0` is exercised), packed captures just
above the labelled entry-count ceiling, and captures with and without options
and fsck fields. `EVAL_SPECS` probes entry counts `1`, `2`, `3`, `64`, `65`,
`128`, `256`, `512`, `1024` and `2000`, because the LCP boundary conditions and
the u8/u16 boundaries live exactly there.

`tests/test_output.py` is self-contained: it carries the encoder, all three
corpus tiers and the graded tests, and imports nothing outside the standard
library. Regenerate the shipped corpus after editing it:

```bash
python3 tests/test_output.py environment
```

Sample and challenge bytes derive from `SAMPLE_SEED = 1215326937436816521` and
`CHALLENGE_SEED = 5093358571979552124`. `EVAL_SEED = 7009244052507220994` lives
in the same file, which reaches only the verifier image, so graded captures can
never appear in the agent's container.
