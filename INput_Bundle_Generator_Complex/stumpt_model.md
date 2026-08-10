Project Dynamo - How to stump the model
A short training + check on how to author Terminal-Bench tasks that a frontier model actually fails (avg@8 ≤ 0.5). Read each panel, then answer. Plan for ~25 minutes.

The bar, and the one idea
The bar: every task must reach avg@8 ≤ 0.5.
Run Opus 4.8 or GPT-5.4 eight times with Terminus-2. The model must fail at least 4 of the 8 attempts. A task it solves 5/8 times is rejected as too easy — no matter how polished.

The single most important idea, drawn from every Dynamo task that cleared the bar: a hard task does not depend on the model not knowing something. It depends on the model being confidently wrong — running the obvious solution, getting output that looks right, and committing to it. Frontier models have read every textbook, CVE, and blog. If a human specialist could name the trick from your description, the model already knows it too. Obscurity is not difficulty.

Quick test before you build: read your proposal. If a senior engineer in that domain could say “oh, that’s the <X> bug/attack” in one sentence, the model can too — and will fix it. Back to the drawing board.

The five core strategies
Five ways to make the model confidently wrong.
Each strategy is distilled from a delivered Dynamo task that measured avg@8 ≤ 0.5. The green line names the real task it came from.

1. Silent trap — the obvious solution runs clean and is wrong
The naive approach completes without error and produces believable output; the only way to know it is wrong is to understand what the output should mean. Avoid bugs that throw — a model fixes anything that throws.

Delivered — silent-feature-bugs: two refactor-introduced bugs (timezone-agnostic windowing and pre-split target-encoding leakage), invisible at runtime, that must be fixed together because their effects interact. The pipeline emits a plausible feature matrix either way.

2. Test the cases the instructions define but the samples never show
Ship samples / a runbook / a spec that the naive reading reproduces perfectly, then grade on cases that a faithful reading of the instructions still fully determines but the samples never exemplify. The model calibrates to the visible examples and under-generalizes — committing to a confident answer the instructions, read carefully, contradict. The point is not to mislead: the instructions never lie and every graded case must be unambiguously derivable from them (instruction author and verifier must agree on the expected output). You simply decline to hand the model an example of every case.

Delivered — gnss-log-decode: the instructions call for decoding all constellations and leap-second eras the format supports, but the shipped samples contain only GPS fixes in one era; the graded captures add BeiDou (different epoch and offset) and other eras. A solution that merely reproduces every visible sample under-generalizes and is wrong on the hidden-but-specified constellations — and the binary prints only raw fields, so there is no oracle to self-check. (preprocessing-recovery does the same with a schema doc that fully defines every column but only illustrates a subset.)

3. Remove the model’s ability to self-verify
If the environment holds an oracle — a reference binary that prints the answer, a doc that states the rule, a way to check work — the model uses it. Take it away (this is also an anti-cheat requirement).

Delivered — tokenizer-recovery: correct token IDs depend on hidden subsets (no-marker vocab entries, an alternate Unicode normalization, multi-piece segmentation, special-token framing) scattered through 205 inputs. Nothing flags which inputs are affected; the shipped encoder reproduces the naive output — the trap.

4. Compound several corrections that must compose in order
One trap is often guessable. Several independent corrections that overlap on the same records — where fixing some but not all still fails — push the pass rate down hard.

Delivered — slo-breach-recovery: five mixed encodings in one metric dump (millisecond vs second timestamps, cumulative counters, counter resets, per-second rates, failed-scrape sentinels). They overlap (a series can be both millisecond-stamped and cumulative); handling only some still produces wrong counts.

5. Grade exactly, so plausible-but-wrong fails
Loose tolerances let a near-miss pass. Define the tolerance from the context of the problem itself, and require that every valid interpretation of the instructions falls inside it. The trick: some methods appear to follow the instructions but violate an explicit or implicit requirement — those must land outside the band. Use exact match for discrete output; for numbers, set the band wide enough to admit every genuinely-compliant method yet tight enough that any requirement-violating method falls outside it — and justify the band from the problem.

Delivered — migrate-colorkit: the naive sRGB port looks like it follows the spec but violates the gamma requirement and lands ~0.15 off in luminance; the tolerance is 0.02 — wide enough that every correct decode passes, far tighter than the gamma mistake, so the requirement-violating method fails every tile.

The #1 trap: the named gotcha
If a specialist can name the bug, so can the model.
The most common reason a polished proposal comes back too easy: the trap is a recognizable, nameable concept the model has read about. It identifies it on sight and applies the standard fix. The difficulty lived in your description, not in the model’s blind spot. Worked example, from a real in-flight proposal:

Before: “Find and fix an account service that de-duplicates usernames with one Unicode normalization form (NFC) but resolves identities with another (NFKC), allowing an impersonation collision.”

Why the model wins: this is a famous named bug class (the public music-streaming account-takeover). The model spots the normalization-form mismatch instantly and applies the one-line fix. Hard to name, trivial to fix.

Harden it: stop asking the model to FIND a nameable bug. Give a service that looks correct and a seed set of identifiers that all resolve correctly under the naive rule; grade on hidden confusable pairs from scripts the seed never shows, where the correct identity model must be applied to unseen input. Remove the word “normalization” entirely; make the collision observable only through downstream behavior, and grade exact resolution outcomes across many hidden pairs.

The same tell recurs across in-flight proposals — each a named recipe the model executes on sight:

ECDSA biased-nonce key recovery — the textbook Hidden Number Problem solved by LLL lattice reduction (Minerva / LadderLeak). The model builds the lattice and calls a CAS. (Received in near-duplicate — a diversity problem too.)
Async CDC-FIFO repair — the canonical fix is Gray-code pointers through a two-flop synchronizer, exactly what every model has seen; the proposal even names metastability as the pitfall.
Quartic-oscillator eigenvalue — shooting + Numerov is standard computational physics the model runs fluently; “hard for a human specialist” is not “hard for the model.”

More ways to stump the model
The category taxonomy describes a task's DOMAIN, not its difficulty.
Difficulty is an orthogonal, structural property — the spec’s category/subcategory list says nothing about it. Beyond the core five, these levers each target a documented frontier-model weakness. Each line below is weakness → real example → how to use it.

A. No single wrong line (emergent / cross-component / timing)
Models find a faulty line; they struggle when no file is wrong and the defect lives only in the interaction. Example: an in-flight work-queue task where a stale lease completion recycles a token already reissued to another record — no exception, no error counter, every component locally correct. Use it: design emergent defects (concurrency, event ordering, recycled-resource aliasing); seed the trace so the outcome is deterministic to grade.

B. Bug-for-bug preservation (the helpfulness trap)
Models are trained to improve; tell them to preserve an exact quirk and the instinct to “fix” it breaks the requirement. Example: the in-flight Fortran→Rust port must reproduce the original’s exact behavior (persistent SAVE state, integer division from implicit typing, bit-aliasing), not the clean modern equivalent. Use it: require exact reproduction of legacy behavior, warts included, graded against the legacy output.

C. Minimal-diff / “nothing to change here”
Models over-edit and trip hidden invariants. Example: the correct fix is one line (or a single config value) and a hidden regression suite checks all the untouched behavior. Use it: make the correct change tiny or absent, and grade the whole surface — include a path where the right answer is “no change needed.”

D. Spec-by-environment (underspecified on purpose)
Models lean on the prompt; put the real contract in an opaque artifact they must reverse-engineer. Example: gnss-log-decode and the in-flight firmware-TLV audit — the record layout, vendor CRC parameters, and time conventions are recovered from a stripped binary or a worked example, never read from the prompt. Use it: keep the prompt about WHAT, never HOW.

E. Defeat the iterate-test-fix loop
Agents converge by chasing a failing signal; remove it and the loop can’t self-correct. Example: the naive solution produces no error and no visible failing test (the real check is hidden), so the agent’s run-test-fix cycle ends “successfully” on a wrong answer. Use it: ensure nothing in the environment tells the agent it is wrong; pair with the silent trap and a hidden verifier.

Two more places to look
Underused high-yield subcategories already in the taxonomy: concurrency & synchronization debugging, reverse engineering, compilers/interpreters.
Weak-spots with no taxonomy home: time / timezone / calendar & leap-second arithmetic (the mechanism behind gnss-log-decode), and stateful protocol / handshake correctness.
In-flight proposals that already get it right
Silent trap: a work-queue dispatcher whose token-aliasing loss appears only under a specific interleaving — no error path.
Under-exposed cases: an HTTP edge-cache proxy that returns valid-looking but stale/cross-user responses; the hidden verifier rebuilds the expected transcript and the seed trace under-exposes the instruction-defined cases.
Obscure-and-exact: a vertically-integrated cannabis-tax computation hinging on a narrow tax-court doctrine, graded to the exact dollar.
Self-check before you build: would a frontier model run the obvious thing, see plausible output, and commit to a wrong answer with no way to notice? If yes, it clears the bar.

Fair vs unfair
Hard must also be FAIR. A correct, fully-compliant solution must pass.
Two of the strategies have a sharp fairness edge. Cross it and you ship an unsolvable task, not a hard one.

Hidden cases (Strategy 2): fair edge cases vs unfair surprise requirements
The rule: every graded case must be unambiguously determined by the instruction. You may decline to show an example of every case, but you may not grade behavior the prompt doesn’t specify or contradicts.

FAIR: the prompt says “decode every record type / constellation the format supports” and the sample only shows one — grading the others is fair, because a careful reading already requires them (gnss-log-decode).
UNFAIR: the prompt says “produce the report for the provided log” (or “the solution must be valid for the given data”) and the verifier then grades a different log. The shown solution was compliant; the hidden data is a surprise requirement.
UNFAIR: the verifier checks a column / field / behavior the instruction never mentions.
Fix for the unfair version: state the generality in the prompt (“must handle all X the format allows”) so the hidden cases become instruction-defined — then they’re fair.

Exact grading (Strategy 5): when strict precision is fair
Different valid methods, libraries, approximations, and rounding choices land on slightly different numbers — and you deliberately don’t reveal the method. So the band must admit every valid interpretation.

FAIR exact / very tight: discrete outputs — integer counts, class IDs, exact-dollar amounts, decisions (slo-breach-recovery’s integer breach counts); or a precision the prompt explicitly states (“round to 4 decimals”); or a band calibrated so every valid method passes while a requirement-violating method fails (migrate-colorkit’s 0.02).
UNFAIR: a float with no stated precision graded to 1e-9, so a different-but-valid numerical method / library / rounding fails. If you didn’t justify the precision in the prompt and didn’t calibrate against valid alternatives, leave numerical room.
One-line test: could a careful engineer who follows your instruction exactly still fail your verifier? If yes, it’s unfair — fix the prompt or the band, not the difficulty.
