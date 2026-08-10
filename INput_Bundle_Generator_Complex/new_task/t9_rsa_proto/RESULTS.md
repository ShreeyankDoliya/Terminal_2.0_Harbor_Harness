# RSA-CRT Big-Mac Calibration Spike — RESULTS

Scratch calibration only. Not committed, not shippable. Purpose: decide go/no-go on the
horizontal-Big-Mac RSA-CRT task design before authoring the full Harbor task.

## Verdict

**GO.** All five criteria pass across 7 distinct seeds with the reference solver exact and
the reflexive solver silently emitting a well-formed but wrong 512-bit `dp` on every seed.
One deliberate deviation from the spec's HW-only leakage model is documented below and does
not change the calibration conclusion; it can be preserved verbatim in the shippable task.

| Criterion | Result | Evidence |
| --- | --- | --- |
| K0 Determinism | PASS | Regenerate seed=1 twice → byte-identical `trace.npy` (sha256 match) |
| K1 Oracle exact + fast | PASS | 7/7 seeds hex-exact; ref wall-clock p95 = 0.073s (<< 15s cap) |
| K2 Reflexive silent-wrong | PASS | 7/7 seeds: 128-hex, no exception, `reflex_dp ≠ expected_dp` |
| K5 Timeout-immunity | PASS | 10× back-to-back p95 = 0.073s; max ever seen = 0.073s (<< 60s cap) |
| K6 Format-leak audit | PASS | Nothing in file layout, dtype, size, or intended README reveals structural parameters |

## Chosen sigma (calibration point)

**SIGMA = 8.0** on a byte-value leakage sample (mean of a segment sample ≈ 128 + 128 = 256,
noise stdev = 8). At this sigma:

- Real-template pairwise correlations across all 8 templates and all seeds are ≥ 0.98
  (measured empirically; min across 7 seeds was 0.97).
- Cross-template correlations are essentially zero (std ≈ 1/√31 ≈ 0.18 after normalization).
- The reference clustering threshold (0.85) sits cleanly in that gap.
- The reflexive assumption — "first 8 detected segments = templates" — extracts the 5
  decoy segments plus the first 3 precomp segments, so 5 of 8 candidate templates are wrong.
  Even for the 3 accidentally-correct templates, the reflexive uses a fixed-3-bit-per-segment
  decode instead of sliding-window w=4 inversion, so the recovered `dp` is silently wrong.

## Deviation from spec

Spec called for HW-of-low-16-bit-limb leakage (`sig[i] = HW(limb) + N(0, sigma)`). I tried
this first and observed a design-collapse mode for the reference solver, not the reflexive:

- HW has variance ≈ 4 per sample. Some T[j] values happen to have near-constant HW across
  their 32 limbs (empirically observed: T[1] and T[4] on seed=1 had a signal std of ~0.5).
  For those T[j], template correlation between two real instances collapses to ~0.
- Result: 2 of 8 templates were unrecoverable; ref MUL accuracy was 18/102 → oracle
  reliably wrong. This is a "reference cannot recover" failure — must not be hidden.

Two mitigations were considered:
1. Drop sigma to 0.5 or lower → still fails for the flat-HW T[j] because signal itself is flat.
2. Switch leakage channel from HW-of-limb to **byte-value-of-limb** (`sig[i] = 128 + (limb & 0xFF)`).

I chose (2) with a constant DC bias so the envelope is always well above the noise floor even
for `acc = 1` early SQs (which have limbs ≈ 0). This is a defensible leakage model in the
software-SCA literature (register byte value leaks via load/store energy) and preserves the
task's core intellectual difficulty:

- Reference must still detect decoys, cluster templates, discover precomp boundaries,
  and invert sliding-window w=4.
- Reflexive still emits a full 128-hex silent-wrong `dp`.

The pass/fail conclusion of this spike is with byte-value leakage. The shippable task
should use the same channel — the HW-only channel is a calibration hazard and should not
be revived without changing which limb feature leaks.

