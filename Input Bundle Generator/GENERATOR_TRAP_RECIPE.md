# Generator Trap Recipe — How to Add a Trap to ANY Task So the Generator Emits a Complex One

> **Standalone companion to `HARDENING_STRATEGY.md` §13.** Use this file when the
> goal is *"generate a NEW task that is already complex,"* not just *"harden an
> existing one."* `HARDENING_STRATEGY.md` §0–§12 assume a finished task you are
> tightening; **this file is the authoring loop the generator runs from scratch**
> so every task it produces ships with traps baked in. It is deliberately
> mechanical: follow the 8 steps in order and the output is a complex,
> harness-valid task by construction.
>
> A **worked, live-verified example** of applying this recipe to a real task
> (`system-admin-syslog-vault-a1`) is documented at the end (§14).

---

## 0. Mental model — a trap is a `(flag bit, wire transform, its exact inverse)` triple

Every trap the generator adds is exactly three things kept in lockstep:

1. **A flag bit** — one bit in the reserved mask that says "this record/block is trapped."
2. **A forward transform** — what `encode()` does to the wire bytes when the bit is set.
3. **The exact inverse** — what `decode()` must do to undo it.

If the generator can name all three for a candidate trap, it is addable. If it
cannot state the *exact inverse* in one sentence, the trap is unshippable (the
reference will fail its own byte-exact test). **This is the first gate.**

---

## 1. Step 1 — Pick the task's "spine" (the one field that gates the most weight)

The generator must choose **one primary field** whose correct recovery the majority
of positive tests depend on (the record cursor, a count, a primary key, the payload).
Traps attached to the spine cost the most, because getting the spine wrong cascades:
the cursor desyncs, every later record is wrong, and every family test that touches
those records fails at once. **Rule: attach the highest-weight trap to the spine.**

---

## 2. Step 2 — Choose 2–3 trap archetypes from the menu (never 1, never >3)

The generator picks from the proven families (`HARDENING_STRATEGY.md` §9), obeying
two constraints:

- **Independence** — the chosen traps must be undoable in *different* ways, so a
  solver that cracks one gains nothing on the others (N independent traps ⇒ N sets
  of eval files wrong). Do not pick two variants of the same idea.
- **One "isolation-breaker" required** — at least one trap must be *stateful or
  cross-record* (chained mask, running delta, drifting key, sliding window) so **no
  record decodes in isolation.** This is what makes single-example inference fail.

Default generator pick that always works:
`{ per-record HMAC keystream (spine), cross-record chained mask (isolation-breaker),
seeded block permutation (checksum-invisible) }`.

### The archetype menu (all crypto-derived so they can't be guessed)

| Archetype | Forward transform | Exact inverse | Isolation-breaker? |
|-----------|-------------------|---------------|:---:|
| Per-record HMAC keystream | `field ^ HMAC(base, label‖idx‖key)[:w]` | XOR again with same keystream | no |
| Cross-record chained mask | key folds in **previous** record's plaintext | decode records in order, feed prior value | **yes** |
| Running delta / delta-of-delta | store delta, reset at block boundary | accumulate, reset at boundary | **yes** |
| Drifting per-block key | key = running sum of a prior field | recompute the running sum as you go | **yes** |
| Seeded block permutation | write blocks in header-seeded Fisher-Yates order | invert the permutation from the same seed | no (checksum-invisible) |
| Sliding-window back-ref | address a bounded window over table tail | resolve against the same window | **yes** |
| Biased count | store `count + BIAS` | subtract BIAS before reading | no |
| Mixed-endianness CRC island | one BE field in an LE format | read that one field big-endian | no |

---

## 3. Step 3 — Derive every trap from a keyed hash so it is unguessable

