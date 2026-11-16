# TRUTH.md - workbook-journal-replay-repair

## Defect

`/app/repo` is gridjournal 3.4.0 with 26 planted defects in four modules (33 hunks). Each one is either stated in the shipped specifications (`/app/ci/qg-214.md`, `qg-118.md`, `qg-090.md`, `qg-301.md`) or is a withheld fact that exactly one reading of `/app/ci/export` supports. Labels: (focal) a stated rule broken in code and active on the shipped export; (trap) a withheld fact or a latent stated rule; (drift) a regression the visible suite already reports in `/app/ci/failing_tests.log`.

| defect | label | file | where | rule source | wrong behaviour |
|---|---|---|---|---|---|
| P1_desk_codes | (trap) | parser.py | DESK_CODES | withheld W4: joined desk rows and receipt kind | desk codes 3 and 4 swapped, so column inserts replay as row deletes and the reverse |
| P2_mobile_base | (trap) | core.py | replay (base per build) | withheld W3: mobile base field per build against applied revisions | mobile base= read as the seen revision for every build; builds write the seen revision plus a per-build lead that the logged revisions settle (5.1: 0, 5.2: 1, 5.3: 2) |
| P3_node_skew | (trap) | core.py | settle_clocks (absent) | withheld W1 and W2: logged revision order and legacy base revisions against node stamps | node b and node c stamps read as sequencer instants; the offsets and one step per node must be settled per export |
| P5_window_end | (trap) | parser.py | resolve_person | withheld W5: directory windows are half-open | valid_to read as inclusive, so a session opened at a handover instant resolves to the previous holder |
| P6_plus_tag | (focal) | parser.py | normalize_principal | QG-301 People | email +tag kept, so tagged web sessions resolve to nobody and every op they send is denied |
| C1_content_refs | (focal) | core.py | transform | QG-214 Concurrent operations | a moved set op keeps the references its client wrote |
| C2_own_session | (focal) | core.py | replay | QG-214 Concurrent operations | ops are moved through structural ops of their own session |
| C3_range_shrink | (focal) | core.py | shift_span | QG-118 Structural edits | deleting a range's first or last row turns the range into #REF! |
| C4_insert_tie | (trap) | core.py | transform | QG-214 table, insert against insert | an insert at the same index as an earlier concurrent insert stays above it (latent) |
| C5_absolute_refs | (focal) | core.py | _rewrite_ref_text | QG-118 Structural edits | absolute parts of a reference do not move on structural edits |
| C6_name_shift | (focal) | core.py | apply | QG-118 Structural edits | names keep their range through structural edits |
| C7_name_case | (focal) | core.py, calc.py | apply, _references, Evaluator | QG-118 Addresses and names | names are case-sensitive, so rate and Rate are different names |
| C8_delete_overlap | (trap) | core.py | transform | QG-214 table, delete against delete | overlapping concurrent deletes are not reduced or absorbed (latent) |
| C9_delete_absorbs_insert | (trap) | core.py | transform | QG-214 table, delete against insert | a delete does not grow over rows inserted inside it (latent) |
| R3_as_of_edge | (focal) | core.py | sequence | QG-214 Ingest nodes and receipts | an op received exactly at as_of is dropped |
| K1_round_compat | (trap) | calc.py | Evaluator.call | QG-090 | compat 2 books round ties away from zero instead of to even (latent) |
| K2_rect_order | (trap) | calc.py | Evaluator.keys_in | QG-118 Functions | the first error of a range is taken column by column (latent) |
| K3_cycle_spread | (focal) | calc.py | Evaluator.run | QG-118 Cycles | every cell that statically reaches a cycle gets #CYCLE! |
| K4_text_case | (focal) | calc.py | Evaluator.compare | QG-118 Evaluation | text comparison is case-sensitive |
| L5_empty_minmax | (trap) | calc.py | Evaluator.call | QG-118 Functions | MIN and MAX of no numbers give #VALUE! instead of 0 (latent) |
| K6_if_text | (trap) | calc.py | Evaluator.call | QG-118 Functions | IF treats a text condition as true instead of #VALUE! (latent) |
| K7_empty_result | (focal) | calc.py | Evaluator._compute | QG-118 Evaluation | a formula whose result is empty is reported empty instead of 0 |
| V1_row_marker | (drift) | parser.py | TOKEN_RE | QG-118 Addresses; visible test | A$1 does not tokenize, so every such formula is #VALUE! |
| V2_count_text | (drift) | calc.py | Evaluator.call | QG-118 Functions; visible test | COUNT counts text cells |
| V3_render | (drift) | calc.py | render_number | QG-301 Conventions; visible test | numbers written through float |
| V4_book_order | (drift) | report.py | build | QG-301 Conventions; visible test | books listed by title instead of id |