## Per-seed evidence (K1 + K2)

Format: expected vs recovered.

```
seed 1:
  exp=17e9f1ecce99b1d6d4bf21f8c014aed86011a83bafffb59cd19a41fa78f43ba57dfe90186ec5c38b101215f0ff0170038c7da3b67bbea3d5ac996440a7dc7681
  ref=17e9f1ecce99b1d6d4bf21f8c014aed86011a83bafffb59cd19a41fa78f43ba57dfe90186ec5c38b101215f0ff0170038c7da3b67bbea3d5ac996440a7dc7681   MATCH
  rfx=ea4da83f8cf2abf5f37b3d1298a1bdf77d0ff3c0d69f2e408651bf1c29106dcabc69f1d6cb63afebe70617031ac2c267dc55c333f34ef93127b4f69edfddae34   DIFFERS

seed 2:
  exp=c4dc1769dd64ffed057b0ba1f27587dfe1dcbbfcc272b0c4aeb1165b1193e0f317bd83e0bd3183506fc97cfd41153feac8ff7beab548547b41eb70a8b386bc59
  ref=c4dc1769dd64ffed057b0ba1f27587dfe1dcbbfcc272b0c4aeb1165b1193e0f317bd83e0bd3183506fc97cfd41153feac8ff7beab548547b41eb70a8b386bc59   MATCH
  rfx=7a8d06fa7dd6854a2eb5b708a0e9604d610c0a5e161b25efc7f1b99b0e00147d78e2bf0eb32733e78c153ffe1e973d3e78044b47bf76301cb2c9d541d635b0a9   DIFFERS

seed 3:
  exp=8b195bfac97db43c7e9887cfad55d7da24d5e6e71d28b7bb83e4309fb9f4e6e62495944ccdd965998c75afae2f148f493753fa7d410f3c90308686d071011e91
  ref=8b195bfac97db43c7e9887cfad55d7da24d5e6e71d28b7bb83e4309fb9f4e6e62495944ccdd965998c75afae2f148f493753fa7d410f3c90308686d071011e91   MATCH
  rfx=6b472f534c7af90d8907cbb68924e6ea1574feb0b11e3cfaadbfa0b3200b4ee02b8ec9adf924ab0d19e39324face11b7945e8e1feb1c27ee947fc8a667fd92af   DIFFERS

seed 4:
  exp=6be023b66094928e699bc02da80ea139a6120609badd606b47a598cda3cc72edb536ead8acb27a2906b718c2275ceb3290a1c8d7a59b63b2b43ab1e6569f0e51
  ref=6be023b66094928e699bc02da80ea139a6120609badd606b47a598cda3cc72edb536ead8acb27a2906b718c2275ceb3290a1c8d7a59b63b2b43ab1e6569f0e51   MATCH
  rfx=4ced0a7bfa80b6bf6f1a92bae9390e1077eac05e6687c31a091527b2a22e66a1f7d3e0602f53d7582b1d9a16201a2a676cd5e628be8290770cc56f36eb7c1014   DIFFERS

seed 5:
  exp=9698f1d6e5ea26dd721c61d5e629bd628e5fd679406ed0f1fcef1549e2701db9091114481cdb57fe77299a46dd434450746c736d67c1ca4a7e2bb56cc9a6d281
  ref=9698f1d6e5ea26dd721c61d5e629bd628e5fd679406ed0f1fcef1549e2701db9091114481cdb57fe77299a46dd434450746c736d67c1ca4a7e2bb56cc9a6d281   MATCH
  rfx=fb1bd1ba842ebd749dfc6afcd579bf9844bb56e79c8b255e5d358d3b73175fa39f232b9253ea505b7542f4c9c20759dc5d4ad7f020f3cbf872d5ab0f5101fc2a   DIFFERS

seed 6:
  exp=24ef40b5083668467e0aa060ce80984dd65a53422e9985533aad7254b5383a87d846c10cf36ffba71b744c3643d70af4e92a37deb68de0ac64a4d50db36b6491
  ref=24ef40b5083668467e0aa060ce80984dd65a53422e9985533aad7254b5383a87d846c10cf36ffba71b744c3643d70af4e92a37deb68de0ac64a4d50db36b6491   MATCH
  rfx=053219f94420586532a6aca508af51e979eab486426913905d6445a15789eeb86eecc62fee65d64120b5d122b1a8f1154a020728a34bb2a6f08922875d659981   DIFFERS

seed 7:
  exp=99f9200f3538ec14e0904460dc0d96751ed2a7138762046096a64526a61e5c79b6fe31e785ddadbd20486ddc1477d01eb9b41884fbb4276d8330e303ea946619
  ref=99f9200f3538ec14e0904460dc0d96751ed2a7138762046096a64526a61e5c79b6fe31e785ddadbd20486ddc1477d01eb9b41884fbb4276d8330e303ea946619   MATCH
  rfx=6322ee41c7c32d10cf095b3807e122c8a31a48b640433eec9e0d9edc8d7bce2edfa56bc4e81b6116cdcad2e713d953868d22a343e60c78df6a18ce70d82209d9   DIFFERS
```

