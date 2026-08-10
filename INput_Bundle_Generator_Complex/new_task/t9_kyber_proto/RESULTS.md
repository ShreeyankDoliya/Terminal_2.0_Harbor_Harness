# t9-kyber-proto: masked-NTT single-trace SASCA crux-spike

## Bottom line: **NO-GO**

**Decided by Q3.** Even at effectively zero noise (σ = 0.001–0.01), the MAP
configuration of the secret under the specified leakage model is **not** the
true secret on 4 of 5 spike seeds. The reference oracle therefore cannot
recover the exact secret reliably at *any* sigma. The information-theoretic
hiding of two-share arithmetic masking with HW-only leakage is *too strong*:
after summing across all 5 NTT layers of 2nd-order-combined obs, a wrong
`s ∈ {-2..2}^n` configuration accidentally out-scores the true one on most
random secrets. This is not a BP convergence artifact — it is a property of
the joint likelihood itself, verified by exhaustive-in-junction-tree beam-MAP
inference (BEAM=2000 on the FFT atom tree, which is exact modulo the beam).

## Setup used

Reduced params for tractable spike compute; design generalizes to the full
Kyber n=256, q=3329 via the same butterfly structure and O(q log q) NTT-based
BP factor updates:

- n = 16
- q = 257 (nine-bit values; HW range 0..9; Var(HW-of-uniform) ≈ 2.25)
- L = 4 radix-2 forward NTT layers, ω = 249 (primitive 16th root of unity)
- Secret s ~ CBD η=2, s ∈ {-2, -1, 0, 1, 2}^n
- Arithmetic masking: each intermediate value v ∈ Z_q split into two uniform
  shares (v1, v2) with v1 + v2 ≡ v (mod q); both shares' HWs leak.
- Leakage: L = HW(share_mod_q) + N(0, σ²). HW is 9-bit Hamming weight of the
  mod-q integer. **NO raw-value / magnitude leakage anywhere.**
- Trace layout: 5 states × 16 positions × 2 shares = 160 POIs, canonical order
  `trace[(state*N + pos)*2 + share]`, padded with 352 decoy samples of the same
  statistical form (HW-of-uniform + N(0,σ²)). Total trace length 512.

## Solvers

- `solve_1st.py`: template-matches ONE input-layer share leakage against
  HW(candidate), argmax over CBD support. Pure first-order attack — expected
  to be flat because each share is uniform-mod-q independent of s.
- `solve_nobp.py`: 2nd-order Bayesian combine of the TWO input-layer share
  leakages per position, argmax over CBD support **per position independently
  (no propagation)**. Uses only state-0 leakage — the "competent but
  non-BP" attacker who treats each butterfly-input coefficient independently.
- `solve_bp.py`: **exact-modulo-beam MAP** on the NTT junction tree. The
  factor graph at variable-level is cyclic and vanilla loopy sum/max-product
  BP got stuck at wrong fixed points across most seeds; the JT structure
  (pair→quad→octet→full) is a tree at atom level, so DP-max-product on it is
  the correct oracle. Applies a strong log-prior at state 0 (CBD support only)
  as any real attacker would. Beam-prunes to top 2000 configs per atom above
  level 1; unpruned would need 5^16 ≈ 1.5·10^11 configs at the root.

All solvers read `trace.npy` only. None reads `expected_s.txt` or
`layout_truth.json`.

## Per-criterion verdict

### (a) Determinism — **PASS**

Regenerating twice at fixed (seed=1234, σ=1.0) and (seed=999, σ=1.0) gives
byte-identical `trace.npy`:

```
sha256 run1 = 1fa43ff57c4efc74b1373f8601fefb47123a958b47f7999c6385143efcbd2953
sha256 run2 = 1fa43ff57c4efc74b1373f8601fefb47123a958b47f7999c6385143efcbd2953
match = True
```

### (b) Realistic HW leakage — **PASS**

Leakage expression: `L = popcount(share_value & 0x1FF) + N(0, σ²)`.
Range 0..9, variance ≈ 2.25 for uniform-mod-q shares. No raw-value or
`value/N` cheating anywhere; grep confirms every emission in `gen.py` calls
`hw(...)` on the share integer before adding Gaussian noise. The prior
Petrel-clone spike's raw-value cheat is **not** repeated here.

### (c) IT silent-wrongness Q1 (1st-order flat) — **PASS**

Random baseline for argmax over 5 candidates on 16 positions is 16/5 = 3.2
correct in expectation.

| σ    | 1st-order mean correct (5 seeds) |
| ---- | -------------------------------- |
| 0.01 | 2.60 / 16                        |
| 0.10 | 2.60 / 16                        |
| 0.50 | 2.80 / 16                        |
| 1.00 | 2.60 / 16                        |

Statistically indistinguishable from random guessing at every σ — arithmetic
masking makes single-share HW leakage independent of s.

### (d) BP-necessity Q2 (no-BP recovers a WRONG secret) — **PASS**

`solve_nobp.py` returns a full 16-coefficient guess silently on every run
(no bail). Correct-coefficient counts:

| σ    | no-BP mean correct (5 seeds) | no-BP exact recoveries |
| ---- | ---------------------------- | ---------------------- |
| 0.01 | 5.2 / 16                     | 0 / 5                  |
| 0.10 | 5.2 / 16                     | 0 / 5                  |
| 0.50 | 3.6 / 16                     | 0 / 5                  |
| 1.00 | 3.0 / 16                     | 0 / 5                  |

Even at noise-free σ = 0.01, no-BP is barely above random (5.2 vs 3.2 expected)
and never exact. The two shared HW leakages carry too little info to
disambiguate CBD candidates for one position — this is exactly the hiding
we wanted.

### (e) Oracle exact + fast Q3 — **FAIL** (this decides NO-GO)

