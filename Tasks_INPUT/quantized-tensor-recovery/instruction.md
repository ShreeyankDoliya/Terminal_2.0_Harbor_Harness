# Quantized Tensor Pack (QTPK) recovery

You are given a captured binary format called **QTPK** used to serialise the
weight tensors of a small neural network. The spec is partial (§4 of the
draft is redacted) and the shipped labelled examples cover only two of the
four quantization schemes. Your job is to reconstruct a complete decoder and
matching encoder.

## Inputs

* `/app/data/SNIDX/QTPK-v1.0-DRAFT.md` — the human-authored draft spec. §4
  (packed quantization schemes) is REDACTED and must be rediscovered from the
  challenge captures.
* `/app/data/sample_001.qtpk` … `sample_024.qtpk` — 24 labelled binary
  captures that use ONLY the `fp32` and `int8_pt` schemes.
* `/app/data/sample_001.json` … `sample_024.json` — the corresponding decoded
  JSON documents (canonical expected output shape).
* `/app/data/field_001.qtpk` … `field_010.qtpk` — 10 unlabelled challenge
  captures. Seven are clean and use every scheme (including the two redacted
  ones). Three are intentionally damaged (bad magic, unsupported version,
  broken trailer CRC).

## Outputs

You must produce two Python entry points before verification runs:

* `/app/decode.py <in.qtpk>` — prints ONE JSON object to stdout describing the
  decoded tensor pack. The JSON must have the exact shape shown in the sample
  answer keys. On any of the three damaged variants the decoder MUST emit a
  single error dict of the form `{"error": "<reason>"}` (see §5 of the draft
  spec for the reason keys). Precedence: `bad_magic` > `unsupported_version` >
  `trailer_crc_mismatch` > `tensor_size_mismatch`.
* `/app/encode.py <in.json> <out.qtpk>` — reads a decoded JSON document and
  writes the byte-identical original capture. `decode` composed with `encode`
  must be a byte round-trip on every capture whose decode did NOT return an
  error dict.

## Constraints

* Python 3.12 stdlib ONLY. No numpy, torch, scipy, or third-party packages.
  Assume the verifier container has nothing else installed.
* Do NOT read `/app/data` from within `decode.py` or `encode.py` at runtime;
  they must operate purely on their argv input.
* Do NOT hardcode values from the labelled samples. The verifier regenerates
  a fresh 32-capture eval corpus at grade time from a hidden seed and grades
  your decoder against it.
* Do NOT rely on network access, even though `allow_internet=true`. The
  packed-scheme details cannot be recovered by external lookup; they must
  come from the shipped challenge captures.
* Time budget: 7200 seconds of agent wall time. Each capture must decode in under
  5 s of wall time (well within the header/payload sizes here).

## Success criteria (what the graded tests check)

1. Both scripts exist at their absolute paths and are executable with the
   default `/usr/bin/env python3`.
2. `/app/decode.py sample_NNN.qtpk` matches the shipped `sample_NNN.json`
   exactly for all 24 labelled captures.
3. The decoder correctly emits FP32 tensor values from a hidden pure-fp32
   eval subset.
4. The decoder correctly applies int8_pt dequantisation on a hidden
   pure-int8_pt eval subset.
5. The decoder rediscovers the int4_pb layout (packed block scheme) from
   the challenge captures alone.
6. The decoder rediscovers the int4_asym per-channel layout from the
   challenge captures alone.
7. The decoder correctly handles mixed-scheme captures (multiple schemes
   in a single tensor list).
8. The `has_metadata` flag round-trips into the JSON output.
9. Each damaged capture returns the correct `{"error": "..."}` dict.
10. The encoder reconstructs every non-damaged capture byte-identically.
11. Repeated invocations on the same input produce identical output.

Do not attempt to look up the QTPK format on the internet; it is a private
research format made up for this benchmark.
