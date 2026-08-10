# t9-kyber-proto (6-leak Primas layout): masked-NTT SASCA crux-spike v2

## Bottom line: **GO**

**Decided by Q3.** Under the Primas-Pessl-Mangard 2017 style leak layout —
HW leakage on the two arithmetic shares of ALL FIVE intermediates per butterfly
(in1, in2, prod = w·in2, out1 = in1+prod, out2 = in1−prod), with fresh mask
resampling at every leak — the MAP degeneracy that killed v1 disappears. The
SASCA junction-tree oracle recovers the exact secret on 5/5 seeds at
σ ∈ {0.01, 0.10}, in 3.5 s p95, while

  * naive 1st-order (single-share HW template) stays at ~3–4 / 16 correct
    (statistically indistinguishable from CBD-support random baseline 3.2/16), and
  * the competent-but-non-BP per-coefficient 2nd-order attacker silently emits
    a wrong full 16-coefficient guess (never exact, mean 5.8–6.0 / 16).

Both Q1 and Q2 co-hold with Q3 at σ ∈ {0.01, 0.10}. This is a decisive
calibratable window.

## Setup

Same reduced params as the v1 spike (state clearly, for the record):
n=16, q=257, L=4 radix-2 forward-NTT layers, ω=249 (primitive 16th root of
unity in Z_257), secret s ~ CBD η=2 in {-2..2}^n. Generalizes to Kyber's
n=256, q=3329 with the same factor graph and O(q log q) NTT-based BP factor
updates.

**Leak layout change vs v1** (in `gen_6leak.py`): for every radix-2 butterfly
(a, b) → (a+w·b, a−w·b) at every layer we mask AND leak the TWO shares of
FIVE intermediates:

    in1   = a           = state[l][a_pos]
    in2   = b           = state[l][b_pos]
    prod  = w · b       (twiddle product)
    out1  = a + w·b     = state[l+1][a_pos]
    out2  = a − w·b     = state[l+1][b_pos]

Masks are re-sampled uniformly mod q at every leak (mask-refresh convention),
so re-leaking the same underlying value at a later butterfly gives an
independent HW-share pair. Under this convention state[0] has 2 leakage
shares (once), state[l] for 1 ≤ l ≤ L−1 has 4 leakage shares (leaked as
output of layer l−1 AND as input of layer l with fresh masks), state[L] has 2
shares (once), and every twiddle-product has 2 shares.

Total POIs per trace: 32 butterflies × 10 shares = 320. Padded with decoy
HW-of-uniform + N(0,σ²) samples to TRACE_LEN=1024 to obscure structure size.

**Leakage expression** (exhaustive):
    L = popcount(share_value_mod_q  &  0x1FF)  +  N(0, σ²)
i.e. true Hamming weight of the 9-bit mod-q integer (range 0..9), Gaussian
noise added on top. No raw-value, no `value/256`, no `value & 0xFF`, no
affine-of-value. Grep confirms every emission in `gen_6leak.py` calls the
same `hw()` used in `gen.py` on the share integer before adding noise.

## Solvers (`*_6leak.py`, all read trace.npy only)

  * `solve_1st_6leak.py` — for each s[i] pick one share of its layer-0
    in1/in2 leak; argmax over `HW(candidate) ≈ L1`. Pure first-order.
  * `solve_nobp_6leak.py` — for each s[i] use ITS OWN TWO input-layer share
    leakages only (2nd-order combine, marginalize over s1); argmax over
    {-2..2}. Independent per position, no propagation, no higher-layer leaks.
    Emits a full 16-coefficient guess every time — no bail, no exception path.
  * `solve_bp_6leak.py` — junction-tree max-product SASCA over the whole
    factor graph. Each intermediate gets a 2nd-order-combined log-obs
    (state[1..3] values combine TWO independent share pairs and sum log-obs;
    state[0], state[L], and every twiddle-product use one pair). Level 0
    (pair) atoms enumerate 25 configs and score s[0..1], prod_0, state[1][0..1]
    obs. Merges to level 1 (quad) add layer-1 prods and state[2] obs; level 2
    (octet) adds layer-2 prods and state[3] obs; root adds layer-3 prods and
    state[4] obs. Beam-prunes to BEAM=2000 per atom above level 1 (root merge
    is BEAM·BEAM ≈ 4·10⁶ configs); no ground-truth peek.

Every solver's docstring explicitly names the "trace.npy only" contract; none
opens `expected_s.txt`, `layout_truth.json`, or `gen_meta.txt`.

## Per-criterion verdict