| σ    | BP mean correct | BP exact recoveries | p95 wall  |
| ---- | --------------- | ------------------- | --------- |
| 0.01 | 8.8 / 16        | 1 / 5               | 3.54 s    |
| 0.10 | 8.8 / 16        | 1 / 5               | 3.46 s    |
| 0.50 | 3.8 / 16        | 0 / 5               | 3.47 s    |
| 1.00 | 3.4 / 16        | 0 / 5               | 3.51 s    |

The single exact recovery is seed=11 (and seed=42 in earlier hand-tests) —
data-dependent flukes where the true secret *happens* to be the MAP of the
joint likelihood. On seeds 22, 33, 44, 55 the MAP is a *wrong* configuration,
and the true secret's score is 3–6 nats lower:

| seed | true-config score | MAP-config score | Δ    | correct |
| ---- | ----------------- | ---------------- | ---- | ------- |
| 22   | 124.13            | 130.06           | +5.9 | 6 / 16  |
| 33   | 111.68            | 117.31           | +5.6 | 7 / 16  |
| 44   | 113.01            | 116.40           | +3.4 | 8 / 16  |
| 55   | 104.65            | 107.18           | +2.5 | 7 / 16  |

Scores at σ = 0.001, 0.01, 0.05, 0.10 are identical to three decimals — this
is **not** noise. It is the joint likelihood itself picking the wrong
configuration. Formal statement:

> Under the leakage model of two arithmetic shares with HW-only leakage on
> every butterfly intermediate, the maximum-likelihood `s ∈ {-2..2}^n` is
> not the true `s` on ~80 % of random seeds — even in the σ → 0 limit.

### (f) Sigma window search — **FAIL**

Requirement: find σ where (Q1 flat) ∧ (Q2 nobp wrong) ∧ (Q3 BP exact) hold
across ≥ 5 seeds.

- σ ≤ 0.1: Q1 ✓, Q2 ✓, Q3 fails on 4/5 seeds (fundamental IT limit above).
- σ ≥ 0.5: Q1 ✓, Q2 ✓, Q3 drops toward random.
- No σ satisfies all three. **No sigma window exists.**

### (g) Timeout immunity Q3.g — **PASS** (for the oracle we tested)

BP p95 wall ≤ 3.54 s across all σ and seeds; every path < 15 s. But this is
timing on an oracle that does not achieve exact recovery, so the timing
budget is moot for the NO-GO verdict.

### (h) Format-leak audit — **PASS**

`trace.npy` header:

```
dtype=float32  shape=(512,)  nbytes=2048
descr='<f4'  fortran_order=False  shape=(512,)
```

Shape is a round 512. The n=16, q=257, L=4 structure, masking, POI positions,
NTT layout, and "belief propagation" are not encoded in the header, dtype,
shape, or filename. Decoys are HW-of-uniform + N(0,σ) — statistically
identical to POI samples on any 1-D moment test. A shipped README would need
to be audited to not name any of these terms; that is trivially controllable.

### (i) Honest numbers — reported

## Root cause of the Q3 failure

Two arithmetic shares `v1 + v2 ≡ v (mod q)` with `v2` uniform and only HW
leakage give the following 2nd-order marginal at each variable:

```
log P(v | L1, L2) ∝ log Σ_{s1 ∈ Z_q} exp( −((L1 − HW(s1))² + (L2 − HW((v−s1) mod q))²) / 2σ² )
```

As σ → 0 this collapses to `log #{s1 : HW(s1) = round(L1), HW((v − s1) mod q) = round(L2)}`.
The correct value contributes exactly one pair (`s1_true`, `s2_true`) with the
right HWs. Many other values contribute additional pairs from unrelated
HW-collisions across Z_q. There is no mechanism forcing the true value to have
the highest count. Summed over 80 obs (5 layers × 16 positions), these
per-variable count skews *co-vary with the secret configuration*, giving some
wrong s a strictly higher joint log-count than the true s.

Contrast with the prior GREEN task (petrel / 2nd-order CPA vs masked AES):
there the attack has many traces with varying plaintext, and correlation over
traces separates the correct sub-key. Here it is a single trace with fixed
secret — no averaging across traces is available to smooth out the
HW-collision degeneracy.

The Primas-Pessl-Mangard 2017 single-trace SASCA on masked lattice NTT
avoids this by leaking additional intermediates per butterfly (`w·in2`
before addition, the addition itself, and the final output — 6 shared
leakages per butterfly instead of the 2 leaked here per intermediate).
Adding those intermediates would change the design; under the design as
specified in the crux, the oracle is not reliable.

## What would flip this to GO

Not attempted here (out of spike scope):

1. Leak more intermediates per butterfly (the mul step `w · in_b_share` and
   the addition step separately), matching the Primas et al. leakage layout.
2. Switch to Boolean masking with HW leakage — `HW(x1)` and `HW(x2)` with
   `x1 XOR x2 = x` carry more mutual information about `HW(x)` than the
   arithmetic-mask analogue does.
3. Add a Hamming-distance leakage component (register transitions), which is
   what real power/EM traces actually reveal.

Any of these would move the design out of the current IT-degenerate regime.

## Files (scratch — not committed)

```
gen.py                deterministic generator; SEED, SIGMA args
solve_1st.py          first-order baseline
solve_nobp.py         2nd-order combine, no propagation
solve_bp.py           JT beam-MAP oracle (exact modulo BEAM=2000)
spike.py              multi-seed multi-sigma harness with determinism check
trace.npy             latest generated trace
expected_s.txt        reviewer-only ground truth
layout_truth.json     reviewer-only NTT graph + POI map + params
gen_meta.txt          seed / sigma / sha256(trace.npy)
spike_final.log       full sweep output (source of the tables above)
```
