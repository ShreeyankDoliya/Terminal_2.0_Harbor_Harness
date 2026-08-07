# CATLG Page Directory Recovery

Reverse-engineer the redacted CATLG page-directory container from a partial draft
spec and a folder of snapshots, then deliver a byte-exact decoder and encoder.

## Task Metadata

- **Difficulty:** hard
- **Category:** Software
- **Subcategory:** Systems
- **Tags:** `file-operations` `archive` `catalog` `index` `binary` `stdlib` `python` `reverse-engineering`
- **Expert time estimate:** 8 hours
- **Junior time estimate:** 24 hours
- **Agent timeout:** 7200 s
- **CPUs / Memory:** 2 / 2048 MB

## Difficulty explanation

The draft specification (`environment/data/CATLG-v1.0-DRAFT.md`) fully documents
the 14-byte header and the *plain* page layout, but the whole *packed* chapter,
§4, is redacted. Crucially, every labelled sample (`sample_*.ctl` with a
`sample_*.json` key) is a plain page — the packed layout appears only in
unlabelled `field_*.ctl` snapshots. To recover it the agent must reconstruct four
independent conventions from raw bytes alone, and not one of them is a standard,
recognisable building block:

1. **Private trailer CRC.** The 4-byte trailer is not the stock `zlib` CRC-32.
   It is a reflected table CRC with a *private polynomial* and a *non-zero
   initial value*. The parameters must be fitted from the plain snapshots (whose
   bytes and answer keys are both known) before the trailer can be used as an
   oracle at all.
2. **Value-first field order.** A packed entry stores its fields reordered —
   the signed `value` comes first, then the kind byte, then the key length and
   key — not in the plain key-first order.
3. **Masked keys.** The key bytes of a packed entry are XOR-masked with a
   keystream drawn from a *non-canonical* 64-bit generator whose shift triple is
   not one of the well-known xorshift constants.
4. **Stride-gated accumulator.** The keystream seed for each packed entry comes
   from an accumulator that *resets* to an epoch-mixed value whenever the entry
   index is a multiple of the header `stride` byte, and otherwise *chains* on the
   previous entry's value. Miss the reset rule and every entry after the first
   stride boundary unmasks to garbage.

Each wrong reading decodes without raising and yields a *plausible but wrong*
page. Because the trailer CRC is private, the usual "check against the CRC"
reflex does not work until the CRC itself has been reverse-engineered — and that
can only be done against the plain samples, which reveal nothing about the packed
body. That is what makes this hard for capable models: the recognisable
footholds (stock CRC, canonical xorshift, natural field order) are all absent by
construction.

## Solution explanation

`solution/solve.py` is a single reference program installed as both
`/app/decode.py` and `/app/encode.py`; it dispatches on argument count. Decoding
recovers and verifies the private reflected-CRC trailer before parsing, then
walks the entries according to `flags.PACKED`. For plain entries it reads
`u16 key_len + key + u8 kind + i32 value`, plus an optional `u16`-prefixed label
on refs when `flags.HAS_LABEL` is set. For packed entries it reads the fields in
value-first order, unmasks the key with the non-canonical keystream, and derives
each entry's keystream seed from the stride-gated accumulator (reset on
`index % stride == 0`, chain otherwise). The encoder inverts everything so
re-encoding is byte-identical. Errors follow the precedence
`bad_magic > unsupported_version > trailer_crc_mismatch`.

## Verification explanation

A **separate** verifier image regenerates a hidden evaluation corpus from a
private seed (never present during the environment build) and runs the tests in
`tests/test_output.py`, scored by `tests/test_weights.json`. Fourteen positive
checks (total weight 46) cover decoder/encoder existence, single-object output,
answer-key reproduction, plain/packed/large-directory decoding, the three
rejection paths, magic-before-CRC precedence, byte-exact re-encoding of both
labelled and hidden snapshots, and a decode→encode round trip. Four
negative-weight probes subtract reward for the classic cheats: hardcoding the
labelled answers, letting output depend on the filename, reading `/app/data` at
runtime, and nondeterministic output. Reward is `passed_positive_weight / 46`,
clamped to `[-1, 1]`.

Reproduce with:

```
harbor run --path Tasks_INPUT/catlg-page-directory-recovery --agent oracle --env docker
```

## Measured scores

- `oracle`: **1.000** — the reference decoder+encoder passes all fourteen
  positive checks (46/46) and trips none of the negative probes.
- `nop`: **0.000** — with no `/app/decode.py` delivered, every positive check
  fails and no negative probe fires, so reward is exactly 0.

For calibration: a solver that handles only the plain layout and never recovers
§4 lands around **0.35** (roughly 16/46 — it loses the packed, large-directory,
hidden-encode and round-trip weights). A decoder that hardcodes the labelled
answers scores near **0.02** or lower once the `hardcoded_sample_answers` probe
(−5) fires.

## Additional Notes

Regenerate the on-disk corpus with:

```
python3 tests/test_output.py environment
```

This rewrites `environment/data/sample_*.ctl`, `sample_*.json`, and
`field_*.ctl` while preserving `CATLG-v1.0-DRAFT.md`. The seeds are pinned in
`tests/test_output.py`:

- `SAMPLE_SEED = 6631803776615487441` (labelled tier)
- `CHALLENGE_SEED = 41205344882910773` (unlabelled field tier)
- `EVAL_SEED = 7794561200449912833` (hidden verifier tier — never enters the
  environment image)

The labelled tier is intentionally plain-only; the packed layout must be
recovered from the field snapshots, and the hidden eval corpus is packed-heavy.
