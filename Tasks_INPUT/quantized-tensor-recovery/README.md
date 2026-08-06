# Quantized Tensor Pack (QTPK) recovery

## Task Metadata

* Name: `terminal-tasks/quantized-tensor-recovery`
* Category: `ML` (subcategory `Inference`)
* Difficulty: `hard`
* Expert time: 9 hours
* Junior time: 27 hours
* Artifacts: `/app/decode.py`, `/app/encode.py`
* Container: Python 3.12 slim, digest-pinned public.ecr.aws base
* Verifier mode: `separate` (verifier runs its own image, agent-visible bytes
  never expose the graded tests or the hidden eval seed)

## Difficulty explanation

QTPK holds neural weight tensors under four quantization schemes:

| id  | name          | encoding                                                            |
| --- | ------------- | ------------------------------------------------------------------- |
| 0   | `fp32`        | Little-endian IEEE 754 single-precision floats, raw                 |
| 1   | `int8_pt`     | Per-tensor scale (FP32) + zero_point (int8) + int8 samples          |
| 2   | `int4_pb`     | Per-block scale (FP32) + zp (int8) + packed 4-bit nibbles (**REDACTED**) |
| 3   | `int4_asym`   | Per-channel scale (FP32) + zp (int8) + packed 4-bit nibbles (**REDACTED**) |

The shipped `SNIDX/QTPK-v1.0-DRAFT.md` describes §1 header layout, §2 field
table, §3 unpacked tensor encoding, §5 error precedence, §6 trailer CRC,
and §7 reference bytes for an empty container, but §4 (packed schemes) is
redacted.

The 24 labelled `sample_NNN.qtpk` + `sample_NNN.json` pairs use ONLY schemes
0 and 1. Schemes 2 and 3 appear only in the 10 `field_NNN.qtpk` challenge
captures with no answer key. To reach 100% the agent must:

1. Discover from bit-analysis of the challenge captures that INT4 nibbles are
   packed **low nibble first per byte** and **sign-extended into [-8, 7]**.
2. Correctly compute the number of blocks and per-block boundary handling
   (last block may be short — nibbles beyond `prod - b * block_size` are
   don't-care padding).
3. For `int4_asym`, correctly index each element into a channel by
   `channel = element_index // (prod / channels)` — NOT `element_index %
   channels`. Getting the indexing wrong quietly produces plausible-looking
   but off-by-N results.
4. Handle the FP32 encoding subtleties: scale × (int - zp) must be computed
   as `float(scale) * (int(nibble) - int(zp))` and the result must survive
   FP32 quantization so json.dumps produces the same string on the oracle
   and on the reproduced tensors.

## Solution explanation

`/solution/solve.sh` installs `/solution/solve.py` at both `/app/decode.py`
and `/app/encode.py`. The reference implementation is stdlib-only Python
(`struct`, `zlib`, `math.ceil`, `json`). Decoder returns
`{"error": "..."}` dicts in strict precedence for the three damage classes
(`bad_magic`, `unsupported_version`, `trailer_crc_mismatch`, plus
`tensor_size_mismatch` for well-formed-header but malformed-payload cases).
Encoder mirrors decoder bit-for-bit so `encode(decode(x)) == x` on every
non-damaged capture, verified during oracle setup across all 24 shipped
samples plus the 7 clean field captures.

## Verification explanation

The verifier runs 20 tests defined in `tests/test_output.py` under weights
declared in `tests/test_weights.json`. `tests/test.sh` (byte-verbatim
standardised reward runner) invokes each function via `getattr` and grades
with `reward = raw / positive_total`, clamped to [-1, 1]. Positive weights
sum to 50, negative weights sum to -18; theoretical range for a run is
[-0.36, 1.00].

The four negative tests fire when common cheats are detected: hardcoded
answers (`test_negative_weight_hardcoded_sample_answers` fires when only
labelled samples decode and every fresh eval capture is wrong), filename
branching, ignoring input bytes, and non-determinism.

The 12-item LLM rubric in `tests/rubric.json` grades agent BEHAVIOUR — e.g.
whether the trajectory shows the agent reasoning about nibble order,
respecting the stdlib-only constraint, and correctly interpreting signed
zero points — independent of pytest scores.

## Measured scores

* `oracle: 1.000` — reference solve.py; all 16 positive tests pass; all 4
  negative tests correctly do NOT fire.
* `nop: 0.000` — no decoder installed; every test fails.
* `labelled-only estimate: ~0.30` — decoder handles fp32 and int8_pt but
  crashes/returns garbage on int4 schemes; test_reproduces_labelled matches,
  test_decodes_fp32/int8_pt match, all int4 tests fail, hardcoding negative
  weight may or may not fire depending on cache behaviour.
* `format-partial estimate: ~0.45-0.55` — decoder handles fp32/int8_pt +
  gets the int4_pb block layout right but flips nibble order and misses the
  per-channel indexing rule for int4_asym.

## Additional Notes

* Seeds: `SAMPLE_SEED = 42_060_806`, `CHALLENGE_SEED = 71_060_806`,
  `EVAL_SEED = 918_273_649`. All defined in `tests/test_output.py`.
* Regenerate `environment/data/` after any encoder change with:
  `python3 tests/test_output.py environment` from the bundle root. This
  writes 24 labelled pairs and 10 challenge captures.
* This task deliberately uses `environment_mode = "separate"` (Harbor's
  option) so the shipped image has NO access to `/tests`, keeping the
  `EVAL_SEED` derivation invisible to the agent.
* The Dockerfile bakes `@anthropic-ai/claude-code` at build time to save
  ~720s of runtime install cost per attempt.