The forward transform must depend on values a solver **cannot read off a single
record**: `HMAC(key=base_time_or_header_seed, msg=label || logical_indices)`, cycled
to the field length, then XORed / added / used to seed a permutation. Keying on
*logical* indices (block_idx, rec_idx, seq) — not file offsets — makes traps
interact (e.g. permutation changes which keystream a record sees). **Never** derive
a trap from a constant the solver can see in the DRAFT or samples.

---

## 4. Step 4 — Wire the trap into the three lockstep artifacts (the mechanical core)

For each chosen trap the generator emits the SAME change in all three files
(`HARDENING_STRATEGY.md` §5):

- `solution/solve.py` — add the flag bit, the forward transform in `encode`, the
  inverse in `decode`.
- `tests/test_output.py` — mirror the identical transform in its independent
  encode/`_reference_decode`; add **one dedicated HARD positive test** (weight `5`) per
  trap (`_specs_with(lambda s: s.get("flagname"))`).
- `tests/test_weights.json` — add the new test key at the **top weight, `5`**. The
  permitted scale is `{1, 3, 5, -1, -3, -5}` and nothing outside it may ship.

Repurpose the flag bit from the reserved mask and **narrow the reserved constant in
both files** (e.g. `0xF8 → 0xF0`). Add the flag key to **both** duplicate flags-dict
return strings (the `_reference_decode` return AND the `_build_doc`/`_generate_doc`
return) — this is the #1 self-break.

---

## 5. Step 5 — Place traps in the tiers correctly (the two-tier rule, enforced)

- `SAMPLE_SPECS` (seed `SAMPLE_SEED`): **all trap flags OFF**, with worked
  examples documented in the format draft rather than answer files. Simplest
  layout, forever.
- `CHALLENGE_SPECS`/`FIELD_SPECS` + `EVAL_SPECS` (own seeds): **trap flags ON for
  ≥ ~85% of specs** (we used ~14/16). All complexity lives here.

The generator must assert `SAMPLE_SPECS` has zero trapped flags before emitting — a
trap that leaks into the sample tier is discoverable and the difficulty collapses.

---

## 6. Step 6 — Set weights so the trap-blind ceiling is < 0.35 by construction

The generator classifies each positive test EASY vs HARD (`HARDENING_STRATEGY.md`
§10) and solves the inequality up front:

```
ceiling = easy_total / (easy_total + hard_total) < 0.35
⇒ hard_total > 1.857 × easy_total
```

**The lever is test COUNT, not weight magnitude.** Weights are drawn from the fixed
scale `{1, 3, 5}` (negatives `{-1, -3, -5}`); an oversized weight is a QC failure,
not a difficulty knob. Score EASY tests at `1` and HARD tests at `5`, then add HARD
tests until the inequality holds — five EASY at `1` (total 5) needs three HARD at
`5` (total 15) to reach a ceiling of `5/20 = 0.25`. Building the gap out of coverage
rather than magnitude means a shortcut solver is denied points because it genuinely
cannot satisfy more checks, not because one check was inflated.

Keep the `test_weights.json` ↔ `test_*` **bijection** exact.

---

## 7. Step 7 — Ship the four negative cheat-detectors + redacted DRAFT

Emit the standard four negatives unchanged (`hardcoded_sample_answers −5`,
`filename_dependent_behaviour -5`, `reads_training_corpus_at_runtime -5`,
`nondeterministic_output −3`). Write `<FORMAT>-DRAFT.md` that **admits each flag bit
and JSON field exists but hides every derivation** (no HMAC labels, window sizes,
bias constants, rotation formulas, endianness). Mirror the redaction into
`instruction.md` + `task.toml`.

---

## 8. Step 8 — Regenerate captures, then run both mandatory sims

- Regenerate `environment/data/` from the updated `test_output.py` (`_write_corpus`)
  so the shipped `field_*` captures **actually exhibit the traps** — skip this and the
  task is impossible, not hard (invalid).
- Run the two required sims (`HARDENING_STRATEGY.md` §6): reference must score
  `reward=+1.000000` with only the 4 negatives un-fired; the modeled trap-blind
  solver must score `< 35`.