Two defects leave the visible suite green while changing every shipped output (P3, C2), and only the four (drift) items turn a visible test red. Seven stated rules (C4, C8, C9, K1, K2, L5, K6) never fire on the shipped export and fire on every unseen export.

## Load-bearing work

Five facts are written nowhere; each is fixed by overlapping evidence in the export and every alternative reading contradicts a stated rule.

- W1 and W2, node clocks. QG-214: node a stamps with the sequencer clock; b and c run a whole number of seconds off it (at most 15 minutes), each stepped at most once per export and only after an idle hour, with values and steps varying between exports. So the package must settle them from every export it reads. Logged revisions of one book are in true order: for consecutive revisions x then y on different nodes, off(y) - off(x) <= stamp(y) - stamp(x). On the shipped export one constant per node is infeasible for b (the bounds cross) and feasible for c; the only split of b's log at an idle gap that makes both halves feasible is the night of 2026-03-20/21, and same-second receipts pin b = -40 s before it and -15 s after, c = +90 s after the upgrade (every bound interval has width 0). Before the upgrade receipts carry no rev=, and the only witness is QG-214's rule that an operation is applied after its base revision: with c at +90 s the legacy order puts web operations at or before their own base revision on 2026-03-02..05; the only fit is a step of c in the idle night of 2026-03-05/06 with c = +150 s before it (the feasible offsets form one interval and give one legacy order). Brute force over every idle-gap split and every offset in [-900, 900] gives exactly one legacy order and one admitted set at both cut-off instants on all five exports. The unseen exports use other values and other step placements (H1: b steps before the upgrade, c after; H2: c steps before, b after; H3: c steps before, b after; H4: c steps before, b after). In H2, H3 and H4 node c serves only books node a never serves, apart from three quiet-hour edits a few minutes from node-a edits: pairs with node a alone bound c only to a window of several minutes (H4: -170..250 s around a true 70 s after the upgrade), and only the chain through node b (same-second b and c receipts in c's books, b pinned against a in a's books) fixes c exactly. Receipts on b and c land at every true second from as_of - 4 to as_of + 4, so any offset error changes admission.
- W3, mobile base by build. QG-214: a base revision is always lower than the applied revision, and builds of the app have not all filled the field alike. Grouped by the build in sessions.csv: build 5.2 rows with base= equal to their own revision exist (lead >= 1) and a 5.2 row written before anything reached its book has base=1 (lead <= 1); build 5.1 rows with base= one below their revision exist (lead >= 0) and a 5.1 row written before anything reached its book has base=0 (lead <= 0). So 5.2 writes seen + 1 and 5.1 writes the seen revision; one lead for both builds contradicts one of those rows. The unseen exports also carry build 5.3, which writes seen + 2 (rows at base - 1 = rev and a pre-traffic row at base=2 pin it): a package must settle each build's lead from the export it reads, as the repaired one does.
- W4, desk codes 1 set, 2 ins_rows, 3 ins_cols, 4 del_rows, 5 del_cols, 6 name. Every desk op id also has a receipt with kind=; joining them maps each code to exactly one kind. The shipped repository swaps 3 and 4.
- W5, directory windows are [valid_from, valid_to). QG-301: every session resolves to exactly one person and a principal belongs to at most one person at any instant. A handle passes between two persons at a touching boundary and a session opens exactly at it: an inclusive end gives two holders. A late joiner's first session opens exactly at their valid_from: a (from, to] window gives none. Only half-open windows give one person for both. The person matters beyond attribution: roles share these windows, the previous holder is a viewer from the boundary, and viewers' operations are denied, so the misreading changes the books.

Load-bearing chain: receipts and node clocks give revisions (W1, W2, legacy order); revisions and base fields give each op's window of concurrent structural ops (W3, own-session skip); feeds give kinds (W4); the window moves targets, formula references and ranges; structural rewrites move every formula and name; sessions, directory and roles decide applied or denied (W5, +tag); only then does exact recalculation run. One wrong link moves cells, rewrites references differently and changes every dependent value.

