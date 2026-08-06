# Event Ledger Recovery

## Task Metadata

- Name: `terminal-tasks/event-ledger-recovery`
- Category: `Security` (subcategory: `Forensics`)
- Difficulty: `hard`
- Expert time estimate: 8 hours
- Junior time estimate: 24 hours
- Agent timeout: 7200 seconds
- Verifier timeout: 2700 seconds
- Environment mode: `separate`
- Artifacts: `/app/decode.py`, `/app/encode.py`

## Difficulty explanation

The task is a made-up-format reverse-engineering exercise with three redacted
subsections in the spec and a labelled tier that deliberately avoids the
redacted behaviour. Agents that stop after passing the labelled samples miss:

1. The built-in category table `("auth", "data", "system")` at indices 0..2,
   which the spec's §5 redaction hides but which the challenge tier requires.
2. The `FLAG_INCREMENTAL_TABLES` behaviour, where the actor and extra_category
   tables are omitted and the ledger uses whatever tables the previous file in
   the sequence established.
3. The u16 `seq` wrap-around near 65535 → 0, which every labelled capture stays
   away from but the challenge tier deliberately provokes.

Both a decoder AND a byte-exact encoder must exist, and the encoder must
regenerate LEB128 delta-time from the emitted absolute `time_ns` values. Three
damage classes (`bad_magic`, `unsupported_version`, `trailer_crc_mismatch`)
must be returned as error dicts in strict precedence.

## Solution explanation

The reference solution (`solution/solve.py`, ~340 lines, stdlib-only) parses
the 16-byte header (magic 4 + version 1 + flags 1 + event_count u16 LE +
base_time_ns u64 LE), consumes an optional metadata string (uvarint length +
utf8), then reads an actor table and an extras table (each `uvarint count`
followed by `uvarint namelen + utf8` names). It iterates events reading LEB128
delta-time (cumulated into absolute `time_ns`), `uvarint actor_index`,
`uvarint category_index`, `u16 LE seq`, `u8 kind`, and a length-prefixed utf8
payload. Category resolution concatenates a private
`BUILTIN_CATEGORIES = ("auth", "data", "system")` tuple with the ledger's
extras. The encoder reverses every step, converting absolute `time_ns` back
into deltas via subtraction from the previous event.

## Verification explanation

The verifier ships a self-contained `tests/test_output.py` that regenerates
the environment corpus (24 labelled sample_*.eldg + sample_*.json pairs, 10
field_*.eldg with three deliberately damaged) and also materializes a hidden
32-item eval corpus at verify time. Twenty pytest-style functions with signed
weights grade the solution. Positive tests cover decoder existence, encoder
existence, single-object output, byte-identical labelled reproduction, six
behaviour matrices (bare / with-metadata / extra-categories / incremental /
wrap-seq / mixed), three damage classes, precedence, and both encoder round-
trip tiers. Four negative tests punish hardcoded answer tables,
filename-dependent behaviour, `/app/data` consultation at runtime, and
non-deterministic output. Reward = `raw / positive_total`, clamped to
`[-1, 1]`, written to `/logs/verifier/reward.json` and `reward.txt`, with a
full CTRF summary at `/logs/verifier/ctrf.json`.

## Measured scores

- oracle: 1.000
- nop: 0.000
- labelled-only estimate: ~0.30-0.40 (misses builtin-categories, incremental,
  wrap-seq, and both encoder round-trip tiers)
- format-partial estimate: ~0.55-0.70 (recovers builtin-categories and
  wrap-seq but not incremental-tables)

## Additional Notes

- Corpus seeds: `SAMPLE_SEED=606082026`, `CHALLENGE_SEED=901122026`,
  `EVAL_SEED=918273651`. The first two are baked into shipped bytes; the third
  is only referenced at verify time.
- To regenerate the environment corpus manually:
  `python3 tests/test_output.py environment` from the bundle root.
- The single positive test whose expected behaviour is documented but not
  otherwise exercised is `test_magic_precedes_version_precedes_crc`, which
  synthesizes a triply-damaged capture in memory and asserts the error dict is
  `{"error": "bad_magic"}` (the earliest failure wins).