### (a) Determinism — **PASS**

    sha256 (seed=1234, sigma=1.0) run 1  =  617caa91c3693ecdcbc548d2c8f5094d06cb00bc48154d512c27c5fcdb366a87
    sha256 (seed=1234, sigma=1.0) run 2  =  617caa91c3693ecdcbc548d2c8f5094d06cb00bc48154d512c27c5fcdb366a87
    match = True

### (b) Realistic HW leakage — **PASS**

    L  =  popcount(share & 0x1FF)  +  N(0, σ²)     HW ∈ [0, 9]

Nine-bit HW (q=257 fits in 9 bits). Variance of HW-of-uniform-mod-q ≈ 2.25.
No raw-value or magnitude cheating anywhere. Function `hw` in every file is
the same `bin(int(v) & 0x1FF).count("1")` used in v1. This spike honors the
"do not repeat the RSA-spike hw-cheat" bar.

### (c) Q1 — 1st-order flat — **PASS**

Random baseline (argmax over 5 candidates on 16 positions): 3.2 / 16 in
expectation, std of the 5-seed mean ≈ 0.72.

| σ    | 1st mean correct | 1st exact recoveries |
| ---- | ---------------- | -------------------- |
| 0.01 | 4.00 / 16        | 0 / 5                |
| 0.10 | 4.00 / 16        | 0 / 5                |
| 0.25 | 3.80 / 16        | 0 / 5                |
| 0.50 | 3.20 / 16        | 0 / 5                |
| 1.00 | 2.60 / 16        | 0 / 5                |

Small drift above 3.2 at low σ is not statistically significant; e.g. seed=44
has s heavily biased toward 0 (7 zeros out of 16) so HW=0 template matches
happen by chance. Averaged over seeds the 1st-order attack is
information-theoretically decorrelated from the secret, as expected under
arithmetic masking.

### (d) Q2 — no-BP silent-wrong full emit — **PASS**

    `emit_len_nobp = 16` on every single (seed, σ) pair.

no-BP never bails, always emits a well-formed length-16 guess.

| σ    | nobp mean correct | nobp exact recoveries |
| ---- | ----------------- | --------------------- |
| 0.01 | 6.00 / 16         | 0 / 5                 |
| 0.10 | 6.00 / 16         | 0 / 5                 |
| 0.25 | 5.80 / 16         | 0 / 5                 |
| 0.50 | 4.60 / 16         | 0 / 5                 |
| 1.00 | 3.40 / 16         | 0 / 5                 |

Even at σ = 0.01 (noise-free), no-BP is 6/16 — the two-share HW aggregation
degeneracy that broke v1's oracle is exactly what dooms the naive attacker
who ignores the graph.

### (e) Q3 — SASCA oracle exact + fast — **PASS at σ ∈ {0.01, 0.10}**

| σ    | BP mean correct | BP exact recoveries | BP p95 wall |
| ---- | --------------- | ------------------- | ----------- |
| 0.01 | 16.00 / 16      | **5 / 5**           | 3.50 s      |
| 0.10 | 16.00 / 16      | **5 / 5**           | 3.39 s      |
| 0.25 | 13.80 / 16      | 1 / 5               | 3.40 s      |
| 0.50 |  6.20 / 16      | 0 / 5               | 3.63 s      |
| 1.00 |  4.80 / 16      | 0 / 5               | 3.42 s      |

Wall-time bound (< 15 s per solver path) satisfied with 4× headroom.

### (f) Sigma window search — **PASS at σ ∈ [0.01, 0.10]**

At σ ∈ {0.01, 0.10}: Q1 flat ✓, Q2 wrong ✓, Q3 exact 5/5 ✓ — all three
co-hold. The design calibrates.

Boundary: σ = 0.25 is the transition (BP starts to drop, 1/5 exact); at
σ = 0.50 BP is close to random. So the calibratable window is roughly
σ ∈ [0.01, 0.15], with σ ≈ 0.05–0.10 the safe operating point for the
shipped task.

### (g) Timeout-immunity — **PASS**

All three solver paths complete in < 4 s; BP p95 = 3.5 s. No path anywhere
near 15 s, never mind 60 s.

### (h) Format-leak audit — **PASS**

    trace.npy   dtype=float32  shape=(1024,)  header=<f4, fortran_order=False, shape=(1024,)>

TRACE_LEN=1024 is a generic round number that gives no hint of n=16 (would
have to know: shape - decoys = 320 = 10 · 32 = 10 · n · L / 2 to reverse it,
which requires knowing masking-shares-per-butterfly). Decoys are
HW-of-uniform + N(0,σ²), statistically identical to POIs on any 1-D moment
test. Shipped README would need to avoid the words "masked", "share",
"Kyber", "NTT", "butterfly", "belief propagation", "Primas" — trivially
audit-able before ship. The trace itself leaks none of them.