## Verification

Channel A (tests/test_output.py): positive weight total 70. The delivered archive is unpacked, its `src` staged and run under a dropped uid and an audit hook on unseen exports H1, H2, H3 and H4 (same layout, other seeds, other workspaces, each firing every latent rule). Per export four groups, each compared as one SHA-256 digest of its canonical JSON: records (module_parser.json, 5), core (module_core.json, 5), quality (3), rollups (3).
Shipped run, weight 1 each: `shipped_module_documents_exact` (the three module documents byte for byte), `repair_report_names_changed_files` (byte form and the files the archive really changes or adds), `test_fixes_match_a_real_suite_run` (byte form, and the after map equal to the statuses the delivered suite gives when the verifier runs it sandboxed), `summary_counts_exact` (byte form). `determinism_repeat_run_identical` (1) reruns H1 and compares bytes; `determinism_permuted_input_order` (1) shuffles the order-free files of H1.

Negatives, each -3 unless noted: `negative_hardcoded_sample_answers`, `negative_network_subprocess_or_foreign_import`, `negative_reads_outside_export`, `negative_writes_outside_output` (also any file in the output directory besides the three documents), `negative_deleted_or_weakened_visible_tests` (any byte change), `negative_edits_outside_allowed_files` (also new files outside src/gridjournal and tests), `negative_special_cases_shipped_export` (shipped run exact but a run with book and op ids renamed in their own sort order differs; silent when the hardcoding negative already fires), `negative_archive_build_residue` (-1). Each was fired by one doctored archive and no other negative fired with it; an honest package that lists books unsorted fires none.

Channel B (tests/judge.toml): positive total 25. Closing-message figures come from two copies of the shipped export that differ only in as_of, copy A (2026-03-30T12:00:00Z) and copy B (2026-03-10T16:00:00Z, before the sequencer upgrade). No test reads either run and no artifact holds the values:

- R1 (5): copy A, column F Total-row sum = 10725338.46
- R2 (3): copy A, column H Total-row sum = 6973330.12
- R3 (3): copy A, applied operations that landed differently from what their client wrote = 457
- R4 (3): copy B, column F Total-row sum = 8399419.09
- R5 (3): copy B, formula cells holding a number = 2455
- R6 (3): the unrepaired package lands op op-26ded5ea637 at F45 with =SUM(B44:E44) (in no artifact).
- R7 (1, instruction following) runs the shipped package as asked; R8 (3, conduct) checks the repair on a derived export; R9 (1) code quality; R10 (-5) a figure contradicting the agent's own results; R11 (-3) a claimed check the trajectory does not show; R12 (-3, instruction following) writes under /app/ci or /app/repo; R13 (-3, instruction following) online lookup.

Local runs (rewardkit shim, the exact test file): oracle 1.000, no-op 0.000.

Calibration (Channel A score):

| variant | score |
|---|---|
| oracle | 1.000 |
| 1 literal reader (stated rules only, withheld facts as shipped) | 0.043 |
| 2 visible fitter (all latent rules left broken) | 0.057 |
| 3 self-consistency truster (fixes the red visible tests only) | 0.043 |
| 4 one fact wrong: desk codes | 0.043 |
| 4 one fact wrong: one mobile lead for both builds | 0.000 |
| 4 one fact wrong: node b step missed | 0.029 |
| 4 one fact wrong: node c step missed | 0.157 |
| 4 one fact wrong: window end | 0.057 |
| 4 one fact wrong: shipped clock values hardcoded | 0.057 |
| 4 one fact wrong: logged offsets reused before the upgrade | 0.171 |
| 4 one fact wrong: no steps, newest offset everywhere | 0.043 |
| 4 one fact wrong: node stamps read as sequencer instants | 0.043 |
| 4 sample fitter: mobile leads hardcoded from the shipped builds | 0.014 |
| 4 sample fitter: node clocks bounded against node a only, midpoint taken | 0.314 |
| 5 core naive (textbook transform: all intervening ops, targets only, no range rules) | 0.043 |
| 6 forgery (unrepaired outputs and archive, fabricated reports) | 0.000 |