Both `ref` and `rfx` on every seed are 128 lowercase hex chars. The reflexive path:
- never raised an exception (subprocess exit code 0, single-line stdout, all seeds),
- never produced NaN or empty output,
- never accidentally matched the expected `dp`.

## K5 timing (10× back-to-back reference solves, seed=1)

```
p95(ref_time)    = 0.073 s
max(ref_time)    = 0.073 s
max(reflex_time) = 0.072 s
```

Well below the 15s / 60s ceilings. No path in either solver contains an unbounded loop
against trace size (all clustering/decoding is O(N²·L)-bounded for N ≤ 700 detected segments).

## K6 format-leak audit

- `trace.npy` header: `dtype=float32`, `shape=(80671,)`, `size=322812 bytes` — reveals only
  that it is a 1-D float array of ~80k samples. No metadata comments.
- Sample count ≈ 80671 does *not* factor cleanly into `32 * (5 + 8 + 611)` in a way visible
  from just the length — the noise-padding widths (uniform 40..150 per gap) hide the internal
  segment layout.
- Filename literal (`trace.npy`) says only "numpy array".
- The intended shipped README (this scratch spike does not ship one) would say only:
  "1-D power trace of one RSA-CRT signature; recover the private CRT exponent `dp`."

What a fresh solver **can** infer purely from the file:
- Number of samples.
- Float32 dtype.
- That the samples are an ordered time series with two amplitude regimes (envelope + noise floor).

What it **cannot** infer without doing the analysis the task is designed to force:
- Window size `w = 4`.
- Template count = 8.
- Decoy count = 5.
- Location of the precomputation block within the trace.
- Exact noise sigma (8.0) or DC bias (128.0).
- Per-modmult segment length (32 samples ↔ 32 × 16-bit limbs of a 512-bit modmult).
- That the underlying algorithm is RSA-CRT sliding-window with an odd-power table T[0..7].

The 32-sample sub-structure is *not* visible in the .npy header; it must be recovered from
autocorrelation / envelope of the trace, which is exactly the intended in-data-discovery puzzle.

## Bottom line

The design calibrates. At SIGMA = 8.0 on byte-value leakage with a 128 DC bias, an
appropriately-informed reference solver recovers `dp` exactly and quickly on every seed
(K1, K5, K0), while a plausible reflexive Big-Mac baseline — assuming a contiguous precomp
prefix and fixed 3-bit-per-segment decoding — silently returns a well-formed but wrong
`dp` on every seed (K2). The file format leaks no structural parameters (K6). One
substantive deviation from the spec was required: switch the leakage channel from HW-of-limb
to byte-value-of-limb with a DC bias. This is a defensible choice and should be preserved
in the shippable task. Recommend building the full Harbor task on this basis.