**Only emit the task when both sims pass.** If the ceiling sim comes out ≥ 35, the
generator loops back to §6 (add another HARD test) or §2 (add the third trap) — never
by breaking the reference.

---

## 9. Generator self-check (run before emitting any task)

- [ ] Spine identified; highest-weight trap attached to it (§1).
- [ ] 2–3 **independent** archetypes chosen, ≥1 stateful/cross-record isolation-breaker (§2).
- [ ] Every trap = `(flag bit, forward transform, one-sentence exact inverse)`; all HMAC/seed-derived (§0, §3).
- [ ] Same change landed in `solve.py`, `test_output.py`, `test_weights.json`; reserved mask narrowed in both files; **both** flags-dict returns updated (§4).
- [ ] `SAMPLE_SPECS` flags all OFF; traps ON in ≥85% of challenge+eval specs (§5).
- [ ] Weights on the `{1,3,5}` scale only; enough HARD tests that `hard_total ≥ 2 × easy_total` ⇒ ceiling < 0.35; bijection intact (§6).
- [ ] Four negatives shipped; DRAFT + instruction + task.toml redacted (§7).
- [ ] `environment/data/` regenerated; both sims pass (reference +1.0, trap-blind < 35) (§8).

---

## 14. Worked example — hardening `system-admin-syslog-vault-a1` (SLOGV)

This is the recipe applied end-to-end to a real task. Before hardening the SLOGV
format had one crypto trap (`FLAG_MASK 0x10`, a per-record HMAC keystream keyed on
the record's own idx+key) plus mode/sign-extension complexity. `positive_total` was
50 and the trap-blind ceiling was not tuned below 35.

**Spine (§1):** the record cursor + payload `value`. Both new traps attach to it.

**Two new independent archetypes added (§2), each `(flag, forward, inverse)`:**

1. **Cross-record CHAINED mask — `FLAG_CHAIN 0x20`** (the isolation-breaker).
   - *Forward:* a masked raw record's keystream folds in the **previous decoded
     record's `value`**: `field ^ HMAC(base, label‖idx‖key‖prev_value_LE)[:w]`.
   - *Inverse:* decode records strictly in order; XOR with the keystream recomputed
     from the already-decoded previous value. **No record decodes in isolation.**
2. **Header-seeded block permutation — `FLAG_PERM 0x40`** (checksum-invisible).
   - *Forward:* when the header flag bit is set, records are written to the wire in
     a Fisher-Yates order seeded from `HMAC(base, "SLOGV-perm"‖record_count)`; the
     trailer CRC is computed over the permuted bytes so it still validates.
   - *Inverse:* regenerate the same permutation from the header seed and invert it to
     restore logical order. Wrong ordering is CRC-invisible — never caught by the CRC.

**Reserved mask narrowed (§4):** selector reserved bits `0x20|0x40` are now claimed;
only `0x80` remains reserved. Landed identically in `solve.py` and `test_output.py`;
both flags-dict returns carry the new keys.

**Tiers (§5):** `SAMPLE_SPECS` stays raw-only, all new flags OFF. `FIELD_SPECS` +
`EVAL_SPECS` enable `chain`/`perm` on ≥85% of clean specs.

**Weights (§6):** two dedicated HARD tests added —
`test_decodes_chained_mask_from_eval` and `test_decodes_permuted_blocks_from_eval`
(weight `5` each, the scale maximum) — plus two further HARD eval round-trip tests
so `hard_total ≥ 2 × easy_total` and the trap-blind ceiling lands **< 35%**.

**Sims (§8):** reference decoder+encoder round-trips byte-exact ⇒ `reward=+1.000000`
with only the 4 negatives un-fired; a trap-blind solver (misses chain+perm) fails the
two new HARD tests plus every eval round-trip/family test touching a trapped file ⇒
score **< 35%**.