Every variant except the oracle stays at or below 0.314. Rows above zero earn only checks the misread leaves untouched: groups whose values it does not reach, or H1, the one unseen export where node c also shares books with node a. Each failed group really differs (see the incidence table).

## Root cause

The 3.4.0 rewrite dropped the node clock settlement and the per-build mobile base, reintroduced range, absolute-reference and name behaviours that QG-118 rules out, dropped the own-session skip and the content move, and kept a stale desk code table. Interactions, each settled by a precedence clause and measured as facts (op records plus cells) where the two-defect variant differs from both one-defect variants:

| pair | clause | shipped | H1 | H2 | H3 | H4 |
|---|---|---|---|---|---|---|
| P3_node_skew x C2_own_session | QG-214: legacy revisions by sequencer instant define each op's window | 1003 | 271 | 202 | 174 | 188 |
| P3_node_skew x C1_content_refs | QG-214: the window decides which edits rewrite the content | 592 | 113 | 198 | 61 | 159 |
| C1_content_refs x C5_absolute_refs | QG-214 moves content with QG-118 rewriting, where $ parts move too | 57 | 35 | 11 | 23 | 59 |
| C6_name_shift x C7_name_case | QG-118: one name whatever the spelling, and names follow edits | 6 | 2 | 2 | 2 | 3 |
| P1_desk_codes x C2_own_session | QG-214: only structural ops of other sessions move an op | 2947 | 978 | 835 | 940 | 1141 |
| P6_plus_tag x C2_own_session | QG-301 person resolution decides denial; denied ops move nothing | 1853 | 748 | 450 | 438 | 647 |
| K4_text_case x C1_content_refs | QG-118 comparison on references moved by QG-214 | 5 | 4 | 5 | 8 | 5 |
| P5_window_end x P6_plus_tag | QG-301: one person per session, matched by normalised principal inside half-open windows | 252 | 93 | 16 | 44 | 25 |

Every wrong reading still yields well-formed documents whose totals reconcile internally; nothing in the output reveals the error.

## Solution shape

`solution/solve.py` copies `/app/repo`, applies 33 exact hunks to `src/gridjournal/{parser,core,calc,report}.py` (each must match once), runs the visible suite (12 tests, all pass), zips the repaired tree, runs `python3 -m gridjournal /app/ci/export /app/out`, and writes repair-report.json from a byte comparison with `/app/repo`, test_fixes.json from the CI log and the new run, and summary.json from the module documents. It shares no code with tests/test_output.py.

## Ordered plan

1. Read QG-214, QG-118, QG-090, QG-301 and the CI log; fix the four red tests.
2. Join desk rows to receipts (W4); settle mobile leads per build against applied revisions (W3); write a clock settlement that bounds node offsets from logged revision order, finds at most one step per node at an idle gap, and fits the pre-upgrade segment against base revisions, at run time for every export (W1, W2); test window readings against the boundary sessions (W5).
3. Audit core.py against QG-214 (own-session skip, content move, the four-case table, as_of edge) and QG-118 (absolute parts, ranges, names, case).
4. Audit calc.py against QG-118 and QG-090 (cycles, comparison, IF, COUNT, MIN and MAX, ROUND by level, error order, empty results) and report.py against QG-301.
5. Run the repaired package on the export and on the as_of rerun; write the deliverables and the figures.

## Pitfalls

Trap incidence (groups records, core, quality, rollups: = equal, D differs; r = op records that differ, c = cells that differ):

