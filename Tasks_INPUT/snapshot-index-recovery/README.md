# Snapshot Index Recovery

## Task Metadata

- **Difficulty:** `hard`
- **Category:** `Software`
- **Tags:** <code>reverse-engineering</code> <code>binary-format</code> <code>file-format</code> <code>generalisation</code> <code>python</code>
- **Expert time:** 8 hours
- **Junior time:** 24 hours
- **Agent timeout:** 2 hours
- **CPUs:** 2
- **Memory:** 2 GB

## Difficulty explanation

SNIDX is invented, so nothing about it can be recalled — only derived. The
surviving specification documents the header, the unpacked entry layout, both
trailer semantics and all three error paths, then redacts the whole of section
4 down to bare subsection titles: the agent learns that a packed layout, a
per-entry prefix representation, an interaction with HAS_TARGETS and boundary
conditions at `entry_count == 1` all exist, and nothing whatsoever about how
any of them work. Only 24 captures ship with answer keys, and every one of
them is unpacked, so the labelled tier pins the JSON output shape and reveals
no part of the packed layout. Three conventions must be right simultaneously
before a single packed capture decodes: the per-entry LCP-shared byte count
against the previous entry's full name, the fact that the first packed entry
always has `shared == 0` (because there is no previous entry), and the fact
that the packed layout reuses the entry tail (kind, size, mtime_off, optional
target) unchanged from the unpacked layout. That last one is the deepest trap,
because an agent that assumes the packed layout replaces the whole entry
format will silently corrupt the size, mtime and target fields on every
packed capture while its unpacked-tier tests continue to pass.

## Solution explanation

`solve.sh` installs `solve.py` as both required programs (`/app/decode.py` and
`/app/encode.py`), then diffs the decoder against every answer key and finally
rebuilds every shipped capture byte for byte through the encoder. One file
serves both roles because it dispatches on argument count: one argument
decodes, two encode. It reads the 16-byte header with `struct`, checks magic
before version before `zlib.crc32` so a doubly damaged file reports
`bad_magic`. Unpacked entries are `name_len + name + kind + size + mtime_off +
optional symlink target`; packed entries replace `name_len + name` with
`shared + suffix_len + suffix`, reconstructing each entry's full name against
the previous entry's name (`shared` is 0 for entry 0 because there is no
previous entry). Encoding is the same table walked backwards; the encoder
computes the LCP against the previous name and writes the same tail as the
unpacked path.

## Verification explanation

Grading runs in a separate container holding only CPython 3.12 and pytest; the
agent's two programs are the only things that cross into it. The evaluation
corpus is regenerated there from `EVAL_SEED`, which exists solely in
`tests/test_output.py` and never enters the environment build context, so 32
captures the agent has never seen are produced at grade time. Memorising
outputs, enumerating answers or editing `/app/data` all yield nothing.

Twenty positive tests carry weights in `{1, 3, 5}` totalling 50; reward is
earned weight over the positive total, clamped to `[-1, 1]`. Four negative
tests totalling `-18` charge distinct cheats: baking in the labelled answers,
varying output by file name, referencing `/app/data` from a delivered program,
and returning unstable output across invocations. `tests/rubric.json` holds
twelve judged criteria covering only process and design, so the two channels
never grade the same property twice.

## Measured scores

- `oracle`: **1.000** (all twenty positives pass; no negatives fire).
- `nop`: **0.000** (no artifacts delivered; every "test_*_exists" and every
  behavioural test fails; negative tests short-circuit because the decoder
  does not exist to be interrogated).
- A decoder correct on the unpacked tier only, without any packed-layout
  support, is estimated at **≈0.60** (all unpacked positives, no packed
  positives, no negative fires — but capped when
  `test_encoder_reproduces_eval_corpus` and `test_round_trip_agent_pipeline`
  fail).
- A decoder that hardcodes the 24 labelled answer keys and returns them by
  name is estimated at **≈-0.14** (labelled positives all pass, but
  `test_negative_weight_hardcoded_sample_answers` at `-5` fires and the eval
  positives all fail; the encoder tests also fail).

The precise numbers are reproducible by running `harbor run --path
Tasks_INPUT/snapshot-index-recovery --agent oracle --env docker` and its
`--agent nop` counterpart.

## Additional Notes

The two-tier corpus is the difficulty, and it is fragile. The labelled tier
is confined to captures with `flags.PACKED = 0`; adding a packed capture to
`SAMPLE_SPECS` hands over §4 and destroys the task. The unlabelled tier is
the sole evidence for the packed layout and carries the awkward shapes on
purpose: one packed entry (so `shared == 0` is exercised), packed captures at
just above the labelled entry-count ceiling, and packed captures with and
without symlink targets. `EVAL_SPECS` probes entry counts `1`, `2`, `3`, `64`,
`65`, `128`, `255`, `256`, `1024` and `2000`, because the LCP boundary
conditions and the u8/u16 boundaries live exactly there.

`tests/test_output.py` is self-contained: it carries the encoder, all three
corpus tiers and the graded tests, and imports nothing outside the standard
library. Regenerate the shipped corpus after editing it:

```bash
python3 tests/test_output.py environment
```

Sample and challenge bytes derive from `SAMPLE_SEED = 20260806` and
`CHALLENGE_SEED = 30117733`. `EVAL_SEED = 918273645` lives in the same file,
which reaches only the verifier image, so graded captures can never appear in
the agent's container.
