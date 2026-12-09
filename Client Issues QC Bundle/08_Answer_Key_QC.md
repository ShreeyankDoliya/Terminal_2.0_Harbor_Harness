# Gate 08 - Answer key QC

Review `instruction.md`, `task.toml`, `environment/Dockerfile`, `environment/` data directories, `tests/test_output.py`, `tests/judge.toml`, `solution/solve.py`, `solution/solve.sh`, and `solution/TRUTH.md`. This gate closes client Items under CL-7 (referenced inputs exist at the stage and in the corpus where they are needed), CL-10 (trace each expected answer to visible inputs and a valid derivation), and CL-17 (independently recompute the answer key, including units, precedence, and rounding). The checker is `item8_qc.py`; use `run_qc.py item8_qc.py <bundle>` to lead this review. Treat every finding as a review lead: open the referenced file at the quoted line, confirm the shipping image and the solution evidence, and record quoted content as the determination.

## Grounding rule

The task is scorable only when the agent can read the inputs its answer depends on and when its answer traces to a derivation under the stated contract. Paths named by the instruction and by positive judge criteria must live in the shipping image, or be covered by a declared artifact, or appear under a shipped input mount; a path under an input mount that no COPY/ADD step provides is a missing input, and a path neither shipped nor covered by any mount is simply absent. Held-out inputs may extend the task only when the instruction discloses that other runs will see them.

The reference implementation must not read its own answer out of a private file nor pull data from `/tests` or `/logs/verifier`. The solution's role is to compute from agent-visible inputs; anything else is an answer key leak. Numeric figures the judge enforces must appear in `solution/TRUTH.md` with units, precedence, and rounding stated, or CL-17 cannot be verified.

## Referenced inputs

- **I8-1 Shipped paths grounded:** Every `/app/...` path in `instruction.md` (regex `/app/[A-Za-z0-9._/-]+`) and in the description of a positive judge criterion must resolve inside the shipping image or be a declared `task.artifacts` entry. Glob-like patterns containing `*?[{<` are skipped. A path for which `ShippedImage.contains(path)` is `False` (covered by a COPY root but missing) is a FAIL under CL-7; a path that is `None` (uncovered) is a FAIL when it sits under an input mount such as `/app/data`, because the agent reads from that mount at run time. A positive criterion that names `instruction.md` itself is a FAIL unless the Dockerfile ships `instruction.md` into the image.

## Held-out data

- **I8-2 Held-out inputs disclosed:** A positive test or test helper that names held-out, hidden, unseen, or fresh extracts/inputs/corpora/cases/sets/estates/seasons/data/runs/phases/folders/dirs/fixtures/trees (regex `HELDOUT` on the raw test source, not normalised) is a FAIL under CL-7 and CL-10 unless the instruction announces that the program will later run on other inputs in the same layout (regex `HELDOUT_DISCLOSURE` on the raw instruction). When the instruction does disclose it, raise a WARN so the reviewer confirms the held-out run is coverage, not an answer leak; see 053293ae where bits 4 and 64 of the mode-bit mapping cost about 0.21 even with the shipped digests matching.

## Solution privacy

- **I8-3 Reference cannot read secrets:** `solution/solve.py` string constants are FAIL when they start with `/solution` and the basename does not end in `.py` or `.sh`, when they start with `/tests`, when they start with `/logs/verifier`, or when the basename is `TRUTH.md`. The same holds for `solution/solve.sh` strings that start with `/solution` whose basename is not a `.py` or `.sh` file. The reference is a derivation, not a lookup; CL-8 bars it from loading the answer key. Extra files in `solution/` beyond `solve.py`, `solve.sh`, `TRUTH.md`, and `requirements.toml` draw a WARN so the reviewer confirms they are not shadow answer sources.

## Figures in TRUTH.md

- **I8-4 Numeric figures recomputed:** Every numeric figure a positive judge criterion enforces - integers with four or more digits, or any decimal (`\b\d{4,}\b|\b\d+\.\d+\b`) - must appear in `solution/TRUTH.md` either verbatim or with commas removed. A missing figure draws a WARN under CL-17, and a bundle without `solution/TRUTH.md` draws a WARN because CL-17's recomputation step cannot be documented at all.

## Window-row integrity

- **I8-5 CSV window rows not inverted:** every `*.csv` under `environment/data/` is parsed row by row. The checker inspects column pairs matching `valid_from/valid_to`, `effective_from/effective_to`, `start_date/end_date`, `start/end`, `from_date/to_date`, `from/to`, `begin/end`, `begin_date/end_date`, `active_from/active_to`, `open/close`, and `opens/closes`, and FAILs every row where the `from` cell parses to a value greater than the `to` cell. Comparison is numeric when both cells parse as floats and falls back to a lexicographic compare that keeps ISO-8601 safe. An inverted window ships a row that the gold derivation may land on but which a linear or bisect scan will skip or hit in the wrong order, so the two oracles can disagree on edge cases. Client case `7c2e77a1` shipped `environment/data/rate_families.csv` with inverted `valid_from`/`valid_to` rows for `FM0089`, `FM0160`, `FM0302`, and `FM0373`; the gold `solve.py` used `bisect` and silently landed on the inverted row, while the test oracle's linear scan skipped it.

## Two-oracle disagreement

- **I8-6 Single oracle per decision:** parse `solution/solve.py` into an AST and compare its function table to the test's. The checker flags when both files define a function under the `_ORACLE_PREFIXES` set (`_window_`, `_pick_`, `_lookup_`, `_find_`, `_match_`, `_select_`, `_choose_`, `_resolve_`) and when at least one of those bodies contains an `_ORACLE_SIGNALS` name (`bisect`, `bisect_left`, `bisect_right`, `insort`, `searchsorted`) while the other walks the table in linear order. Two implementations of the same selection decision cannot agree on edge cases such as inverted or tied windows, so the reviewer picks one implementation and reuses it across both channels. Client case `7c2e77a1` shipped a gold `_window_value` that called `bisect` while the test's own `_pick` scanned the table linearly; the two oracles then disagreed on the inverted rows surfaced by I8-5.

## Checklist

- [ ] I8-1 Every `/app/...` path in the instruction and in positive criteria is shipped, declared as an artifact, or under an input mount that a COPY/ADD step fills.
- [ ] I8-1 No positive criterion depends on reading `instruction.md` unless the Dockerfile ships it.
- [ ] I8-2 Held-out references in the tests are disclosed by the instruction, and the disclosed WARN has been reviewed for coverage.
- [ ] I8-3 The reference solution does not read `/solution` material (other than its own code) or anything under `/tests` or `/logs/verifier`, and does not load `TRUTH.md`.
- [ ] I8-3 Any file in `solution/` beyond `solve.py`, `solve.sh`, `TRUTH.md`, and `requirements.toml` has been reviewed as derivation code, not as a shadow answer source.
- [ ] I8-4 Every numeric figure a positive criterion enforces appears in `TRUTH.md` with units, precedence, and rounding stated, and a recomputation has been recorded.
- [ ] I8-5 Every CSV under `environment/data/` has every `from`/`to` column pair non-inverted; rows where the from-value exceeds the to-value are fixed before release.
- [ ] I8-6 The gold solution and the test grader call the same lookup or selection helper (or recompute from the same primitive); a `bisect`-based solver and a linear-scan grader never ship together.

Report established mismatches as defects and missing evidence as unverified or blocking. Use the [Final_checklist.md](Final_checklist.md) verdict model. Do not accept an invisible path or an unrecomputed figure because the judge happens to pass on the shipped solution; confirm the agent can see every input and that each graded figure traces to `TRUTH.md`.