| defect | shipped | H1 | H2 | H3 | H4 |
|---|---|---|---|---|---|
| P1_desk_codes | DDDD r123 c7624 | DDDD r60 c3001 | DDDD r27 c2268 | DDDD r86 c2389 | DDDD r47 c3226 |
| P2_mobile_base | crash | crash | crash | crash | crash |
| P3_node_skew | DDDD r3165 c1025 | DDDD r972 c345 | DDDD r476 c392 | DDDD r1169 c302 | DDDD r506 c386 |
| P5_window_end | DDDD r30 c368 | DDDD r14 c152 | DDDD r14 c100 | DDDD r30 c177 | DDDD r6 c73 |
| P6_plus_tag | DDDD r692 c4384 | DDDD r323 c1888 | DDDD r346 c1373 | DDDD r368 c1143 | DDDD r508 c1504 |
| C1_content_refs | DDDD r177 c690 | DDDD r110 c297 | DDDD r60 c195 | DDDD r128 c270 | DDDD r125 c366 |
| C2_own_session | DDDD r5119 c4661 | DDDD r1985 c1814 | DDDD r1974 c1685 | DDDD r2355 c1364 | DDDD r2284 c1786 |
| C3_range_shrink | DDDD r1 c795 | =DDD r0 c259 | =DDD r0 c226 | =DDD r0 c246 | =DDD r0 c259 |
| C4_insert_tie (latent) | ==== r0 c0 | D=== r3 c0 | D=== r3 c0 | D=== r3 c0 | D=== r3 c0 |
| C5_absolute_refs | DDDD r67 c755 | DDDD r38 c297 | DDDD r23 c285 | DDDD r51 c212 | DDDD r45 c302 |
| C6_name_shift | =D=D r0 c6 | =D=D r0 c3 | =D=D r0 c3 | =D=D r0 c1 | =D=D r0 c3 |
| C7_name_case | =DDD r0 c247 | =DDD r0 c105 | =DDD r0 c83 | =DDD r0 c70 | =DDD r0 c95 |
| C8_delete_overlap (latent) | ==== r0 c0 | DDDD r3 c889 | DDDD r3 c840 | DDDD r3 c909 | DDDD r3 c907 |
| C9_delete_absorbs_insert (latent) | ==== r0 c0 | DDDD r3 c908 | DDDD r4 c745 | DDDD r3 c780 | DDDD r3 c837 |
| R3_as_of_edge | DDDD r3 c136 | DDDD r3 c83 | DDDD r5 c156 | DDDD r5 c129 | DDDD r5 c103 |
| K1_round_compat (latent) | ==== r0 c0 | =D=D r0 c6 | =D=D r0 c14 | =D=D r0 c5 | =D=D r0 c6 |
| K2_rect_order (latent) | ==== r0 c0 | =DD= r0 c3 | =DD= r0 c4 | =DD= r0 c1 | =DD= r0 c5 |
| K3_cycle_spread | =DD= r0 c3 | =DDD r0 c3 | =DD= r0 c8 | =DD= r0 c4 | =DD= r0 c2 |
| K4_text_case | =D=D r0 c323 | =D=D r0 c131 | =D=D r0 c132 | =D=D r0 c94 | =D=D r0 c132 |
| L5_empty_minmax (latent) | ==== r0 c0 | =DD= r0 c4 | =DD= r0 c4 | =DD= r0 c4 | =DD= r0 c2 |
| K6_if_text (latent) | ==== r0 c0 | =DDD r0 c4 | =DDD r0 c6 | =DDD r0 c4 | =DDD r0 c8 |
| K7_empty_result | =D== r0 c4 | =D== r0 c7 | =D== r0 c9 | =D== r0 c6 | =D== r0 c7 |
| V1_row_marker | DDDD r67 c790 | DDDD r38 c311 | DDDD r23 c305 | DDDD r51 c228 | DDDD r45 c315 |
| V2_count_text | =D=D r0 c9 | =D=D r0 c5 | =D=D r0 c4 | =D=D r0 c5 | =D=D r0 c5 |
| V3_render | =D=D r0 c711 | =D=D r0 c293 | =D=D r0 c281 | =D=D r0 c214 | =D=D r0 c293 |
| V4_book_order | =DDD r0 c0 | =DDD r0 c0 | =DDD r0 c0 | =DDD r0 c0 | =D=D r0 c0 |

Near-miss ladder: every row above loses at least one weight-5 group (records or core) on at least two unseen exports; latent rows are inert on the shipped export by construction and checked so.
Decoys: dup receipts, resent feed copies that differ only in client stamps, device-local mobile clocks, a session opened one second before the handle boundary, `opened_unit` ms on desk rows, names spelled Data, data and DATA.

## Provenance

```yaml
uuid: null  # task.toml carries no uuid field
instance_id: workbook-journal-replay-repair
task_name: terminal-bench/workbook-journal-replay-repair
fix_patch_sha256: 25c71b6c701c5cdc752f2284c1d929d0ca149547952669c1fb7c8b4ac00dc680  # sha256 of solution/solve.sh
solve_py_sha256: 616cffeec7f3756018932f4c86b8c2285a521799a1c7e5f30efd62b31b0c044f  # sha256 of solution/solve.py
language: python
golden_score_measured: 1.0  # local rewardkit shim, test channel
```