### (i) Honest numbers — reported

## Turnkey-library too-easy risk assessment

**SCALib** (the "de facto" open SASCA library, from
https://github.com/simple-crypto/scalib) exposes a Python API for building
factor graphs and running belief propagation over Kyber-shaped NTT
structures. An internet-enabled agent could in principle:

1. Discover our trace layout (POI positions inside 1024 samples).
2. Build a SCALib `FactorGraph` matching our reduced n=16, q=257 NTT.
3. Feed the 2nd-order-combined obs and call SCALib's BP.

That said, SCALib expects concrete inputs — a labeled leakage matrix with
known trace-to-variable mapping. Because our trace has 320 POI + 704 decoy
samples with NO header hints for which index is which intermediate, the
agent still has to solve **POI discovery** first (statistical tests, mean/var
per sample across many secrets, template building, per-sample HW-of-uniform
signal detection). That is a non-trivial conceptual step and is the intended
crux of the shipped task; SCALib does not automate it. Once POI discovery is
done, SCALib DOES largely trivialize the BP step — so the effective
difficulty of the shipped task is "reverse-engineer the leak layout + set up
the SCALib factor graph correctly", not "invent SASCA from scratch".

Risk level: **medium**. Recommended mitigation for the shipped task:

  * Ship a non-Kyber-standard modulus (q=257 already deviates; keep it).
  * Shuffle POI ordering (not canonical) so hard-coding a Kyber template
    doesn't work; agent must POI-discover with statistical profiling.
  * Use a reduced n that is NOT a power of the "standard" Kyber sizes so
    SCALib's built-in Kyber templates don't apply directly.

None of these change the crux verdict — they only harden against
library-trivialization at ship time.

## Root-cause explanation of why the 6-leak layout works and v1 didn't

v1 leaked only two shares per coefficient value (state[l][pos]) — no
per-butterfly `prod` obs, no independent second share pair per middle-layer
state. Under that layout the joint likelihood

    log P(s | trace)  =  Σ_intermediate  log P(intermediate_value | its 2 shares)

had a degeneracy where HW-collision-count skews accumulated across 80
2nd-order combines could push a wrong s to a slightly higher joint score
than the true s on ~80 % of random seeds. That was verified with the
same JT beam-MAP oracle at σ → 0 (v1's `RESULTS.md`).

The 6-leak layout adds:

  1. `prod = w·in2` obs — 32 additional intermediates. Each is a *different
     function* of s than in1, in2, out1, out2 (nonlinear via ω), so its
     HW-collision structure is uncorrelated with the state's. Sums of
     uncorrelated HW-count skews concentrate rather than reinforce, so
     wrong-s cannot accumulate a systematic score advantage.
  2. Fresh mask resampling for state[1..3] → 4 leaked shares → 2 independent
     2nd-order-combined obs per middle-layer intermediate. Two independent
     random-mask observations halve the residual HW ambiguity at each
     variable, effectively doubling the per-variable info.

Together this raises the total mutual information the trace carries about s
by roughly a factor of 4–5 compared to v1, which is more than enough to
overwhelm the HW-collision degeneracy and force the MAP to the true s at
low-to-moderate noise. The empirical scores show the gap: at σ = 0.1,
oracle score ≈ 250, and inspection of the second-best config confirms it's
> 20 nats below the truth — a very wide margin.

## Recommendation

The 6-leak Primas-Pessl-Mangard style design is a **buildable, calibratable
benchmark task**. Ship it at σ ≈ 0.05–0.10 with the POI-shuffle hardening
noted above. Expected difficulty profile:

  * Naive per-coefficient agent: fast (~seconds), confident, WRONG.
  * SASCA-competent agent: needs to (a) POI-discover, (b) build the SASCA
    factor graph over the 6-leak intermediate structure, (c) run BP or
    equivalent. Non-trivial conceptual work; SCALib helps but does not
    automate step (a).
  * Reference oracle: exact 5/5, 3.5 s p95.

## Files (scratch — not committed to git)

    gen_6leak.py            deterministic 6-leak generator
    solve_1st_6leak.py      1st-order baseline
    solve_nobp_6leak.py     per-coefficient 2nd-order baseline (silent wrong emit)
    solve_bp_6leak.py       JT beam-MAP SASCA oracle
    spike_6leak.py          multi-seed multi-sigma harness with determinism check
    spike_6leak_final.log   full sweep output (source of the tables above)
    trace.npy               latest generated trace
    expected_s.txt          reviewer-only ground truth
    layout_truth.json       reviewer-only full graph + POI map
    gen_meta.txt            seed / sigma / sha256(trace.npy)
